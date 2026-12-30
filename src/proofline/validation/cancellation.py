"""Bind a passenger notice and the supplier's actual cancellation to one booking."""

import re
from dataclasses import dataclass

from proofline.domain.assembly import AssemblyOutput, Evidence
from proofline.domain.mail import RECEIVED, header_values
from proofline.domain.sources import ValidationContext
from proofline.validation.timestamps import _PASSENGER_MAIL, parse_instant
from proofline.validation.withdrawal_order import OrderValue, order_value

_BOOKING = re.compile(r"\bзаказ\s+([\w]+(?:-[\w]+)+)(?=[.,\s]|$)", re.I)
_OPERATION = re.compile(
    r"(?P<at>\S+)\s*\|\s*(?P<booking>[\w-]+)\s*\|\s*"
    r"(?:оператор(?: причала)?|поставщик|перевозчик) снял бронь"
    r"(?: по решению перевозчика)?[.]?",
    re.I,
)


@dataclass(frozen=True)
class CancellationReview:
    booking_id: str
    cancelled_at: str
    received_at: str
    notified_at: str
    operation: Evidence
    receipt: Evidence
    notice: Evidence
    value: OrderValue
    position: int


def cancellation_review(
    body: AssemblyOutput, context: ValidationContext
) -> CancellationReview | None:
    """Only offer a replacement when the full selected sources agree on the order ID."""
    cancellations = [e for e in body.timeline if e.event_type == "supplier_cancelled"]
    receipts = [e for e in body.timeline if e.event_type == "customer_withdrawal"]
    if len(cancellations) != 1 or len(receipts) != 1 or len(receipts[0].evidence) != 1:
        return None
    notices = []
    operations = []
    for source in context.sources:
        for line in source.text.splitlines():
            if source.kind == "document":
                prefix, _, stamp = line.rpartition(": ")
                if not stamp or not _PASSENGER_MAIL.fullmatch(prefix + ": "):
                    continue
                notices.append((source, line, stamp))
            elif source.kind == "provider_log" and (match := _OPERATION.fullmatch(line.strip())):
                operations.append((source, line, match["booking"], match["at"]))
    if len(notices) != 1 or len(operations) != 1:
        return None
    notice, mail_line, notified = notices[0]
    log, log_line, booking, cancelled = operations[0]
    if _BOOKING.findall(notice.text) != [booking] or context.booking_id not in (None, booking):
        return None
    receipt = receipts[0]
    letter = next(
        (s for s in context.sources if s.source_id == receipt.evidence[0].source_id), None
    )
    received = receipt.time.value
    if (
        letter is None
        or letter.kind not in {"guest_message", "document"}
        or letter.source_id == notice.source_id
        or header_values(letter.text, RECEIVED) != [received]
    ):
        return None
    if not any(
        re.search(rf"(?<![\w-]){re.escape(booking)}(?![\w-])", f)
        for f in receipt.evidence[0].fragments
    ):
        return None
    if not any(received in f for f in receipt.evidence[0].fragments):
        return None
    try:
        actual = parse_instant(cancelled)
        if actual > parse_instant(notified):
            return None
        value = order_value(parse_instant(received), actual)
        position = sum(
            parse_instant(e.time.value) < actual
            for e in body.timeline
            if e.event_type != "supplier_cancelled"
        )
    except (ValueError, OverflowError):
        return None
    if value == "unconfirmed":
        return None
    event = cancellations[0]
    if len(event.evidence) != 1 or (event.evidence[0].source_id, event.time.value) not in {
        (notice.source_id, notified),
        (log.source_id, cancelled),
    }:
        return None
    return CancellationReview(
        booking,
        cancelled,
        received,
        notified,
        Evidence(source_id=log.source_id, fragments=[log_line]),
        receipt.evidence[0],
        Evidence(source_id=notice.source_id, fragments=[mail_line]),
        value,
        position,
    )
