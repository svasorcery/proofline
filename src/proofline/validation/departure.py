"""Evidence of a particular departure change in the demo's supplier correspondence."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import SourceSnapshot, ValidationContext
from proofline.validation.result import ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import parse_instant

_CLOCK = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
_CHANGE = rf"({_CLOCK}) вместо ({_CLOCK})"
_OFFER = re.compile(
    rf"^(?:Можем предложить|Предлагаем) выезд в {_CHANGE}(?=[,.!\s]|$)", re.I | re.M
)
_MAIL = re.compile(
    r"(?:Оригинал входящего письма\n)?(?:From: [^\n]+\n)?(?:To: [^\n]+\n)?"
    r"(?P<sent_header>Date: (?P<sent>\S+))\n"
    r"(?P<receipt_header>Received by supplier: (?P<received>\S+))\n"
    rf"(?P<thread>In-Reply-To: предложение выезда в (?P<new>{_CLOCK}) вместо (?P<old>{_CLOCK}))\n"
    r"(?P<body>.+)",
    re.I | re.S,
)


@dataclass(frozen=True)
class DepartureReply:
    source_id: str
    sent: str
    received: str
    sent_header: str
    receipt_header: str
    thread: str
    body: str


def departure_offers(context: ValidationContext) -> list[tuple[str, str]]:
    return [
        (m[1], m[2])
        for source in context.sources
        if source.kind == "document"
        for m in _OFFER.finditer(source.text)
    ]


def read_reply(source: SourceSnapshot, offer: tuple[str, str]) -> DepartureReply | None:
    """Bind the whole reply, including subsequent lines, to the actual alternative."""
    if source.kind not in {"document", "guest_message"}:
        return None
    match = _MAIL.fullmatch(source.text.strip())
    if not match or (match["new"], match["old"]) != offer or offer[0] == offer[1]:
        return None
    sent_at, received_at = match["sent"], match["received"]
    try:
        if parse_instant(sent_at) > parse_instant(received_at):
            return None
    except (ValueError, OverflowError):
        return None
    return DepartureReply(
        source.source_id,
        sent_at,
        received_at,
        match["sent_header"],
        match["receipt_header"],
        match["thread"],
        match["body"].strip(),
    )


def latest_reply(context: ValidationContext, offer: tuple[str, str]) -> DepartureReply | None:
    replies = []
    for source in context.sources:
        if source.kind not in {"document", "guest_message"}:
            continue
        if source.kind == "document" and not re.search(r"^In-Reply-To:", source.text, re.I | re.M):
            continue
        reply = read_reply(source, offer)
        if not reply:
            return None
        replies.append(reply)
    if not replies:
        return None
    replies.sort(key=lambda r: parse_instant(r.received), reverse=True)
    if len(replies) > 1 and parse_instant(replies[0].received) == parse_instant(
        replies[1].received
    ):
        return None
    return replies[0]


def explicit_consent(
    reply: DepartureReply, offer: tuple[str, str], *, archived: bool = False
) -> bool:
    """Accept only a complete, affirmative instruction in the supported departure format."""
    new, old = map(re.escape, offer)
    instruction = (
        rf"(?:здравствуйте[.!] )?(?:да[,!]? )?(?:подтверждаю|соглас(?:ен|на|ны) на|принимаю) "
        rf"(?:(?:перенос на )?выезд в {new}|"
        rf"(?:перенос(?: выезда)?|изменение времени выезда) (?:с {old} )?на {new})"
        rf"(?:[.!] (?:этот вариант мне подходит, )?оформляйте)?(?:[.!] спасибо)?[.!]?"
    )
    body = " ".join(reply.body.split())
    if re.fullmatch(instruction, body, re.I):
        return True
    if archived:
        return False
    # A direct instruction can name both tickets. Match the entire body so that
    # a different old time, a question or a subsequent condition cannot be clipped.
    change = (
        rf"переоформ(?:ите|ляйте)(?: билет)? на {new}"
        rf"(?:[.!] это мой окончательный выбор(?:, билет на {old} меняйте)?)?[.!]?"
    )
    return re.fullmatch(change, body, re.I) is not None


def check_departure_consent(
    output: AssemblyOutput,
    context: ValidationContext,
    fragments: Sequence[ResolvedFragment],
    *,
    archived: bool = False,
) -> list[ValidationIssue]:
    confirmed = [
        i
        for i, f in enumerate(output.facts)
        if f.key == "alternative_acceptance" and f.value == "confirmed"
    ]
    requesting_original = (
        not archived
        and output.follow_up.action == "ask_user"
        and "original_acceptance_reply" in output.follow_up.requirements
        and "alternative_acceptance" in context.requested_fact_keys
    )
    if not confirmed and not requesting_original:
        return []
    offers = departure_offers(context)
    if not offers and not any(re.search(r"\bвыезд[а]?\b", s.text, re.I) for s in context.sources):
        return []
    reply = latest_reply(context, offers[0]) if len(offers) == 1 else None
    valid = reply is not None and explicit_consent(reply, offers[0], archived=archived)

    def cited(group: str, index: int, literal: str) -> bool:
        return (
            valid
            and reply is not None
            and any(
                span.path[:2] == (group, index)
                and span.source_id == reply.source_id
                and literal in span.fragment
                for span in fragments
            )
        )

    issues = [
        ValidationIssue("departure_consent_missing", ("facts", i, "value"))
        for i in confirmed
        if not reply or not cited("facts", i, reply.body)
    ]
    if (
        requesting_original
        and reply
        and any(
            event.event_type == "customer_message_received"
            and event.time.value == reply.received
            and cited("timeline", i, reply.body)
            and cited("timeline", i, reply.receipt_header)
            for i, event in enumerate(output.timeline)
        )
    ):
        issues.append(
            ValidationIssue("departure_reply_already_received", ("follow_up", "requirements"))
        )
    for i, event in enumerate(output.timeline):
        if event.event_type == "alternative_accepted" and (
            not reply
            or event.time.value != reply.received
            or not cited("timeline", i, reply.body)
            or not cited("timeline", i, reply.received)
        ):
            issues.append(
                ValidationIssue("departure_event_unsupported", ("timeline", i, "evidence"))
            )
    return issues
