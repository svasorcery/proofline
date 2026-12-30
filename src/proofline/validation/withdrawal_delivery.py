"""Link a claimed withdrawal to its own delivery, even when headers are not quoted."""

import re
from collections.abc import Sequence

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.mail import RECEIVED, SENT, header_values, message_id, same_message
from proofline.domain.sources import ValidationContext
from proofline.validation.result import FieldPath, ResolvedFragment, ValidationIssue
from proofline.validation.timestamps import literal_timestamp_starts

_RECEIPT_LABEL = re.compile(rf"(?:{RECEIVED})[ \t]*:[ \t]*", re.I)


def check_withdrawal_delivery(
    output: AssemblyOutput, context: ValidationContext, fragments: Sequence[ResolvedFragment]
) -> list[ValidationIssue]:
    claims: list[tuple[FieldPath, str | None]] = [
        (("facts", i, "evidence"), None)
        for i, fact in enumerate(output.facts)
        if fact.key == "withdrawal_timing" and fact.value != "unconfirmed"
    ]
    claims.extend(
        (("timeline", i, "evidence"), event.time.value)
        for i, event in enumerate(output.timeline)
        if event.event_type == "customer_withdrawal"
    )
    if not claims:
        return []
    sources = {s.source_id: s for s in context.sources}
    letters = {
        k
        for k, s in sources.items()
        if s.kind in {"document", "guest_message"} and header_values(s.text, SENT)
    }
    receipts = {
        k
        for k, s in sources.items()
        if s.kind in {"document", "provider_log"} and header_values(s.text, RECEIVED)
    }
    identified = {k for k, s in sources.items() if header_values(s.text, "Message-ID")}
    separate = bool(identified or (letters and receipts and len(letters | receipts) > 1))

    issues: list[ValidationIssue] = []
    for path, at in claims:
        # A combined original needs no Message-ID. Its event must still cite
        # the supplier's own receipt, not a forwarding gateway timestamp.
        if at is None and not separate:
            continue
        spans = [s for s in fragments if s.path[:3] == path]
        cited = {s.source_id for s in spans}
        originals = cited & letters
        deliveries = cited & receipts
        unknown = ValidationIssue("withdrawal_message_unverified", path)
        if at and not receipts:
            issues.append(
                ValidationIssue(
                    "withdrawal_message_unverified",
                    path,
                    "Получение отказа поставщиком не подтверждено. Приём письма посредником "
                    "не доказывает доставку адресату. Запросите подтверждение доставки поставщику.",
                )
            )
            continue
        if len(originals) != 1 or len(deliveries) != 1:
            issues.append(unknown)
            continue
        letter = sources[next(iter(originals))]
        receipt = sources[next(iter(deliveries))]
        try:
            sent_id = message_id(letter.text)
            received_id = message_id(receipt.text)
        except ValueError:
            issues.append(unknown)
            continue
        if not same_message(sent_id, received_id, combined=letter == receipt):
            if sent_id and received_id:
                issues.append(
                    ValidationIssue(
                        "withdrawal_message_mismatch",
                        path,
                        f"Отказ отправлен с Message-ID {sent_id}. "
                        f"Квитанция подтверждает доставку другого письма — {received_id}.",
                    )
                )
            else:
                issues.append(unknown)
            continue
        # A third identified document, a second receipt stamp or an unrelated
        # timestamp on the same thread must not supply a different delivery.
        stamps = header_values(receipt.text, RECEIVED)
        if (
            (cited & identified) - (originals | deliveries)
            or len(stamps) != 1
            or (
                at is not None
                and (
                    stamps[0].strip() != at
                    or not any(
                        _RECEIPT_LABEL.fullmatch(
                            receipt.text[receipt.text.rfind("\n", 0, pos) + 1 : pos]
                        )
                        for s in spans
                        if s.source_id == receipt.source_id
                        for pos in literal_timestamp_starts(at, s, receipt.text)
                    )
                )
            )
        ):
            issues.append(unknown)
    # The same failed link often supports both a fact and its event.
    return list({issue.message: issue for issue in issues}.values())
