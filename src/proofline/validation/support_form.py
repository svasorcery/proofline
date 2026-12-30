"""Recognise the two distinct timestamps of one support-form export."""

import re
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput, EventTime, Evidence, TimelineEvent
from proofline.domain.sources import SourceSnapshot, ValidationContext
from proofline.validation.result import ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import parse_instant

_SENT = "Отправлено клиентом через форму: "
_RECEIVED = "Получено службой поддержки: "
_MOBILE_SENT = re.compile(r'На устройстве нажали (?:«Отправить»|"Отправить"):\s*', re.I)
_MOBILE_RECEIVED = re.compile(r"Карточка создана в поддержке:\s*", re.I)
_INTRO = "Входящее обращение клиента\n"


@dataclass(frozen=True, slots=True)
class FormSubmission:
    source: SourceSnapshot
    sent_at: str
    received_at: str

    line: str
    receipt_line: str
    mobile: bool

    def event(self, body: AssemblyOutput | None = None) -> TimelineEvent:
        fragments = [self.line]
        # Preserve the text already quoted for this receipt, never the attached draft.
        if self.mobile and body:
            lines = self.source.text.removeprefix(_INTRO).splitlines()
            if (
                len(lines) > 2
                and lines[2]
                and self.source.text.count(lines[2]) == 1
                and any(
                    item.source_id == self.source.source_id and lines[2] in item.fragments
                    for event in body.timeline
                    if event.event_type == "customer_message_received"
                    for item in event.evidence
                )
            ):
                fragments.append(lines[2])
        return TimelineEvent(
            event_type="customer_replied",
            time=EventTime(value=self.sent_at, role="sent"),
            evidence=[Evidence(source_id=self.source.source_id, fragments=fragments)],
        )

    def position(self, body: AssemblyOutput) -> int:
        instant = parse_instant(self.sent_at)
        return next(
            (i for i, e in enumerate(body.timeline) if parse_instant(e.time.value) >= instant),
            len(body.timeline),
        )


def form_submission(context: ValidationContext, *, archived: bool = False) -> FormSubmission | None:
    """Only trust a single, ordered pair of headers, never a quote in the message body."""
    if "withdrawal_timing" not in context.requested_fact_keys:
        return None
    forms = [
        s
        for s in context.sources
        if s.kind == "document"
        and (
            (s.text.startswith((_INTRO, _SENT)) and _SENT in s.text)
            or (not archived and _MOBILE_SENT.match(s.text.removeprefix(_INTRO)))
        )
    ]
    if len(forms) != 1:
        return None
    source = forms[0]
    lines = source.text.removeprefix(_INTRO).splitlines()
    if len(lines) < 2:
        return None
    mobile = not archived and bool(_MOBILE_SENT.match(lines[0]))
    if mobile:
        sent_label = _MOBILE_SENT.match(lines[0])
        receipt_label = _MOBILE_RECEIVED.match(lines[1])
        if not sent_label or not receipt_label:
            return None
        sent = lines[0][sent_label.end() :]
        received = lines[1][receipt_label.end() :]
    elif lines[0].startswith(_SENT) and lines[1].startswith(_RECEIVED):
        sent = lines[0].removeprefix(_SENT)
        received = lines[1].removeprefix(_RECEIVED)
    else:
        return None
    mobile_fields = sum(len(p.findall(source.text)) for p in (_MOBILE_SENT, _MOBILE_RECEIVED))
    if source.text.count(_SENT) != int(not mobile) or source.text.count(_RECEIVED) != int(
        not mobile
    ):
        return None
    if not archived and mobile_fields != (2 if mobile else 0):
        return None
    try:
        if parse_instant(sent) > parse_instant(received):
            return None
    except (ValueError, OverflowError):
        return None
    return FormSubmission(source, sent, received, lines[0], lines[1], mobile)


def submission_issue(
    body: AssemblyOutput, form: FormSubmission, spans: tuple[ResolvedFragment, ...]
) -> ValidationIssue | None:
    """An unrelated email or the receipt timestamp cannot prove the form was sent."""
    if form.mobile:
        # In this export the support ticket is registered on receipt, not at
        # the time of the earlier email retold in the ticket.
        receipts = [
            (i, event)
            for i, event in enumerate(body.timeline)
            if event.event_type in {"customer_message_received", "customer_withdrawal"}
            and any(e.source_id == form.source.source_id for e in event.evidence)
        ]
        if len(receipts) != 1:
            return ValidationIssue("support_form_receipt_conflict", ("timeline",))
        index, receipt = receipts[0]
        if (
            receipt.event_type != "customer_message_received"
            or receipt.time.role != "received"
            or receipt.time.value != form.received_at
            or not any(
                span.path[:2] == ("timeline", index)
                and span.source_id == form.source.source_id
                and form.receipt_line in span.fragment
                for span in spans
            )
        ):
            return ValidationIssue("support_form_receipt_conflict", ("timeline", index, "evidence"))
    conflict = False
    found = False
    for i, event in enumerate(body.timeline):
        if event.event_type != "customer_replied":
            continue
        same_document = any(e.source_id == form.source.source_id for e in event.evidence)
        try:
            same_instant = parse_instant(event.time.value) == parse_instant(form.sent_at)
        except (ValueError, OverflowError):
            same_instant = False
        if (
            same_document
            and event.time.role == "sent"
            and event.time.value == form.sent_at
            and any(
                span.path[:2] == ("timeline", i)
                and span.source_id == form.source.source_id
                and form.line in span.fragment
                for span in spans
            )
        ):
            found = True
        elif same_document or same_instant:
            conflict = True
    if conflict:
        return ValidationIssue("support_form_send_conflict", ("timeline",))
    if not found:
        return ValidationIssue("support_form_send_missing", ("timeline",))
    return None
