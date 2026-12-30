"""Separate a released hold or a refund submission from a credit to the customer."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import SourceSnapshot, ValidationContext

from .result import ResolvedFragment, ValidationIssue
from .timestamps import parse_instant

_TRACE = "Трасса: "
_POSTED = "Дата проводки по карте получателя: "
_CREDIT = "Кредитование карты получателя по указанной возвратной трассе завершено."


@dataclass(frozen=True)
class _Posting:
    statement_id: str
    trace: str
    time: str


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


def _posting(source: SourceSnapshot, submissions: set[tuple[str, str]]) -> _Posting | None:
    """The supported statement has one trace and one posting, even outside the excerpt."""
    lines = [line.strip() for line in source.text.splitlines()]
    traces = [line.removeprefix(_TRACE) for line in lines if line.startswith(_TRACE)]
    times = [line.removeprefix(_POSTED) for line in lines if line.startswith(_POSTED)]
    if len(traces) != 1 or len(times) != 1 or lines.count(_CREDIT) != 1:
        return None
    matching = [time for trace, time in submissions if trace == traces[0]]
    if len(matching) != 1:
        return None
    try:
        if parse_instant(times[0]) < parse_instant(matching[0]):
            return None
    except (ValueError, OverflowError):
        return None
    return _Posting(source.source_id, traces[0], times[0])


def _cited_lines(source: SourceSnapshot, span: ResolvedFragment) -> Iterator[str]:
    """Read complete lines, not clipped parts of a negated statement."""
    for match in re.finditer(r"[^\n]+", source.text):
        if span.start_cp <= match.start() and match.end() <= span.end_cp:
            yield match[0].strip()


def check_refund_settlement(
    output: AssemblyOutput,
    context: ValidationContext,
    fragments: Sequence[ResolvedFragment],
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
        if s.kind == "document" and (posting := _posting(s, submissions))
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
            if not {_TRACE + posting.trace, _CREDIT} <= statement_lines:
                continue
            if (released or group == "facts" or traces) and traces != {posting.trace}:
                continue
            dated = _POSTED + posting.time in statement_lines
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
