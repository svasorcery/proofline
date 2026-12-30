"""v6 added a single support-form check to the v5 rules."""

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import ValidationContext

from .result import ResolvedFragment, ValidationIssue, ValidationResult
from .timestamps import parse_instant
from .v5 import validate_assembly_v5

_SENT = "Отправлено клиентом через форму: "
_RECEIVED = "Получено службой поддержки: "
_INTRO = "Входящее обращение клиента\n"


def validate_assembly_v6(output: AssemblyOutput, context: ValidationContext) -> ValidationResult:
    result = validate_assembly_v5(output, context)
    issue = _submission_issue(output, context, result.fragments)
    if issue is None:
        return result
    return ValidationResult((*result.issues, issue), result.fragments)


def _submission_issue(
    body: AssemblyOutput, context: ValidationContext, spans: tuple[ResolvedFragment, ...]
) -> ValidationIssue | None:
    if "withdrawal_timing" not in context.requested_fact_keys:
        return None
    forms = [
        s
        for s in context.sources
        if s.kind == "document" and s.text.startswith((_INTRO, _SENT)) and _SENT in s.text
    ]
    if len(forms) != 1:
        return None
    source = forms[0]
    lines = source.text.removeprefix(_INTRO).splitlines()
    if (
        len(lines) < 2
        or not lines[0].startswith(_SENT)
        or not lines[1].startswith(_RECEIVED)
        or source.text.count(_SENT) != 1
        or source.text.count(_RECEIVED) != 1
    ):
        return None
    sent = lines[0].removeprefix(_SENT)
    received = lines[1].removeprefix(_RECEIVED)
    try:
        if parse_instant(sent) > parse_instant(received):
            return None
    except (ValueError, OverflowError):
        return None

    conflict = False
    found = False
    for i, event in enumerate(body.timeline):
        if event.event_type != "customer_replied":
            continue
        same_document = any(e.source_id == source.source_id for e in event.evidence)
        try:
            same_instant = parse_instant(event.time.value) == parse_instant(sent)
        except (ValueError, OverflowError):
            same_instant = False
        if (
            same_document
            and event.time.role == "sent"
            and event.time.value == sent
            and any(
                span.path[:2] == ("timeline", i)
                and span.source_id == source.source_id
                and lines[0] in span.fragment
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
