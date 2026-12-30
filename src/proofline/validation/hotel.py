"""Check the first hotel dossier without granting authority to relocate the guest."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from proofline.domain.assembly import AssemblyOutput, Evidence
from proofline.domain.hotel_reply import ROOM_CONDITIONS, RoomCondition, RoomOffer, matches_room
from proofline.domain.sources import SourceSnapshot, ValidationContext
from proofline.validation.result import ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import parse_instant

_DECLINE = re.compile(
    r"(?:спасибо,?\s*(?:но\s+)?)?в\s+(?:номер\s+)?(?P<room>\d+)\s+не переезжа(?:ем|ю)"
    r"(?:[.!]\s*мы оста[её]мся здесь(?:, [^\n.!?]+)?)?[.!]?",
    re.I,
)
_OFFER = re.compile(r"^Предлагаем (?:переехать в )?номер\s+(\d+)\b", re.I | re.M)
_CHOICE = re.compile(r"^бер[её]м\s+(?:номер\s+)?(\d+)\b", re.I)
_ROOMS = re.compile(r"^(?:\d\d?:\d\d\.\s*)?(?:в|у)\s+(?:номера?\s+)?(\d+)\s+", re.I)
_COURTYARD = re.compile(
    r"^по номеру\s+(\d+)\s+подтвержда(?:ю|ем) (?:вид на|окна во?) (?:внутренний )?двор[.!]", re.I
)
_INTERNAL = re.compile(r"переселение согласовано службой размещения|ключ выпущен", re.I)


@dataclass(frozen=True)
class HotelReview:
    """Evidence for review, separate from an operator-verified RoomOffer."""

    value: Literal["conditional", "not_accepted"]
    guest: Evidence
    hotel: list[Evidence]
    requirements: list[RoomCondition]
    summary: str


def _guest_text(source: SourceSnapshot) -> str:
    """Only skip leading timestamp fields. Keep the whole reply, including later lines."""
    text = source.text.strip()
    while "\n" in text:
        line, _, rest = text.partition("\n")
        label, _, value = line.partition(":")
        if not label.replace(" ", "").isalpha():
            break
        try:
            parse_instant(value.strip())
        except (ValueError, OverflowError):
            break
        text = rest.lstrip()
    return text


def _hotel_lines(context: ValidationContext) -> list[tuple[SourceSnapshot, str]]:
    return [
        (source, line.strip())
        for source in context.sources
        if source.kind in {"document", "provider_log"}
        for line in source.text.splitlines()
        if line.strip()
    ]


def _evidence(lines: list[tuple[SourceSnapshot, str]]) -> list[Evidence]:
    by_source: dict[str, list[str]] = {}
    for source, line in lines:
        by_source.setdefault(source.source_id, []).append(line)
    return [Evidence(source_id=key, fragments=values) for key, values in by_source.items()]


def hotel_review(context: ValidationContext) -> HotelReview | None:
    if "alternative_acceptance" not in context.requested_fact_keys:
        return None
    guests = [s for s in context.sources if s.kind == "guest_message"]
    # Do not choose between multiple guest messages by catalogue position.
    if len(guests) != 1:
        return None
    guest = guests[0]
    text = _guest_text(guest)
    if not text:
        return None
    proof = Evidence(source_id=guest.source_id, fragments=[text])
    lines = _hotel_lines(context)
    offers = {
        m[1]
        for source in context.sources
        if source.kind == "document"
        for m in _OFFER.finditer(source.text)
    }
    decline = _DECLINE.fullmatch(text)
    if decline and offers == {decline["room"]}:
        number = decline["room"]
        records = [
            (s, line)
            for s, line in lines
            if s.kind == "provider_log" and "согласие гостя» не заполнено" in line.casefold()
        ]
        return HotelReview(
            "not_accepted",
            proof,
            _evidence(records),
            [],
            f"Гость отказался от № {number}. Согласование отеля и выдача ключа "
            "не подтверждают согласие гостя.",
        )
    words = " ".join(text.casefold().split())
    if not (
        re.search(r"\b(?:если|при двух условиях)\b", words)
        and re.search(r"\b(?:тихо|тихий|тишин[ауые])\b", words)
        and re.search(r"\bокна во? (?:внутренний )?двор\b", words)
    ):
        return None
    required = list(ROOM_CONDITIONS)
    if choice := _CHOICE.match(words):
        number = choice[1]
        # Only a direct statement about this exact room may remove the courtyard question.
        answers = [
            (s, line)
            for s, line in lines
            if (match := _COURTYARD.match(line))
            and match[1] == number
            and matches_room(s.text, line, number)
        ]
        if (
            offers == {number}
            and len(answers) == 1
            and re.search(r"тишину подтвердить (?:пока )?не можем\b", answers[0][1], re.I)
        ):
            return HotelReview(
                "conditional",
                proof,
                _evidence(answers),
                ["quiet_room"],
                f"Для № {number} отель подтвердил окна во двор. "
                "Запросите у гостя подтверждение отеля только о тишине ночью.",
            )
        return HotelReview(
            "conditional",
            proof,
            [],
            required,
            f"Проверьте тишину и окна во двор именно для № {number}. "
            "Описание категории или другого номера не подходит.",
        )
    variants = [
        (s, line, m[1])
        for s, line in lines
        if s.kind == "provider_log"
        and (m := _ROOMS.match(line))
        and re.search(r"тихо|окна|шум", line, re.I)
    ]
    numbers = sorted({n for _, _, n in variants})
    rooms = " и ".join("№ " + n for n in numbers)
    prefix = f"{rooms} — разные номера. " if len(numbers) > 1 else ""
    return HotelReview(
        "conditional",
        proof,
        _evidence([(s, line) for s, line, _ in variants]),
        required,
        prefix + "Гость согласен только на тихий номер с окнами во двор. "
        "Запросите подтверждение обоих условий для одного номера.",
    )


def check_hotel(
    output: AssemblyOutput,
    context: ValidationContext,
    spans: Sequence[ResolvedFragment],
    offer: RoomOffer | None,
) -> list[ValidationIssue]:
    if "alternative_acceptance" not in context.requested_fact_keys:
        return []
    review = hotel_review(context)
    internal = {
        s.source_id
        for s in context.sources
        if s.kind == "provider_log" and _INTERNAL.search(s.text)
    }

    def cited(index: int, item: Evidence) -> bool:
        return all(
            any(
                span.path[:2] == ("facts", index)
                and span.source_id == item.source_id
                and fragment in span.fragment
                for span in spans
            )
            for fragment in item.fragments
        )

    issues = []
    for i, fact in enumerate(output.facts):
        if fact.key != "alternative_acceptance":
            continue
        path = ("facts", i, "value")
        if not review:
            if fact.value == "confirmed" and any(e.source_id in internal for e in fact.evidence):
                issues.append(ValidationIssue("hotel_guest_proof_missing", path))
            continue
        if fact.value != review.value:
            code: Literal["hotel_guest_declined", "hotel_room_conditions"] = (
                "hotel_guest_declined"
                if review.value == "not_accepted"
                else "hotel_room_conditions"
            )
            issues.append(ValidationIssue(code, path, review.summary))
            continue

        if not cited(i, review.guest):
            issues.append(ValidationIssue("hotel_guest_proof_missing", ("facts", i, "evidence")))
        if review.value != "conditional":
            continue
        # A reviewed continuation supersedes the questions from the initial correspondence.
        if offer is not None:
            continue
        if len(review.requirements) == 1 and not all(cited(i, item) for item in review.hotel):
            issues.append(ValidationIssue("hotel_room_proof_missing", ("facts", i, "evidence")))
        step = output.follow_up
        if step.action != "ask_user" or set(step.requirements).intersection(ROOM_CONDITIONS) != set(
            review.requirements
        ):
            issues.append(
                ValidationIssue(
                    "hotel_missing_condition", ("follow_up", "requirements"), review.summary
                )
            )
    for i, event in enumerate(output.timeline):
        if event.event_type == "alternative_accepted" and (
            review or any(e.source_id in internal for e in event.evidence)
        ):
            issues.append(
                ValidationIssue("hotel_acceptance_unsupported", ("timeline", i, "evidence"))
            )
    return issues
