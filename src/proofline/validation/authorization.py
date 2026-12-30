"""A forecast for a hold is not a ledger entry for a completed reversal."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput, Evidence
from proofline.domain.sources import ValidationContext
from proofline.validation.payments import _cited_lines, _ledger_row
from proofline.validation.result import ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import parse_instant

# Match the entire status, including anything after a clipped quotation.
_AMOUNT = r"(?: \d+(?:[.,]\d+)? [A-Z]{3})?"
_REFERENCE = r"(?: по (?:исходной авторизации|карте|[\w-]+))?"
_COMPLETED = re.compile(
    rf"(?:банк (?:полностью )?снял резерв{_AMOUNT}{_REFERENCE}|"
    rf"резерв{_AMOUNT}{_REFERENCE} снят(?: полностью)?|"
    rf"(?:полностью )?снят резерв{_AMOUNT}{_REFERENCE}|"
    r"снята блокировка средств)\.?",
    re.I,
)
_PLAN = re.compile(
    r"(?:Ожидаемое окончание блокировки|Плановая дата снятия резерва):\s*(\S+)", re.I
)


@dataclass(frozen=True)
class ReleaseReview:
    """An unambiguous active hold for manual verification, not an actual release."""

    scheduled_at: str
    status: str
    ledger: Evidence
    bank: Evidence | None


def release_review(context: ValidationContext) -> ReleaseReview | None:
    if "payment_outcome" not in context.requested_fact_keys:
        return None
    ledgers = [s for s in context.sources if s.kind == "payment_ledger"]
    if len(ledgers) != 1:
        return None
    ledger = ledgers[0]
    lines = [line.strip() for line in ledger.text.splitlines()]
    operations = [(line, row) for line in lines if (row := _ledger_row(line))]
    if len(operations) != 1 or operations[0][1][1] != "auth.open":
        return None
    opened, row = operations[0]
    plans = [(line, m[1]) for line in lines if (m := _PLAN.fullmatch(line))]
    active = [line for line in lines if "авторизация активна" in line.casefold()]
    if len(plans) != 1 or len(active) != 1:
        return None
    plan, scheduled_at = plans[0]
    try:
        if parse_instant(scheduled_at) < parse_instant(row[0]):
            return None
    except (ValueError, OverflowError):
        return None
    notices = [
        Evidence(source_id=s.source_id, fragments=[line])
        for s in context.sources
        if s.kind == "document"
        for line in s.text.splitlines()
        if re.search(r"доступный лимит ещё не восстановлен[.]?$", line, re.I)
    ]
    return ReleaseReview(
        scheduled_at,
        active[0],
        Evidence(source_id=ledger.source_id, fragments=[opened, plan, active[0]]),
        notices[0] if len(notices) == 1 else None,
    )


@dataclass(frozen=True)
class _Release:
    source_id: str
    time: str
    line: str


def check_authorization_release(
    output: AssemblyOutput, context: ValidationContext, spans: Sequence[ResolvedFragment]
) -> list[ValidationIssue]:
    facts = [
        i
        for i, f in enumerate(output.facts)
        if f.key == "payment_outcome" and f.value == "authorization_release"
    ]
    events = [
        (i, e) for i, e in enumerate(output.timeline) if e.event_type == "authorization_released"
    ]
    if not facts and not events:
        return []
    ledgers = {s.source_id: s for s in context.sources if s.kind == "payment_ledger"}

    def cited(group: str, index: int) -> set[_Release]:
        records = set()
        for span in spans:
            if span.path[:2] != (group, index) or span.source_id not in ledgers:
                continue
            for line in _cited_lines(ledgers[span.source_id], span):
                row = _ledger_row(line)
                if not row or row[1] != "auth.reverse" or not _COMPLETED.fullmatch(row[2]):
                    continue
                try:
                    parse_instant(row[0])
                except (ValueError, OverflowError):
                    continue
                records.add(_Release(span.source_id, row[0], line))
        return records

    # Check every event even if the operator has already withdrawn the categorical fact.
    event_issues = []
    verified = set()
    for i, event in events:
        matches = {record for record in cited("timeline", i) if record.time == event.time.value}
        if len(matches) == 1:
            verified.update(matches)
        else:
            event_issues.append(
                ValidationIssue(
                    "authorization_release_event_unverified", ("timeline", i, "evidence")
                )
            )

    issues = []
    for i in facts:
        records = cited("facts", i)
        if len(records) != 1 or (events and not records.intersection(verified)):
            issues.append(
                ValidationIssue("authorization_release_unverified", ("facts", i, "evidence"))
            )
    return issues + event_issues
