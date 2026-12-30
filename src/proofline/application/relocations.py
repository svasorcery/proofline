"""Local, operator-driven placement and completion of an approved relocation."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from proofline.application.commands import (
    ArrangeRelocation,
    CloseWithoutRelocation,
    RecordRelocation,
    RelocationCommand,
    ReturnRelocation,
)
from proofline.application.errors import ApplicationError
from proofline.application.proposals import ProposalService
from proofline.application.read_models import proposal_view
from proofline.application.state import (
    case_or_404,
    check_limits,
    current_input,
    proposal_or_404,
    require_current,
    require_key,
    require_version,
    touch,
)
from proofline.application.views import ProposalView, RelocationStepView
from proofline.config import Settings
from proofline.domain.assembly import Evidence
from proofline.domain.hotel_reply import decline_room, matches_room
from proofline.domain.inputs import json_digest
from proofline.persistence.database import Database
from proofline.persistence.models import Case, ProposalRevision, RelocationHandoff, RelocationStep
from proofline.validation.evidence import resolve_evidence


def _next_action(history: list[RelocationStep]) -> str:
    if not history:
        return "claim"
    latest = history[-1]
    if latest.action == "claim":
        return "arrange"
    if latest.action == "arrange" or latest.outcome == "needs_attention":
        return "record"
    if latest.outcome == "completed":
        return "close"
    raise ApplicationError("CASE_CLOSED", "The case is closed.")


class RelocationService:
    def __init__(self, database: Database, settings: Settings, proposals: ProposalService) -> None:
        self.database = database
        self.settings = settings
        self.proposals = proposals

    def _return_to_operator(
        self,
        session: Session,
        case: Case,
        handoff: RelocationHandoff,
        proposal: ProposalRevision,
        view: ProposalView,
        command: ReturnRelocation,
    ) -> None:
        if command.handoff_id != handoff.id or not view.active:
            raise ApplicationError("RELOCATION_REVIEW_REQUIRED", "Check the current handoff.")
        if any(s.action != "claim" for s in handoff.history):
            raise ApplicationError(
                "RELOCATION_ALREADY_ARRANGED", "Reconcile the existing placement."
            )
        if not command.guest_declined:
            raise ApplicationError(
                "DECLINE_REQUIRED", "Verify the guest's refusal.", status_code=422
            )
        # A new guest message makes the approved snapshot stale. Only this transition
        # may act on it, and only while every prior source binding is intact.
        snapshot = current_input(session, case)
        check_limits(snapshot, self.settings)
        source = next((s for s in snapshot.catalog if s.source_id == command.source_id), None)
        if (
            source is None
            or source.source_id not in view.return_source_ids
            or source.version_id != command.source_version_id
        ):
            raise ApplicationError(
                "INVALID_REPLY_SOURCE", "Select the new guest reply.", status_code=422
            )
        proof = Evidence(source_id=source.source_id, fragments=[command.fragment])
        version = source.version()
        if resolve_evidence([proof], {source.source_id: version}, ()).issues:
            raise ApplicationError("INVALID_REPLY_QUOTE", "Check the guest quote.", status_code=422)
        if view.room_number and not matches_room(version.text, command.fragment, view.room_number):
            raise ApplicationError(
                "ROOM_NUMBER_MISMATCH", "Check the declined room.", status_code=422
            )
        body, offer = decline_room(view.body, view.room_number, proof)
        child = self.proposals.save_child(
            session, case, proposal, body, command.note.strip(), snapshot, offer
        )
        handoff.return_revision_id = child.id

    def _check_stay(
        self,
        session: Session,
        case: Case,
        handoff: RelocationHandoff,
        command: CloseWithoutRelocation,
    ) -> None:
        if (
            handoff.id != command.handoff_id
            or not handoff.return_revision_id
            or not handoff.history
            or handoff.history[-1].action != "return"
            or any(step.action not in {"claim", "return"} for step in handoff.history)
            or case.current_proposal_revision_id != command.proposal_revision_id
        ):
            raise ApplicationError(
                "STAY_NOT_READY", "Check the returned handoff and active review."
            )
        final = proposal_or_404(session, command.proposal_revision_id, guest_id=case.guest_id)
        require_current(session, case, final)
        view = proposal_view(session, final, case, self.settings.effective_validation_profile)
        returned = proposal_or_404(session, handoff.return_revision_id, guest_id=case.guest_id)
        if (
            not view.stay_source_id
            or not view.room_decline_source_id
            or not returned.room_offer
            or returned.room_offer.get("decline_source_id") != view.room_decline_source_id
            or not view.decision_current
            or view.status != "approved"
            or view.body.follow_up.action != "none"
            or view.body.follow_up.requirements
            or view.room_consent_valid
            or view.body_sha256 != json_digest(view.body.model_dump(mode="json"))
        ):
            raise ApplicationError("STAY_NOT_READY", "Review the guest's final instruction.")
        if not command.original_room_verified:
            raise ApplicationError(
                "STAY_VERIFICATION_REQUIRED", "Verify the guest's choice.", status_code=422
            )

    def advance(
        self,
        case_id: str,
        command: RelocationCommand,
        idempotency_key: str,
        *,
        guest_id: str | None = None,
    ) -> tuple[RelocationStepView, int]:
        require_key(idempotency_key)
        digest = json_digest(command.model_dump(mode="json"))
        with self.database.sessions.begin() as session:
            case = case_or_404(session, case_id, lock=True, guest_id=guest_id)
            previous = session.scalar(
                select(RelocationStep)
                .join(RelocationHandoff)
                .where(
                    RelocationHandoff.case_id == case.id,
                    RelocationStep.idempotency_key == idempotency_key,
                )
            )
            if previous is not None:
                if previous.request_hash != digest:
                    raise ApplicationError("IDEMPOTENCY_CONFLICT", "The command has changed.")
                return RelocationStepView.model_validate(previous), 200
            handoff = session.scalar(
                select(RelocationHandoff)
                .where(RelocationHandoff.case_id == case.id)
                .order_by(RelocationHandoff.result_case_version.desc())
                .limit(1)
            )
            if handoff is None:
                raise ApplicationError("RELOCATION_NOT_READY", "The case has not been handed off.")
            require_version(case, command.expected_case_version)
            if isinstance(command, CloseWithoutRelocation):
                self._check_stay(session, case, handoff, command)
                touch(case)
                case.closed_at = case.updated_at
                closure = RelocationStep(
                    handoff_id=handoff.id,
                    action=command.action,
                    actor="demo_operator" if guest_id is None else "demo_guest",
                    created_at=case.updated_at,
                    idempotency_key=idempotency_key,
                    request_hash=digest,
                    result_case_version=case.version,
                    note=command.note.strip(),
                )
                session.add(closure)
                session.flush()
                return RelocationStepView.model_validate(closure), 201
            if handoff.return_revision_id:
                raise ApplicationError("RELOCATION_RETURNED", "The case is back with the operator.")
            proposal = proposal_or_404(session, handoff.proposal_revision_id, guest_id=guest_id)
            view = proposal_view(
                session, proposal, case, self.settings.effective_validation_profile
            )
            actor = "demo_executor" if guest_id is None else "demo_guest"
            if handoff.history and handoff.history[0].actor != actor:
                raise ApplicationError("NOT_ASSIGNEE", "Another executor owns this case.")
            if isinstance(command, ReturnRelocation):
                self._return_to_operator(session, case, handoff, proposal, view, command)
            else:
                require_current(session, case, proposal)
                if (
                    not view.room_consent_valid
                    or not view.decision_current
                    or view.status != "approved"
                ):
                    raise ApplicationError(
                        "RELOCATION_REVIEW_REQUIRED", "Check the handed-off review."
                    )
                if command.action != _next_action(handoff.history):
                    raise ApplicationError(
                        "INVALID_RELOCATION_STEP", "The action is not available."
                    )
                touch(case)
            step = RelocationStep(
                handoff_id=handoff.id,
                action=command.action,
                actor=actor,
                created_at=case.updated_at,
                idempotency_key=idempotency_key,
                request_hash=digest,
                result_case_version=case.version,
            )
            if isinstance(command, ReturnRelocation):
                step.note = command.note.strip()
            elif isinstance(command, ArrangeRelocation):
                if not command.conditions_verified:
                    raise ApplicationError(
                        "ROOM_CHECK_REQUIRED", "Verify the agreed room conditions.", status_code=422
                    )
                if (
                    view.room_number
                    and command.destination.strip() != f"Номер № {view.room_number}"
                ):
                    raise ApplicationError(
                        "ROOM_NUMBER_MISMATCH", "Use the reviewed room.", status_code=422
                    )
                step.destination = command.destination.strip()
                step.reference = "PL-" + handoff.id.replace("-", "")[:12].upper()
            elif isinstance(command, RecordRelocation):
                step.outcome = command.outcome
                step.note = command.note.strip()
            elif command.action == "close":
                case.closed_at = step.created_at
            session.add(step)
            session.flush()
            return RelocationStepView.model_validate(step), 201
