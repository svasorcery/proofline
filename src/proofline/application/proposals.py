"""Operator edits and decisions bind to immutable bodies, inputs and checks."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from proofline.application.commands import (
    ActivateProposal,
    DecisionCreate,
    DepartureReplyCreate,
    GuestReplyCreate,
    HotelReplyCreate,
    RevisionCreate,
    VersionCommand,
    WithdrawalEvidenceCreate,
)
from proofline.application.departure import apply_departure_reply
from proofline.application.errors import ApplicationError
from proofline.application.read_models import proposal_view, room_offer
from proofline.application.state import (
    case_or_404,
    check_limits,
    current_input,
    latest_check,
    proposal_or_404,
    read_session,
    record_validation,
    require_current,
    require_key,
    require_version,
    touch,
)
from proofline.application.views import DecisionView, ProposalView, RelocationView
from proofline.application.withdrawal import (
    WithdrawalProof,
    apply_withdrawal,
    can_continue_withdrawal,
    require_preserved_proof,
    withdrawal_sources,
)
from proofline.config import Settings
from proofline.domain.assembly import AssemblyOutput, Evidence
from proofline.domain.hotel_reply import (
    InvalidRoomReply,
    RoomOffer,
    apply_guest_consent,
    apply_offer,
    apply_unavailability,
    reply_sources,
    stay_original,
)
from proofline.domain.inputs import (
    AnalysisInput,
    canonical_json,
    compatibility_digest,
    json_digest,
    source_bindings,
)
from proofline.persistence.database import Database
from proofline.persistence.models import Case, ProposalRevision, RelocationHandoff, ReviewDecision
from proofline.validation.assembly import validate_assembly
from proofline.validation.evidence import resolve_evidence


class ProposalService:
    def __init__(self, database: Database, settings: Settings) -> None:
        self.database = database
        self.settings = settings

    def get(self, revision_id: str, *, guest_id: str | None = None) -> ProposalView:
        with read_session(self.database) as session:
            proposal = proposal_or_404(session, revision_id, guest_id=guest_id)
            return proposal_view(
                session,
                proposal,
                case_or_404(session, proposal.case_id, guest_id=guest_id),
                self.settings.effective_validation_profile,
            )

    def list(self, case_id: str, *, guest_id: str | None = None) -> list[ProposalView]:
        with read_session(self.database) as session:
            case = case_or_404(session, case_id, guest_id=guest_id)
            proposals = session.scalars(
                select(ProposalRevision)
                .where(ProposalRevision.case_id == case_id)
                .order_by(ProposalRevision.created_at, ProposalRevision.id)
            ).all()
            return [
                proposal_view(session, proposal, case, self.settings.effective_validation_profile)
                for proposal in proposals
            ]

    def revise(
        self, revision_id: str, command: RevisionCreate, *, guest_id: str | None = None
    ) -> ProposalView:
        with self.database.sessions.begin() as session:
            parent = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, parent.case_id, lock=True, guest_id=guest_id)
            require_version(case, command.expected_case_version)
            require_current(session, case, parent)
            if command.body.case_id != case.id:
                raise ApplicationError(
                    "INVALID_REQUEST",
                    "An operator revision cannot change the case ID.",
                    status_code=422,
                )
            snapshot = AnalysisInput.model_validate_json(canonical_json(parent.snapshot))
            before = AssemblyOutput.model_validate(parent.body)
            if parent.withdrawal_proof:
                require_preserved_proof(before, command.body)
            prior = (
                room_offer(session, parent, before, snapshot)
                if before.facts == command.body.facts
                else None
            )
            return self.save_child(
                session, case, parent, command.body, command.reason, snapshot, prior
            )

    def record_departure_reply(
        self, revision_id: str, command: DepartureReplyCreate, *, guest_id: str | None = None
    ) -> ProposalView:
        with self.database.sessions.begin() as session:
            parent = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, parent.case_id, lock=True, guest_id=guest_id)
            require_version(case, command.expected_case_version)
            if case.current_proposal_revision_id != parent.id:
                raise ApplicationError("PROPOSAL_NOT_ACTIVE", "Select the active proposal.")
            view = proposal_view(session, parent, case, self.settings.effective_validation_profile)
            if command.source_id not in view.departure_reply_source_ids:
                raise ApplicationError(
                    "REPLY_NOT_APPLICABLE", "Check the current review and sources."
                )
            snapshot = current_input(session, case)
            check_limits(snapshot, self.settings)
            changed = apply_departure_reply(view.body, snapshot, command)
            return self.save_child(session, case, parent, changed, command.reason, snapshot)

    def record_withdrawal_evidence(
        self, revision_id: str, command: WithdrawalEvidenceCreate, *, guest_id: str | None = None
    ) -> ProposalView:
        with self.database.sessions.begin() as session:
            parent = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, parent.case_id, lock=True, guest_id=guest_id)
            require_version(case, command.expected_case_version)
            if case.current_proposal_revision_id != parent.id:
                raise ApplicationError("PROPOSAL_NOT_ACTIVE", "Select the active proposal.")
            snapshot = current_input(session, case)
            check_limits(snapshot, self.settings)
            previous = AnalysisInput.model_validate_json(canonical_json(parent.snapshot))
            body = AssemblyOutput.model_validate(parent.body)
            proof = WithdrawalProof.model_validate(parent.withdrawal_proof or {})
            candidates = withdrawal_sources(previous, snapshot, body, proof)
            rejected = session.scalar(
                select(ReviewDecision).where(
                    ReviewDecision.proposal_revision_id == parent.id,
                    ReviewDecision.kind == "reject",
                )
            )
            check = latest_check(session, parent.id)
            if (
                not candidates
                or rejected
                or not check
                or not can_continue_withdrawal(check.issues)
                or any(
                    issue.code != "support_form_send_missing"
                    for issue in validate_assembly(body, previous.to_validation_context()).issues
                )
            ):
                raise ApplicationError(
                    "REPLY_NOT_APPLICABLE", "Check the current review and sources."
                )
            changed, reviewed = apply_withdrawal(body, snapshot, proof, candidates, command)
            return self.save_child(
                session, case, parent, changed, command.reason, snapshot, withdrawal_proof=reviewed
            )

    def record_room_reply(
        self,
        revision_id: str,
        command: HotelReplyCreate | GuestReplyCreate,
        *,
        guest_id: str | None = None,
    ) -> ProposalView:
        with self.database.sessions.begin() as session:
            parent = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, parent.case_id, lock=True, guest_id=guest_id)
            require_version(case, command.expected_case_version)
            if case.current_proposal_revision_id != parent.id:
                raise ApplicationError("PROPOSAL_NOT_ACTIVE", "Select the active proposal.")
            snapshot = current_input(session, case)
            check_limits(snapshot, self.settings)
            previous = AnalysisInput.model_validate_json(canonical_json(parent.snapshot))
            body = AssemblyOutput.model_validate(parent.body)
            offer = room_offer(session, parent, body, previous)
            decision = session.scalar(
                select(ReviewDecision.kind).where(ReviewDecision.proposal_revision_id == parent.id)
            )
            candidates = reply_sources(
                previous,
                snapshot,
                body,
                offer=offer,
                decision=decision,
                reply=command.consent if isinstance(command, GuestReplyCreate) else "hotel",
            )
            if parent.content_revision == case.content_revision or not candidates:
                raise ApplicationError(
                    "REPLY_NOT_APPLICABLE", "Check the current case and sources."
                )
            reply = next((s for s in snapshot.catalog if s.source_id == command.source_id), None)
            if (
                reply is None
                or reply.source_id not in candidates
                or reply.version_id != command.source_version_id
            ):
                raise ApplicationError(
                    "INVALID_REPLY_SOURCE", "Select the current reply version.", status_code=422
                )
            evidence = Evidence(source_id=reply.source_id, fragments=[command.fragment])
            proof = resolve_evidence([evidence], {reply.source_id: reply.version()}, ())
            if proof.issues:
                raise ApplicationError(
                    "INVALID_REPLY_QUOTE", proof.issues[0].message, status_code=422
                )
            if isinstance(command, GuestReplyCreate):
                assert offer is not None  # Required for either guest reply by reply_sources.
                apply = stay_original if command.consent == "stay_original" else apply_guest_consent
                updated, terms = apply(body, offer, evidence)
            elif command.outcome == "unavailable":
                assert command.next_step is not None  # Enforced by HotelReplyCreate.
                updated, terms = apply_unavailability(body, offer, evidence, command.next_step)
            else:
                try:
                    updated, terms = apply_offer(
                        body,
                        offer,
                        evidence,
                        reply.version().text,
                        command.room_number,
                        command.same_offer,
                        command.confirmed,
                    )
                except InvalidRoomReply as exc:
                    raise ApplicationError(
                        str(exc), "Check the room and its confirmations.", status_code=422
                    ) from exc
            return self.save_child(session, case, parent, updated, command.reason, snapshot, terms)

    def save_child(
        self,
        session: Session,
        case: Case,
        parent: ProposalRevision,
        output: AssemblyOutput,
        reason: str,
        snapshot: AnalysisInput,
        offer: RoomOffer | None = None,
        withdrawal_proof: WithdrawalProof | None = None,
    ) -> ProposalView:
        body = output.model_dump(mode="json")
        child = ProposalRevision(
            case_id=case.id,
            parent_revision_id=parent.id,
            origin="operator",
            content_revision=case.content_revision,
            input_digest=compatibility_digest(snapshot),
            snapshot=snapshot.model_dump(mode="json"),
            source_bindings=source_bindings(snapshot),
            body=body,
            body_sha256=json_digest(body),
            room_offer=offer.model_dump(mode="json") if offer else None,
            withdrawal_proof=withdrawal_proof.model_dump(mode="json")
            if withdrawal_proof
            else parent.withdrawal_proof,
            reason=reason,
        )
        session.add(child)
        session.flush()
        record_validation(session, child, self.settings)
        case.current_proposal_revision_id = child.id
        touch(case)
        session.flush()
        return proposal_view(session, child, case, self.settings.effective_validation_profile)

    def transfer_for_relocation(
        self,
        revision_id: str,
        command: VersionCommand,
        idempotency_key: str,
        *,
        guest_id: str | None = None,
    ) -> tuple[RelocationView, int]:
        require_key(idempotency_key)
        request_hash = json_digest({"revision_id": revision_id, **command.model_dump(mode="json")})
        with self.database.sessions.begin() as session:
            proposal = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, proposal.case_id, lock=True, guest_id=guest_id)
            transfers = select(RelocationHandoff).where(RelocationHandoff.case_id == case.id)
            previous = session.scalar(
                transfers.where(RelocationHandoff.idempotency_key == idempotency_key)
            )
            if previous is not None:
                if previous.request_hash != request_hash:
                    raise ApplicationError("IDEMPOTENCY_CONFLICT", "The command has changed.")
                return RelocationView.model_validate(previous), 200
            if session.scalar(transfers.where(RelocationHandoff.return_revision_id.is_(None))):
                raise ApplicationError("ALREADY_TRANSFERRED", "The case was already handed off.")
            require_version(case, command.expected_case_version)
            require_current(session, case, proposal)
            view = proposal_view(
                session, proposal, case, self.settings.effective_validation_profile
            )
            if not (
                view.room_consent_valid
                and view.decision_current
                and view.status == "approved"
                and view.body_sha256 == json_digest(proposal.body)
            ):
                raise ApplicationError(
                    "RELOCATION_NOT_READY",
                    "Both room conditions and an approved current review are required.",
                )
            touch(case)
            handoff = RelocationHandoff(
                case_id=case.id,
                proposal_revision_id=proposal.id,
                actor="demo_operator" if guest_id is None else "demo_guest",
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                result_case_version=case.version,
            )
            session.add(handoff)
            session.flush()
            return RelocationView.model_validate(handoff), 201

    def activate(
        self, case_id: str, command: ActivateProposal, *, guest_id: str | None = None
    ) -> ProposalView:
        with self.database.sessions.begin() as session:
            case = case_or_404(session, case_id, lock=True, guest_id=guest_id)
            require_version(case, command.expected_case_version)
            proposal = proposal_or_404(session, command.proposal_revision_id, guest_id=guest_id)
            if proposal.case_id != case_id:
                raise ApplicationError(
                    "PROPOSAL_NOT_FOUND", "Proposal not found in this case.", status_code=404
                )
            require_current(session, case, proposal)
            case.current_proposal_revision_id = proposal.id
            touch(case)
            session.flush()
            return proposal_view(
                session, proposal, case, self.settings.effective_validation_profile
            )

    def validate(
        self, revision_id: str, command: VersionCommand, *, guest_id: str | None = None
    ) -> ProposalView:
        with self.database.sessions.begin() as session:
            proposal = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, proposal.case_id, lock=True, guest_id=guest_id)
            require_version(case, command.expected_case_version)
            require_current(session, case, proposal)
            record_validation(session, proposal, self.settings)
            touch(case)
            session.flush()
            return proposal_view(
                session, proposal, case, self.settings.effective_validation_profile
            )

    def decide(
        self,
        revision_id: str,
        command: DecisionCreate,
        idempotency_key: str,
        *,
        guest_id: str | None = None,
    ) -> tuple[DecisionView, int]:
        require_key(idempotency_key)
        request_hash = json_digest({"revision_id": revision_id, **command.model_dump(mode="json")})
        with self.database.sessions.begin() as session:
            proposal = proposal_or_404(session, revision_id, guest_id=guest_id)
            case = case_or_404(session, proposal.case_id, lock=True, guest_id=guest_id)
            previous = session.scalar(
                select(ReviewDecision).where(
                    ReviewDecision.case_id == case.id,
                    ReviewDecision.idempotency_key == idempotency_key,
                )
            )
            if previous is not None:
                if previous.request_hash != request_hash:
                    raise ApplicationError(
                        "IDEMPOTENCY_CONFLICT", "This key belongs to a different command."
                    )
                return DecisionView.model_validate(previous), 200
            require_version(case, command.expected_case_version)
            require_current(session, case, proposal)
            if session.scalar(
                select(ReviewDecision.id).where(ReviewDecision.proposal_revision_id == revision_id)
            ):
                raise ApplicationError(
                    "ALREADY_REVIEWED",
                    "This revision already has a final decision; create a child revision.",
                )
            if command.kind == "approve" and case.current_proposal_revision_id != revision_id:
                raise ApplicationError(
                    "PROPOSAL_NOT_ACTIVE", "Activate this proposal before approving it."
                )
            previous_check = latest_check(session, revision_id)
            if command.kind == "approve" and (
                previous_check is None
                or previous_check.profile_version != self.settings.effective_validation_profile
            ):
                raise ApplicationError(
                    "VALIDATION_PROFILE_CHANGED",
                    "Revalidate this revision with the current profile.",
                )
            check = record_validation(session, proposal, self.settings)
            if command.kind == "approve" and check.result == "blocked_for_approval":
                raise ApplicationError(
                    "VALIDATION_BLOCKED", "Resolve the blocking issues before approval."
                )
            touch(case)
            decision = ReviewDecision(
                case_id=case.id,
                proposal_revision_id=proposal.id,
                validation_check_id=check.id,
                kind=command.kind,
                actor="demo_operator" if guest_id is None else "demo_guest",
                reason=command.reason,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                body_sha256=proposal.body_sha256,
                source_bindings_digest=json_digest(proposal.source_bindings),
                result_case_version=case.version,
            )
            session.add(decision)
            session.flush()
            return DecisionView.model_validate(decision), 201
