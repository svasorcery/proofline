"""Separate a released hold or a refund submission from a credit to the customer."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import SourceSnapshot, ValidationContext
from proofline.validation.result import FieldPath, ResolvedFragment, ValidationIssue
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
_RECEIPT = re.compile(r"Покупка ([\w-]+)\. Код возврата ([\w-]+)\.", re.I)


def bank_trace(line: str) -> str | None:
    if receipt := _RECEIPT.fullmatch(line):
        return receipt[2]
    return next((line[len(f.trace) :] for f in _FORMATS if line.startswith(f.trace)), None)


@dataclass(frozen=True)
class _Posting:
    statement_id: str
    trace: str
    time: str
    proof: frozenset[str]
    dated_line: str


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


def _receipt_credit(lines: list[str], receipt: str, ledger: SourceSnapshot) -> str | None:
    """A signed credit must refer to the same receipt and amount as the original charge."""
    if len(lines) != 3:
        return None
    row = _ledger_row(lines[1])
    if not row or row[1] != "кредит":
        return None
    credit = re.fullmatch(r"возврат по чеку ([\w-]+), \+(\d+(?:[.,]\d+)? [A-Z]{3})\.?", row[2])
    if not credit or credit[1] != receipt or not re.search("[1-9]", credit[2]):
        return None
    captures = [
        r[2] for line in ledger.text.splitlines() if (r := _ledger_row(line)) and r[1] == "capture"
    ]
    if len(captures) != 1 or not re.search(
        rf"(?<![\d.,-]){re.escape(credit[2])}, чек {re.escape(receipt)}\.?$", captures[0]
    ):
        return None
    if not re.fullmatch(
        r"Зачислено на карту [•*]*\d+\. Операция проведена окончательно(?:, остаток увеличен)?\.?",
        lines[2],
    ):
        return None
    return row[0]


def _posting(source: SourceSnapshot, ledgers: list[SourceSnapshot]) -> _Posting | None:
    """Resolve one request by trace, then keep the actual proof lines for both checks."""
    lines = [line.strip() for line in source.text.splitlines() if line.strip()]
    links = [(line, trace) for line in lines if (trace := bank_trace(line)) is not None]
    if len(links) != 1:
        return None
    link, trace = links[0]
    requests = [
        (ledger, entry[1])
        for ledger in ledgers
        for line in ledger.text.splitlines()
        if (entry := _submission(line)) and entry[0] == trace
    ]
    if len(requests) != 1:
        return None
    ledger, submitted = requests[0]
    if receipt := _RECEIPT.fullmatch(link):
        # Ignore a statement heading, but require one complete, contiguous transaction.
        record = lines[lines.index(link) :]
        at = _receipt_credit(record, receipt[1], ledger)
        if not at:
            return None
        posting = _Posting(source.source_id, trace, at, frozenset(record), record[1])
    else:
        fields = next(f for f in _FORMATS if link.startswith(f.trace))
        dates = [line for line in lines if any(line.startswith(f.posted) for f in _FORMATS)]
        credits = [line for line in lines if any(line == f.credit for f in _FORMATS)]
        if len(dates) != 1 or not dates[0].startswith(fields.posted) or credits != [fields.credit]:
            return None
        posting = _Posting(
            source.source_id,
            trace,
            dates[0].removeprefix(fields.posted),
            frozenset((link, fields.credit)),
            dates[0],
        )
    try:
        if parse_instant(posting.time) < parse_instant(submitted):
            return None
    except (ValueError, OverflowError):
        return None
    return posting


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
    pending = [
        i
        for i, f in enumerate(output.facts)
        if f.key == "payment_outcome"
        and f.value == "refund_pending"
        and "bank_settlement_document" in output.follow_up.requirements
    ]
    if not facts and not events and not pending:
        return []
    sources = {s.source_id: s for s in context.sources}
    ledgers = [s for s in context.sources if s.kind == "payment_ledger"]
    ledger = [line for s in ledgers for line in s.text.splitlines()]
    released = (
        any(e.event_type == "authorization_released" for e in output.timeline)
        or any(
            f.key == "payment_outcome" and f.value == "authorization_release" for f in output.facts
        )
        or any(row[1] == "auth.reverse" for line in ledger if (row := _ledger_row(line)))
    )
    postings = [
        posting
        for s in context.sources
        if s.kind == "document" and (posting := _posting(s, ledgers))
    ]

    # Keep evidence local to each claim, even when two claims cite the same document.
    documents: dict[tuple[FieldPath, str], set[str]] = {}
    traces: dict[FieldPath, set[str]] = {}
    for span in fragments:
        claim = span.path[:2]
        source = sources[span.source_id]
        lines = _cited_lines(source, span)
        if source.kind == "document":
            documents.setdefault((claim, span.source_id), set()).update(lines)
        elif source.kind == "payment_ledger":
            traces.setdefault(claim, set()).update(
                entry[0] for line in lines if (entry := _submission(line))
            )

    def cited(group: str, index: int) -> dict[_Posting, bool]:
        # A fact links the request to the credit. An event dates that same credit.
        # With a hold release, retain the stricter proof in both sets of citations.
        selected = traces.get((group, index), set())
        matches = {}
        for posting in postings:
            statement_lines = documents.get(((group, index), posting.statement_id), set())
            if not posting.proof <= statement_lines:
                continue
            if (released or group == "facts" or selected) and selected != {posting.trace}:
                continue
            dated = posting.dated_line in statement_lines
            if dated or not released:
                matches[posting] = dated
        return matches

    issues: list[ValidationIssue] = []
    if pending and len(postings) == len(ledgers) == 1:
        posting = postings[0]
        for index in pending:
            if traces.get(("facts", index)) == {posting.trace}:
                issues.append(
                    ValidationIssue(
                        "refund_fact_event_conflict",
                        ("facts", index, "value"),
                        f"В выписке уже есть зачисление по коду {posting.trace}. "
                        "Сверьте его с журналом, прежде чем снова запрашивать выписку.",
                    )
                )
    verified: set[_Posting] = set()
    for index, event in events:
        linked = cited("timeline", index)
        matches = {p for p, dated in linked.items() if dated and p.time == event.time.value}
        if len(matches) == 1:
            verified.update(matches)
            continue
        posting = next(iter(linked)) if len(linked) == 1 else None
        if (
            not released
            and posting
            and posting.dated_line.startswith(_ARN.posted)
            and posting.time != event.time.value
        ):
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
