"""Compare receipt and cancellation on the UTC timeline, keeping the original stamps."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import ValidationContext
from proofline.validation.result import ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import literal_timestamp_starts, parse_instant

type OrderValue = Literal["before_supplier_cancel", "after_supplier_cancel", "unconfirmed"]


def order_value(received: datetime, cancelled: datetime) -> OrderValue:
    if received == cancelled:
        return "unconfirmed"
    return "before_supplier_cancel" if received < cancelled else "after_supplier_cancel"


@dataclass(frozen=True, slots=True)
class WithdrawalOrder:
    received_utc: str
    cancelled_utc: str
    value: OrderValue
    difference: str


def _gap(delta: timedelta) -> str:
    hours, seconds = divmod(delta.seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = [
        f"{n} {unit}" for n, unit in ((delta.days, "дн."), (hours, "ч"), (minutes, "мин")) if n
    ]
    if delta.microseconds:
        parts.append(f"{seconds},{delta.microseconds:06d}".rstrip("0") + " с")
    elif seconds or not parts:
        parts.append(f"{seconds} с")
    return " ".join(parts)


def compare_order(output: AssemblyOutput) -> WithdrawalOrder | None:
    receipts = [e for e in output.timeline if e.event_type == "customer_withdrawal"]
    cancellations = [e for e in output.timeline if e.event_type == "supplier_cancelled"]
    if len(receipts) != 1 or len(cancellations) != 1:
        return None
    if receipts[0].time.role != "received" or cancellations[0].time.role != "occurred":
        return None
    try:
        received = parse_instant(receipts[0].time.value)
        cancelled = parse_instant(cancellations[0].time.value)
    except (ValueError, OverflowError):
        return None
    return WithdrawalOrder(
        received.isoformat().replace("+00:00", "Z"),
        cancelled.isoformat().replace("+00:00", "Z"),
        order_value(received, cancelled),
        _gap(abs(received - cancelled)),
    )


_LEG = re.compile(r"\bплечо\s+([\w-]+)\b", re.I)
_OPERATION = re.compile(
    r"\b(?:отменил[аи]?|отмен[её]н[ао]?|отмена поставщиком проведена|"
    r"снял[аи]? бронь|снято с исполнения)\b",
    re.I,
)
_OPERATION_LABEL = re.compile(r"(?:время отмены|дата отмены|бронирование отменено)\s*:\s*", re.I)


def _operation_issue(
    output: AssemblyOutput, context: ValidationContext, spans: Sequence[ResolvedFragment]
) -> ValidationIssue | None:
    """Match the operation on the cited line before comparing its time."""
    if "withdrawal_timing" not in context.requested_fact_keys:
        return None
    sources = {s.source_id: s for s in context.sources}
    targets = set(_LEG.findall(context.user_text))
    for event in output.timeline:
        if event.event_type == "customer_withdrawal":
            for item in event.evidence:
                targets.update(_LEG.findall(sources[item.source_id].text))

    for i, event in enumerate(output.timeline):
        if event.event_type != "supplier_cancelled":
            continue
        path = ("timeline", i, "evidence")
        rows = set()
        for span in spans:
            if span.path[:3] != path:
                continue
            text = sources[span.source_id].text
            for pos in literal_timestamp_starts(event.time.value, span, text):
                start = text.rfind("\n", 0, pos) + 1
                line = text[start:].split("\n", 1)[0]
                # The time must belong to the operation, not just share a line
                # with text about a cancellation.
                prefix = text[start:pos].strip()
                if _OPERATION_LABEL.fullmatch(prefix) or (
                    not prefix
                    and sources[span.source_id].kind == "provider_log"
                    and _OPERATION.search(line)
                    and not re.search(r"\bне\s+(?:отмен|снят)", line, re.I)
                ):
                    rows.add((span.source_id, line))
        if len(rows) != 1:
            return ValidationIssue(
                "withdrawal_order_unverified",
                path,
                "Нужна запись о самой отмене. Сверьте операцию в журнале поставщика.",
            )
        source_id, line = next(iter(rows))
        legs = set(_LEG.findall(line))
        if (legs or targets) and (len(targets) != 1 or legs != targets):
            detail = (
                f"В отказе указано плечо {next(iter(targets))}, а в отмене — {next(iter(legs))}. "
                "Выберите в журнале поездку из отказа."
                if len(targets) == len(legs) == 1
                else "Отказ и отмена должны относиться к одной поездке. Сверьте плечо маршрута "
                "в письме и в строке журнала."
            )
            return ValidationIssue("withdrawal_order_unverified", path, detail)
        if targets:
            target = next(iter(targets))
            candidates = [
                (s.source_id, row)
                for s in context.sources
                if s.kind == "provider_log"
                for row in s.text.splitlines()
                if target in _LEG.findall(row) and _OPERATION.search(row)
            ]
            if candidates != [(source_id, line)]:
                return ValidationIssue(
                    "withdrawal_order_unverified",
                    path,
                    "Не удалось однозначно определить отмену для выбранного плеча маршрута.",
                )
        for j, fact in enumerate(output.facts):
            if (
                fact.key not in {"withdrawal_timing", "cancellation_status"}
                or fact.value == "unconfirmed"
            ):
                continue
            proof = [s for s in spans if s.path[:2] == ("facts", j)]
            dated = [s for s in proof if re.search(r"\d{4}-\d\d-\d\dT\d\d:", s.fragment)]
            if (targets or dated) and not any(
                s.source_id == source_id and event.time.value in s.fragment for s in proof
            ):
                return ValidationIssue(
                    "withdrawal_order_unverified",
                    ("facts", j, "evidence"),
                    "В факте и событии нужна одна и та же запись об отмене.",
                )
    return None


def check_withdrawal_order(
    output: AssemblyOutput, context: ValidationContext, spans: Sequence[ResolvedFragment]
) -> list[ValidationIssue]:
    if issue := _operation_issue(output, context, spans):
        return [issue]
    claims = [
        (i, f.value)
        for i, f in enumerate(output.facts)
        if f.key == "withdrawal_timing"
        and f.value in {"before_supplier_cancel", "after_supplier_cancel"}
    ]
    if not claims:
        return []
    order = compare_order(output)
    if order is None:
        return [
            ValidationIssue("withdrawal_order_unverified", ("facts", i, "value")) for i, _ in claims
        ]
    if order.value == "unconfirmed":
        return [ValidationIssue("withdrawal_order_equal", ("facts", i, "value")) for i, _ in claims]

    def stamp(value: str) -> str:
        return value.removesuffix("Z").replace("T", " ") + " UTC"

    direction = "раньше" if order.value == "before_supplier_cancel" else "позже"
    return [
        ValidationIssue(
            "withdrawal_order_mismatch",
            ("facts", i, "value"),
            f"Отмена — {stamp(order.cancelled_utc)}. Отказ получен {stamp(order.received_utc)}, "
            f"на {order.difference} {direction} отмены.",
        )
        for i, value in claims
        if value != order.value
    ]
