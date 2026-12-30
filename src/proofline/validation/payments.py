"""Separate a released hold or a refund submission from a credit to the customer."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import SourceSnapshot, ValidationContext
from proofline.validation.result import ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import parse_instant


@dataclass(frozen=True)
class _BankFormat:
    trace: str
    posted: str
    credit: str


_STATEMENT = _BankFormat(
    "Трасса: ",
    "Дата проводки по карте получателя: ",
    "Кредитование карты получателя по указанной возвратной трассе завершено.",
)
_ARN = _BankFormat(
    "ARN возврата: ",
    "Время зачисления на карту: ",
    "Возврат по этому ARN зачислен на карту клиента в полном объёме.",
)
_FORMATS = (_STATEMENT, _ARN)


def bank_trace(line: str) -> str | None:
    return next((line[len(f.trace) :] for f in _FORMATS if line.startswith(f.trace)), None)


@dataclass(frozen=True)
class _Posting:
    statement_id: str
    trace: str
    time: str
    fields: _BankFormat


def _ledger_row(line: str) -> tuple[str, str, str] | None:
    fields = line.split("|", 2)
    if len(fields) != 3:
        return None
    return fields[0].strip(), fields[1].strip().casefold(), fields[2].strip()


def _submission(line: str) -> tuple[str, str] | None:
    row = _ledger_row(line)
    if not row or row[1] != "return.submit":
        return None
    match = re.fullmatch(r"запрос передан банку;\s*трасса\s+([\w-]+)", row[2], re.I)
    return (match[1], row[0]) if match else None


def _posting(
    source: SourceSnapshot, submissions: set[tuple[str, str]], *, archived: bool
) -> _Posting | None:
    """The supported statement has one trace and one posting, even outside the excerpt."""
    lines = [line.strip() for line in source.text.splitlines()]
    # Never assemble a posting out of fields from different document formats.
    formats = (_STATEMENT,) if archived else _FORMATS
    present = [
        f
        for f in formats
        if any(line.startswith((f.trace, f.posted)) or line == f.credit for line in lines)
    ]
    if len(present) != 1:
        return None
    fields = present[0]
    traces = [line.removeprefix(fields.trace) for line in lines if line.startswith(fields.trace)]
    times = [line.removeprefix(fields.posted) for line in lines if line.startswith(fields.posted)]
    if len(traces) != 1 or len(times) != 1 or lines.count(fields.credit) != 1:
        return None
    matching = [time for trace, time in submissions if trace == traces[0]]
    if len(matching) != 1:
        return None
    try:
        if parse_instant(times[0]) < parse_instant(matching[0]):
            return None
    except (ValueError, OverflowError):
        return None
    return _Posting(source.source_id, traces[0], times[0], fields)


def _cited_lines(source: SourceSnapshot, span: ResolvedFragment) -> Iterator[str]:
    """Read complete lines, not clipped parts of a negated statement."""
    for match in re.finditer(r"[^\n]+", source.text):
        if span.start_cp <= match.start() and match.end() <= span.end_cp:
            yield match[0].strip()


def check_refund_settlement(
    output: AssemblyOutput,
    context: ValidationContext,
    fragments: Sequence[ResolvedFragment],
    *,
    archived: bool = False,
) -> list[ValidationIssue]:
    facts = [
        i
        for i, f in enumerate(output.facts)
        if f.key == "payment_outcome" and f.value == "refund_settled"
    ]
    events = [(i, e) for i, e in enumerate(output.timeline) if e.event_type == "refund_settled"]
    if not facts and not events:
        return []
    sources = {s.source_id: s for s in context.sources}
    ledger = [
        line for s in context.sources if s.kind == "payment_ledger" for line in s.text.splitlines()
    ]
    released = (
        any(e.event_type == "authorization_released" for e in output.timeline)
        or any(
            f.key == "payment_outcome" and f.value == "authorization_release" for f in output.facts
        )
        or any(row[1] == "auth.reverse" for line in ledger if (row := _ledger_row(line)))
    )
    submissions = {entry for line in ledger if (entry := _submission(line))}
    postings = [
        posting
        for s in context.sources
        if s.kind == "document" and (posting := _posting(s, submissions, archived=archived))
    ]

    def cited(group: str, index: int) -> dict[_Posting, bool]:
        # A fact links the request to the credit. An event dates that same credit.
        # With a hold release, retain the stricter proof in both sets of citations.
        documents: dict[str, set[str]] = {}
        traces: set[str] = set()
        for span in fragments:
            if span.path[:2] != (group, index):
                continue
            source = sources[span.source_id]
            lines = _cited_lines(source, span)
            if source.kind == "document":
                documents.setdefault(source.source_id, set()).update(lines)
            elif source.kind == "payment_ledger":
                traces.update(submission[0] for line in lines if (submission := _submission(line)))
        matches = {}
        for posting in postings:
            statement_lines = documents.get(posting.statement_id, set())
            fields = posting.fields
            if not {fields.trace + posting.trace, fields.credit} <= statement_lines:
                continue
            if (released or group == "facts" or traces) and traces != {posting.trace}:
                continue
            dated = fields.posted + posting.time in statement_lines
            if dated or not released:
                matches[posting] = dated
        return matches

    issues: list[ValidationIssue] = []
    verified: set[_Posting] = set()
    for index, event in events:
        linked = cited("timeline", index)
        matches = {p for p, dated in linked.items() if dated and p.time == event.time.value}
        if len(matches) == 1:
            verified.update(matches)
            continue
        posting = next(iter(linked)) if len(linked) == 1 else None
        if not released and posting and posting.fields == _ARN and posting.time != event.time.value:
            issues.append(
                ValidationIssue(
                    "refund_posting_time_mismatch",
                    ("timeline", index, "time", "value"),
                    f"В справке по {posting.trace} указано время зачисления {posting.time}. "
                    "Сверьте строку «Время зачисления на карту» с событием. "
                    "Дата выдачи справки для этого не подходит.",
                )
            )
        else:
            issues.append(
                ValidationIssue(
                    "release_not_settlement_event" if released else "refund_event_evidence_missing",
                    ("timeline", index, "evidence"),
                )
            )
    for index in facts:
        if not verified.intersection(cited("facts", index)):
            issues.append(
                ValidationIssue("release_not_refund", ("facts", index, "value"))
                if released
                else ValidationIssue("refund_settlement_link_missing", ("facts", index, "evidence"))
            )
    return issues
