"""Read projections keep input freshness, validation and human decisions separate."""

from collections import defaultdict
from typing import Any

from pydantic import JsonValue
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy import case as sql_case
from sqlalchemy.orm import Session, aliased

from proofline.application.departure import reply_candidates
from proofline.application.state import current_input
from proofline.application.views import (
    CaseDetail,
    CaseStatus,
    CaseSummary,
    DecisionView,
    ProposalView,
    RunView,
    SourceVersionSummary,
    SourceView,
    ValidationView,
)
from proofline.application.withdrawal import (
    WithdrawalProof,
    can_continue_withdrawal,
    withdrawal_sources,
)
from proofline.domain.assembly import AssemblyOutput
from proofline.domain.hotel_reply import (
    ROOM_CONDITIONS,
    RoomOffer,
    confirmed_by_reply,
    reply_sources,
)
from proofline.domain.inputs import AnalysisInput, canonical_json, json_digest
from proofline.persistence.models import (
    AnalysisRun,
    Case,
    ProposalRevision,
    RelocationHandoff,
    ReviewDecision,
    Source,
    SourceVersion,
    ValidationCheck,
)
from proofline.validation.authorization import release_review
from proofline.validation.cancellation import cancellation_review
from proofline.validation.hotel import hotel_review
from proofline.validation.support_form import form_submission
from proofline.validation.withdrawal_order import compare_order


def case_summary_query(
    profile: str,
) -> Select[
    Case,
    str,
    str | None,
    RelocationHandoff,
    str | None,
    dict[str, JsonValue],
    list[dict[str, JsonValue]],
]:
    latest = select(
        ValidationCheck.id.label("id"),
        ValidationCheck.proposal_revision_id.label("proposal_id"),
        func.row_number()
        .over(
            partition_by=ValidationCheck.proposal_revision_id,
            order_by=(ValidationCheck.created_at.desc(), ValidationCheck.id.desc()),
        )
        .label("rank"),
    ).subquery()
    reviewed_check = aliased(ValidationCheck)
    status = sql_case(
        (Case.closed_at.is_not(None), "closed"),
        (ProposalRevision.id.is_(None), "unanalysed"),
        (ProposalRevision.content_revision != Case.content_revision, "stale"),
        (
            or_(ValidationCheck.id.is_(None), ValidationCheck.profile_version != profile),
            "needs_revalidation",
        ),
        (
            and_(ReviewDecision.id.is_not(None), reviewed_check.profile_version != profile),
            "needs_revalidation",
        ),
        (ReviewDecision.kind == "reject", "rejected"),
        (ValidationCheck.result == "blocked_for_approval", "blocked_for_approval"),
        (ReviewDecision.kind == "approve", "approved"),
        else_="needs_operator_review",
    ).label("display_status")
    run_status = (
        select(AnalysisRun.status)
        .where(AnalysisRun.case_id == Case.id)
        .order_by(
            (AnalysisRun.status == "running").desc(),
            AnalysisRun.started_at.desc(),
            AnalysisRun.id.desc(),
        )
        .limit(1)
        .correlate(Case)
        .scalar_subquery()
    )
    metadata = ProposalRevision.room_offer
    next_step = sql_case(
        (metadata["stay_source_id"].astext.is_not(None), "close_without_relocation"),
        (metadata["decline_source_id"].astext.is_not(None), "clarify_after_decline"),
        (
            metadata["unavailable"]["next_step"].astext.is_not(None),
            metadata["unavailable"]["next_step"].astext,
        ),
        (
            and_(
                metadata["street_consent_source_id"].astext.is_not(None),
                metadata["sources"]["quiet_room"].astext.is_(None),
            ),
            "request_quiet_room",
        ),
    )
    latest_handoff = (
        select(RelocationHandoff.id)
        .where(RelocationHandoff.case_id == Case.id)
        .order_by(RelocationHandoff.result_case_version.desc())
        .limit(1)
        .correlate(Case)
        .scalar_subquery()
    )
    return (
        select(
            Case,
            status,
            run_status,
            RelocationHandoff,
            next_step,
            ProposalRevision.body,
            ValidationCheck.issues,
        )
        .select_from(Case)
        .outerjoin(RelocationHandoff, RelocationHandoff.id == latest_handoff)
        .outerjoin(ProposalRevision, Case.current_proposal_revision_id == ProposalRevision.id)
        .outerjoin(latest, and_(latest.c.proposal_id == ProposalRevision.id, latest.c.rank == 1))
        .outerjoin(ValidationCheck, ValidationCheck.id == latest.c.id)
        .outerjoin(ReviewDecision, ReviewDecision.proposal_revision_id == ProposalRevision.id)
        .outerjoin(reviewed_check, ReviewDecision.validation_check_id == reviewed_check.id)
    )


def _review_hint(body: AssemblyOutput, issues: list[dict[str, JsonValue]]) -> str:
    """Use structured findings. A quoted phrase alone cannot establish a current status."""
    codes = {str(issue.get("code")) for issue in issues}
    for issue in issues:
        path = issue.get("path")
        if isinstance(path, list) and path[:1] == ["timeline"]:
            if issue.get("code") == "withdrawal_order_unverified":
                return "Сверьте поездку в отказе и в журнале отмен."
            if issue.get("code") == "withdrawal_message_unverified":
                return "Проверьте, кто получил письмо об отказе."
    if codes & {"notification_time_used_as_cancellation", "document_time_used_as_cancellation"}:
        return "Сверьте время отмены по журналу с отметкой уведомления."
    if any(code.startswith("authorization_release_") for code in codes):
        return "Сверьте плановый срок и фактическое снятие резерва в журнале."
    if any(code.startswith("hotel_") for code in codes):
        return "Сверьте ответ гостя с данными отеля."
    if "departure_reply_already_received" in codes:
        return "Проверьте полученное письмо перед повторным запросом."
    if "refund_posting_time_mismatch" in codes:
        return "Сравните время зачисления и дату выдачи справки."
    if any(code.startswith("withdrawal_order_") for code in codes):
        return "Сравните время получения отказа и отмены в UTC."
    if codes & {"withdrawal_message_mismatch", "withdrawal_message_unverified"}:
        return "Сверьте Message-ID в оригинале отказа и в квитанции о доставке."
    if codes & {"refund_booking_mismatch", "refund_booking_unverified"}:
        return "Сверьте бронь клиента с операцией в реестре и зачислением из выписки."
    if "support_form_send_missing" in codes:
        return "Сверьте отправку формы с её получением и добавьте пропущенную отправку."
    facts = {f.key: f.value for f in body.facts}
    requirements = body.follow_up.requirements
    if "payment_outcome" in facts:
        match facts["payment_outcome"]:
            case "refund_settled":
                return "Сверьте номер трассы или ARN и дату зачисления с документом банка."
            case "authorization_release":
                return "Проверьте снятие резерва и убедитесь, что списания не было."
            case "unconfirmed":
                return "Сверьте статус платежа по журналу и документам банка."
            case _:
                return "Проверьте статус запроса в банк и наличие проводки по карте."
    if "withdrawal_timing" in facts:
        if "original_customer_message" in requirements and "delivery_receipt" in requirements:
            return "Проверьте, есть ли оригинал отказа и подтверждение его доставки."
        if "delivery_receipt" in requirements:
            return "Проверьте, когда поставщик получил письмо клиента."
        if "original_customer_message" in requirements:
            return "Сверьте текст отказа в оригинале письма с квитанцией."
        return "Сравните время получения отказа с фактической отменой у поставщика."
    if "alternative_acceptance" in facts:
        if facts["alternative_acceptance"] == "not_accepted":
            return "Проверьте отказ клиента по его ответу на предложение."
        if "quiet_room" in requirements and "courtyard_windows" in requirements:
            return "Проверьте тишину и окна во двор для одного номера. Согласие гостя условное."
        if "quiet_room" in requirements:
            return "Проверьте подтверждение тишины для предложенного номера."
        if "courtyard_windows" in requirements:
            return "Проверьте, что окна этого номера выходят во двор."
        if facts["alternative_acceptance"] == "conditional":
            return "Сверьте условия гостя с ответом отеля по выбранному номеру."
        return "Сверьте предложение поставщика с полным ответом клиента и временем получения."
    return "Проверьте факты и хронологию по первичным источникам."


def _case_fields(
    case: Case,
    status: str,
    run_status: str | None,
    handoff: RelocationHandoff | None,
    next_step: str | None,
    body: dict[str, JsonValue] | None,
    issues: list[dict[str, JsonValue]] | None,
) -> dict[str, Any]:
    reviewable = status in {"needs_operator_review", "blocked_for_approval"}
    return {
        "id": case.id,
        "title": case.title,
        "version": case.version,
        "content_revision": case.content_revision,
        "current_proposal_revision_id": case.current_proposal_revision_id,
        "status": status,
        "analysis_running": run_status == "running",
        "latest_run_status": run_status,
        "review_hint": _review_hint(AssemblyOutput.model_validate(body), issues or [])
        if body and reviewable
        else None,
        "blocking_issue_count": len(issues or []) if reviewable else 0,
        "hotel_next_step": next_step if status == "approved" else None,
        "relocation": handoff,
        "relocation_history": handoff.history if handoff else [],
        "closed_at": case.closed_at,
        "created_at": case.created_at,
        "updated_at": case.updated_at,
    }


def case_summary(
    case: Case,
    status: str,
    run_status: str | None,
    handoff: RelocationHandoff | None,
    next_step: str | None,
    body: dict[str, JsonValue] | None,
    issues: list[dict[str, JsonValue]] | None,
) -> CaseSummary:
    return CaseSummary.model_validate(
        _case_fields(case, status, run_status, handoff, next_step, body, issues)
    )


def case_detail(session: Session, case: Case, profile: str) -> CaseDetail:
    _, status, run_status, handoff, next_step, body, issues = session.execute(
        case_summary_query(profile).where(Case.id == case.id)
    ).one()
    versions: dict[str, list[SourceVersionSummary]] = defaultdict(list)
    for version in session.scalars(
        select(SourceVersion)
        .where(SourceVersion.case_id == case.id)
        .order_by(SourceVersion.source_id, SourceVersion.sequence)
    ):
        versions[version.source_id].append(SourceVersionSummary.model_validate(version))
    sources = [
        SourceView.model_validate(
            {
                "case_id": source.case_id,
                "source_id": source.source_id,
                "kind": source.kind,
                "locator": source.locator,
                "title": source.title,
                "trust": source.trust,
                "position": source.position,
                "included": source.included,
                "current_version_id": source.current_version_id,
                "versions": versions[source.source_id],
            }
        )
        for source in session.scalars(
            select(Source).where(Source.case_id == case.id).order_by(Source.position)
        )
    ]
    return CaseDetail.model_validate(
        {
            **_case_fields(case, status, run_status, handoff, next_step, body, issues),
            "user_text": case.user_text,
            "requested_fact_keys": case.requested_fact_keys,
            "money": case.money,
            "context": case.context,
            "sources": sources,
        }
    )


def run_view(session: Session, run: AnalysisRun) -> RunView:
    proposal_id = session.scalar(
        select(ProposalRevision.id).where(ProposalRevision.analysis_run_id == run.id)
    )
    return RunView.model_validate(
        {
            "id": run.id,
            "case_id": run.case_id,
            "mode": run.mode,
            "status": run.status,
            "content_revision": run.content_revision,
            "base_case_version": run.base_case_version,
            "input_digest": run.input_digest,
            "snapshot": AnalysisInput.model_validate_json(canonical_json(run.snapshot)),
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "generation_profile": run.generation_profile,
            "raw_output": run.raw_output,
            "usage": run.usage,
            "error": run.error,
            "proposal_revision_id": proposal_id,
        }
    )


def room_offer(
    session: Session, revision: ProposalRevision, body: AssemblyOutput, snapshot: AnalysisInput
) -> RoomOffer | None:
    if revision.room_offer and revision.room_offer.get("decline_source_id"):
        return RoomOffer.model_validate(revision.room_offer)
    if not any(f.key == "alternative_acceptance" and f.value == "conditional" for f in body.facts):
        return None
    while revision.parent_revision_id and revision.origin == "operator":
        if revision.room_offer is not None:
            offer = RoomOffer.model_validate(revision.room_offer)
            acceptance = next(f for f in body.facts if f.key == "alternative_acceptance")
            cited = {e.source_id for e in acceptance.evidence}
            # At least one separate source must still attest to the guest's own answer.
            known = offer.evidence_ids()
            if offer.street_consent_source_id:
                known.add(offer.street_consent_source_id)
            if not known < cited:
                return None
            return offer
        parent = session.get(ProposalRevision, revision.parent_revision_id)
        if parent is None or parent.case_id != revision.case_id:
            break
        before = AssemblyOutput.model_validate(parent.body)
        if parent.content_revision != revision.content_revision:
            previous = AnalysisInput.model_validate_json(canonical_json(parent.snapshot))
            sources = reply_sources(previous, snapshot, before)
            received = confirmed_by_reply(before, body, sources)
            if not received:
                break
            # Historical replies had no room identity. Never pool them across letters.
            acceptance = next(f for f in body.facts if f.key == "alternative_acceptance")
            source = acceptance.evidence[-1].source_id
            return RoomOffer(number=None, sources={key: source for key in received})
        elif before.facts != body.facts:
            # Editing the guest's statement or its evidence invalidates inherited confirmations.
            break
        revision, body = parent, before
    return None


def proposal_view(
    session: Session, proposal: ProposalRevision, case: Case, profile: str
) -> ProposalView:
    checks = session.scalars(
        select(ValidationCheck)
        .where(ValidationCheck.proposal_revision_id == proposal.id)
        .order_by(ValidationCheck.created_at, ValidationCheck.id)
    ).all()
    latest = checks[-1] if checks else None
    decision = session.scalar(
        select(ReviewDecision).where(ReviewDecision.proposal_revision_id == proposal.id)
    )
    decision_check = next(
        (check for check in checks if decision and check.id == decision.validation_check_id), None
    )
    active = case.current_proposal_revision_id == proposal.id
    stale = case.content_revision != proposal.content_revision
    validation_current = latest is not None and latest.profile_version == profile
    decision_profile_current = (
        decision_check is not None and decision_check.profile_version == profile
    )
    status: CaseStatus
    if stale:
        status = "stale"
    elif not validation_current or (decision is not None and not decision_profile_current):
        status = "needs_revalidation"
    elif decision is not None and decision.kind == "reject":
        status = "rejected"
    elif latest is not None and latest.result == "blocked_for_approval":
        status = "blocked_for_approval"
    elif decision is not None:
        status = "approved"
    else:
        status = "needs_operator_review"
    decision_current = (
        decision is not None
        and active
        and not stale
        and validation_current
        and decision_profile_current
        and decision.body_sha256 == proposal.body_sha256
        and decision.source_bindings_digest == json_digest(proposal.source_bindings)
        and status in {"approved", "rejected"}
    )
    snapshot = AnalysisInput.model_validate_json(canonical_json(proposal.snapshot))
    body = AssemblyOutput.model_validate(proposal.body)
    offer = room_offer(session, proposal, body, snapshot)
    conditions = [key for key in ROOM_CONDITIONS if offer and key in offer.sources]
    consent_valid = (
        offer is not None
        and offer.decline_source_id is None
        and offer.unavailable is None
        and all(key in conditions for key in offer.requirements)
        and active
        and status in {"needs_operator_review", "approved"}
        and body.follow_up.action == "none"
        and (decision is None or decision_current)
    )
    current = current_input(session, case) if active and stale else None
    decision_kind = decision.kind if decision else None
    hotel_sources: list[str] = []
    guest_sources: list[str] = []
    return_sources: list[str] = []
    if current:
        hotel_sources = reply_sources(snapshot, current, body, offer=offer, decision=decision_kind)
    if current and offer:
        guest_sources = reply_sources(
            snapshot,
            current,
            body,
            offer=offer,
            decision=decision_kind,
            reply="stay_original" if offer.decline_source_id else "street_if_quiet",
        )
        if decision_kind == "approve":
            handoff = session.scalar(
                select(RelocationHandoff).where(
                    RelocationHandoff.proposal_revision_id == proposal.id,
                    RelocationHandoff.return_revision_id.is_(None),
                )
            )
            if handoff and all(step.action == "claim" for step in handoff.history):
                return_sources = reply_sources(
                    snapshot, current, body, offer=offer, decision=decision_kind, reply="return"
                )
    proof = WithdrawalProof.model_validate(proposal.withdrawal_proof or {})
    withdrawal_ids = (
        withdrawal_sources(snapshot, current or snapshot, body, proof)
        if active
        and (current or proof.pending_ids)
        and not (decision and decision.kind == "reject")
        and latest
        and can_continue_withdrawal(latest.issues)
        else []
    )
    submission = None
    if (
        active
        and status == "blocked_for_approval"
        and not decision
        and latest
        and [issue["code"] for issue in latest.issues] == ["support_form_send_missing"]
        and (form := form_submission(snapshot.to_validation_context()))
    ):
        submission = {
            "event": form.event(body),
            "index": form.position(body),
            "received_at": form.received_at,
        }
    order = None
    if (
        latest
        and validation_current
        and not stale
        and all(
            i["code"] in ("withdrawal_order_mismatch", "withdrawal_order_equal")
            for i in latest.issues
        )
        and any(f.key == "withdrawal_timing" for f in body.facts)
    ):
        order = compare_order(body)
    review_context = (
        snapshot.to_validation_context() if active and validation_current and not stale else None
    )
    return ProposalView.model_validate(
        {
            "id": proposal.id,
            "case_id": proposal.case_id,
            "analysis_run_id": proposal.analysis_run_id,
            "parent_revision_id": proposal.parent_revision_id,
            "origin": proposal.origin,
            "content_revision": proposal.content_revision,
            "input_digest": proposal.input_digest,
            "snapshot": snapshot,
            "source_bindings": proposal.source_bindings,
            "body": body,
            "body_sha256": proposal.body_sha256,
            "reason": proposal.reason,
            "created_at": proposal.created_at,
            "active": active,
            "stale": stale,
            "validation_current": validation_current,
            "status": status,
            "latest_validation": ValidationView.model_validate(latest) if latest else None,
            "validations": [ValidationView.model_validate(check) for check in checks],
            "blocking_issues": latest.issues if latest else [],
            "form_submission": submission,
            "withdrawal_order": order,
            "cancellation_review": cancellation_review(body, review_context)
            if review_context
            and latest
            and all(
                issue["code"] == "notification_time_used_as_cancellation" for issue in latest.issues
            )
            else None,
            "release_review": release_review(review_context) if review_context else None,
            "hotel_review": hotel_review(review_context) if review_context and not offer else None,
            "decision": DecisionView.model_validate(decision) if decision else None,
            "decision_current": decision_current,
            "case_version": case.version,
            "confirmed_room_conditions": conditions,
            "room_number": offer.number if offer else None,
            "room_decline_source_id": offer.decline_source_id if offer else None,
            "stay_source_id": offer.stay_source_id if offer else None,
            "return_source_ids": return_sources,
            "street_consent_source_id": offer.street_consent_source_id if offer else None,
            "hotel_refusal": offer.unavailable if offer else None,
            "room_consent_valid": consent_valid,
            "guest_reply_source_ids": guest_sources,
            "withdrawal_source_ids": withdrawal_ids,
            "departure_reply_source_ids": reply_candidates(snapshot, current, body)
            if current
            and latest
            and not latest.issues
            and not (decision and decision.kind == "reject")
            else [],
            "withdrawal_original_id": proof.original_id,
            "withdrawal_receipt_id": proof.receipt_id,
            "hotel_reply_source_ids": hotel_sources,
        }
    )
