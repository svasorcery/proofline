"""Bind a posted credit to the requested booking, independently of the proposed facts."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import SourceSnapshot, ValidationContext
from proofline.validation.payments import _cited_lines, _submission, bank_trace
from proofline.validation.result import ResolvedFragment, ValidationIssue

_ID = r"[\w]+(?:-[\w]+)*"
_BOOKING = re.compile(
    rf"\b(?:бронь|брони|бронью|бронировани[еяю]|заказ(?:у|а|е|ом)?)\s*[:№#]?\s*"
    rf"(?P<id>(?=[\w-]*\d){_ID})(?![\w-])",
    re.I,
)
_HEADER = re.compile(
    rf"(?P<booking>{_ID})\s*·\s*(?P<operation>{_ID})\s*·\s*\d+(?:[.,]\d+)?\s+[A-Z]{{3}}"
)
_OPERATION = re.compile(rf"\bоперация\s+({_ID})(?![\w-])", re.I)


@dataclass(frozen=True)
class _Owner:
    booking: str
    operation: str


def _owners(source: SourceSnapshot) -> set[_Owner]:
    owners = set()
    for line in source.text.splitlines():
        if match := _HEADER.fullmatch(line.strip()):
            owners.add(_Owner(match["booking"], match["operation"]))
        if match := _BOOKING.search(line):
            rest = line[match.end() :]
            if op := re.match(rf"\s*·\s*({_ID})(?![\w-])", rest):
                owners.add(_Owner(match["id"], op[1]))
        if source.kind == "provider_log":
            fields = line.split("|")
            if len(fields) == 3 and re.fullmatch(_ID, fields[1].strip()):
                for op in _OPERATION.finditer(fields[2]):
                    owners.add(_Owner(fields[1].strip(), op[1]))
    return owners


def _targets(context: ValidationContext, known: set[str]) -> set[str]:
    targets = {m["id"] for m in _BOOKING.finditer(context.user_text)}
    if context.booking_id:
        targets.add(context.booking_id.strip())
    # A bare number may be a price, not a booking. Do not ignore a second
    # explicitly mentioned booking just because only the first has a label.
    targets.update(
        key for key in known.intersection(re.findall(_ID, context.user_text)) if not key.isdecimal()
    )
    return targets


def check_refund_booking(
    output: AssemblyOutput, context: ValidationContext, fragments: Sequence[ResolvedFragment]
) -> list[ValidationIssue]:
    """Use complete selected versions, including headers omitted from literal excerpts.

    The trace/credit/date gate already requires a verified event for every settled
    fact. Check each event independently, including those left after a fact edit.
    """
    events = [i for i, e in enumerate(output.timeline) if e.event_type == "refund_settled"]
    if not events:
        return []
    sources = {s.source_id: s for s in context.sources}
    ledgers = [s for s in sources.values() if s.kind == "payment_ledger"]
    by_source = {s.source_id: _owners(s) for s in sources.values()}
    owners = {owner for values in by_source.values() for owner in values}
    targets = _targets(context, {o.booking for o in owners})
    if not targets and not owners and len(ledgers) <= 1:
        # Legacy single-payment snapshots have no booking identifiers.
        return []
    submissions: dict[str, list[str]] = {}
    for ledger in ledgers:
        for line in ledger.text.splitlines():
            if entry := _submission(line):
                submissions.setdefault(entry[0], []).append(ledger.source_id)
    issues = []
    for i in events:
        path = ("timeline", i, "evidence")
        unknown = ValidationIssue("refund_booking_unverified", path)
        statements = {
            (s.source_id, trace)
            for s in fragments
            if s.path[:3] == path and sources[s.source_id].kind == "document"
            for line in _cited_lines(sources[s.source_id], s)
            if (trace := bank_trace(line)) is not None
        }
        if len(targets) != 1 or len(statements) != 1:
            issues.append(unknown)
            continue
        target = next(iter(targets))
        statement, trace = next(iter(statements))
        journals = submissions.get(trace, [])
        if len(journals) != 1:
            issues.append(unknown)
            continue
        journal = by_source[journals[0]]
        bank = by_source[statement]
        if len(journal) != 1 or len(bank) != 1:
            issues.append(unknown)
            continue
        payment = next(iter(journal))
        posting = next(iter(bank))
        if payment != posting:
            issues.append(
                ValidationIssue(
                    "refund_booking_mismatch",
                    path,
                    f"В реестре {payment.booking} · {payment.operation}, в выписке "
                    f"{posting.booking} · {posting.operation}. Проверьте принадлежность проводки.",
                )
            )
        elif payment.booking != target:
            issues.append(
                ValidationIssue(
                    "refund_booking_mismatch",
                    path,
                    f"Клиент спрашивает о брони {target}. Зачисление по операции "
                    f"{payment.operation} относится к брони {payment.booking}.",
                )
            )
        elif any(
            (o.booking == target and o.operation != payment.operation)
            or (o.operation == payment.operation and o.booking != target)
            for o in owners
        ):
            issues.append(unknown)
    return issues
