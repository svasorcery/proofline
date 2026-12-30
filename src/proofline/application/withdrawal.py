"""Continue a request for an original and its delivery receipt on immutable sources."""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from proofline.application.commands import WithdrawalDocument, WithdrawalEvidenceCreate
from proofline.application.errors import ApplicationError
from proofline.domain.assembly import AssemblyOutput, EventTime, Evidence, FollowUp, TimelineEvent
from proofline.domain.case_evidence import WITHDRAWAL_PROOF_REQUIREMENTS
from proofline.domain.inputs import AnalysisInput, SnapshotSource, additional_sources
from proofline.domain.mail import RECEIVED, SENT, header_values, message_id, same_message
from proofline.validation.support_form import form_submission
from proofline.validation.timestamps import parse_instant
from proofline.validation.withdrawal_order import order_value


class WithdrawalProof(BaseModel):
    """Only operator selections are stored here. The revision binds their text and versions."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    original_id: str | None = None
    receipt_id: str | None = None
    pending_ids: list[str] = Field(default_factory=list)


def withdrawal_sources(
    previous: AnalysisInput, current: AnalysisInput, body: AssemblyOutput, proof: WithdrawalProof
) -> list[str]:
    if (
        (proof.original_id and proof.receipt_id)
        or body.follow_up.action != "ask_user"
        or not set(body.follow_up.requirements).intersection(WITHDRAWAL_PROOF_REQUIREMENTS)
        or not any(f.key == "withdrawal_timing" and f.value == "unconfirmed" for f in body.facts)
        or not any(f.key == "cancellation_status" and f.value == "confirmed" for f in body.facts)
        or any(e.event_type == "customer_withdrawal" for e in body.timeline)
        or len([e for e in body.timeline if e.event_type == "supplier_cancelled"]) != 1
    ):
        return []
    added = additional_sources(previous, current)
    if added is None:
        return []
    return proof.pending_ids + [
        s.source_id for s in added if s.kind in {"document", "provider_log", "guest_message"}
    ]


def _invalid(code: str) -> ApplicationError:
    return ApplicationError(code, "Check the selected withdrawal documents.", status_code=422)


def _document(
    ref: WithdrawalDocument | None, candidates: list[str], sources: dict[str, SnapshotSource]
) -> SnapshotSource | None:
    if ref is None:
        return None
    source = sources.get(ref.source_id)
    if not source or ref.source_id not in candidates or source.version_id != ref.source_version_id:
        raise _invalid("INVALID_REPLY_SOURCE")
    return source


def _time(text: str, labels: str, error: str) -> tuple[str, datetime]:
    try:
        (value,) = header_values(text, labels)
        return value.strip(), parse_instant(value.strip())
    except (ValueError, OverflowError) as exc:
        raise _invalid(error) from exc


def _identity(text: str) -> str | None:
    try:
        return message_id(text)
    except ValueError as exc:
        raise _invalid("WITHDRAWAL_MESSAGE_MISMATCH") from exc


def can_continue_withdrawal(issues: list[dict[str, JsonValue]]) -> bool:
    """The document workflow itself restores a missing form send on its child."""
    return all(issue["code"] == "support_form_send_missing" for issue in issues)


def apply_withdrawal(
    previous: AssemblyOutput,
    snapshot: AnalysisInput,
    proof: WithdrawalProof,
    candidates: list[str],
    command: WithdrawalEvidenceCreate,
) -> tuple[AssemblyOutput, WithdrawalProof]:
    if (command.original and proof.original_id) or (command.receipt and proof.receipt_id):
        raise _invalid("WITHDRAWAL_PROOF_CONFLICT")
    sources = {s.source_id: s for s in snapshot.catalog if s.included}
    original = (
        sources[proof.original_id]
        if proof.original_id
        else _document(command.original, candidates, sources)
    )
    receipt = (
        sources[proof.receipt_id]
        if proof.receipt_id
        else _document(command.receipt, candidates, sources)
    )
    body = previous.model_copy(deep=True)
    fact = next(f for f in body.facts if f.key == "withdrawal_timing")
    cancellation = next(e for e in body.timeline if e.event_type == "supplier_cancelled")
    form = form_submission(snapshot.to_validation_context())
    if form and not any(
        e.event_type == "customer_replied"
        and parse_instant(e.time.value) == parse_instant(form.sent_at)
        for e in body.timeline
    ):
        body.timeline.insert(form.position(body), form.event(body))
    missing = list(WITHDRAWAL_PROOF_REQUIREMENTS)
    proof_items: list[Evidence] = []
    sent = delivered = None
    original_message_id = receipt_message_id = None
    if original:
        text = original.version().text
        original_message_id = _identity(text)
        sent_at, sent = _time(text, SENT, "INVALID_WITHDRAWAL_ORIGINAL")
        # A document title and headers alone cannot be the customer's instruction.
        content = re.split(rf"^(?:{SENT})[ \t]*:.*$", text, flags=re.I | re.M)[1]
        if original.kind == "provider_log" or not any(
            line.strip() and not re.match(r"^[\w-]+(?: [\w-]+){0,3}:", line)
            for line in content.splitlines()
        ):
            raise _invalid("INVALID_WITHDRAWAL_ORIGINAL")
        letter = Evidence(source_id=original.source_id, fragments=[text])
        proof_items.append(letter)
        missing.remove("original_customer_message")
        if not proof.original_id:
            body.timeline.append(
                TimelineEvent(
                    event_type="customer_replied",
                    time=EventTime(value=sent_at, role="sent"),
                    evidence=[letter],
                )
            )
    if receipt:
        text = receipt.version().text
        if receipt.kind == "guest_message":
            raise _invalid("INVALID_DELIVERY_RECEIPT")
        receipt_message_id = _identity(text)
        received_at, delivered = _time(text, RECEIVED, "INVALID_DELIVERY_RECEIPT")
        if original != receipt:
            proof_items.append(Evidence(source_id=receipt.source_id, fragments=[text]))
        missing.remove("delivery_receipt")
    if original and receipt and sent and delivered:
        if not same_message(original_message_id, receipt_message_id, combined=original == receipt):
            raise _invalid("WITHDRAWAL_MESSAGE_MISMATCH")
        if delivered < sent:
            raise _invalid("WITHDRAWAL_DATE_CONFLICT")
        cancelled = parse_instant(cancellation.time.value)
        fact.value = order_value(delivered, cancelled)
        body.timeline.append(
            TimelineEvent(
                event_type="customer_withdrawal",
                time=EventTime(value=received_at, role="received"),
                evidence=proof_items,
            )
        )
    fact.evidence = [*proof_items, *cancellation.evidence]
    body.timeline.sort(key=lambda e: parse_instant(e.time.value))
    remaining = [
        key for key in previous.follow_up.requirements if key not in WITHDRAWAL_PROOF_REQUIREMENTS
    ]
    remaining.extend(missing)
    body.follow_up = FollowUp(
        action="ask_user" if remaining else "none", locator=None, requirements=remaining
    )
    body.readiness = "request_evidence" if remaining else "human_review"
    selected = {ref.source_id for ref in (command.original, command.receipt) if ref}
    return body, WithdrawalProof(
        original_id=original.source_id if original else None,
        receipt_id=receipt.source_id if receipt else None,
        pending_ids=[key for key in candidates if key not in selected] if missing else [],
    )


def require_preserved_proof(before: AssemblyOutput, after: AssemblyOutput) -> None:
    """A general edit cannot change the comparison or discard an outstanding document."""

    def bound_fields(body: AssemblyOutput) -> tuple[object, ...]:
        return (
            [f for f in body.facts if f.key in {"withdrawal_timing", "cancellation_status"}],
            [
                e
                for e in body.timeline
                if e.event_type in {"customer_withdrawal", "supplier_cancelled", "customer_replied"}
            ],
            [key for key in body.follow_up.requirements if key in WITHDRAWAL_PROOF_REQUIREMENTS],
        )

    if bound_fields(before) != bound_fields(after) or (
        before.follow_up.action == "ask_user" and after.follow_up.action != "ask_user"
    ):
        raise _invalid("WITHDRAWAL_PROOF_CONFLICT")
