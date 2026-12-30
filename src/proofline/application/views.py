"""Public read models; internal request hashes and idempotency keys stay private."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from proofline.domain.assembly import (
    AssemblyOutput,
    EventType,
    FactKey,
    RequirementKey,
    TimelineEvent,
)
from proofline.domain.hotel_reply import HotelNextStep, HotelRefusal, RoomCondition
from proofline.domain.inputs import AnalysisInput, Money
from proofline.domain.sources import SourceKind
from proofline.validation.authorization import ReleaseReview
from proofline.validation.cancellation import CancellationReview
from proofline.validation.hotel import HotelReview
from proofline.validation.withdrawal_order import WithdrawalOrder

type CaseStatus = Literal[
    "closed",
    "unanalysed",
    "stale",
    "needs_revalidation",
    "approved",
    "rejected",
    "blocked_for_approval",
    "needs_operator_review",
]


class _View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Capabilities(_View):
    replay_available: bool
    live_available: bool
    live_reason: str | None
    live_provider: Literal["openai", "groq", "deepseek", "anthropic"]
    live_model: str | None
    live_access_verified: Literal[False] = False
    live_profile: dict[str, JsonValue]
    default_mode: Literal["replay"] = "replay"
    validation_profile: str
    fact_keys: list[FactKey]
    event_types: list[EventType]
    requirement_keys: list[RequirementKey]
    limits: dict[str, int]


class SourceVersionSummary(_View):
    id: str
    sequence: int
    text_sha256: str
    created_at: datetime


class SourceView(_View):
    case_id: str
    source_id: str
    kind: SourceKind
    locator: str
    title: str
    trust: str
    position: int
    included: bool
    current_version_id: str | None
    versions: list[SourceVersionSummary]


class SourceVersionView(SourceVersionSummary):
    case_id: str
    source_id: str
    text: str


class RelocationView(_View):
    id: str
    case_id: str
    proposal_revision_id: str
    return_revision_id: str | None = None
    actor: str
    result_case_version: int
    created_at: datetime


class RelocationStepView(_View):
    id: str
    handoff_id: str
    action: Literal["claim", "arrange", "record", "close", "return", "close_without_relocation"]
    actor: str
    created_at: datetime
    result_case_version: int
    destination: str | None
    reference: str | None
    outcome: Literal["completed", "needs_attention"] | None
    note: str | None


class CaseSummary(_View):
    id: str
    title: str
    version: int
    content_revision: int
    current_proposal_revision_id: str | None
    status: CaseStatus
    analysis_running: bool
    latest_run_status: Literal["running", "succeeded", "failed"] | None = None
    review_hint: str | None = None
    blocking_issue_count: int = 0
    hotel_next_step: (
        HotelNextStep
        | Literal["request_quiet_room", "clarify_after_decline", "close_without_relocation"]
        | None
    ) = None
    relocation: RelocationView | None = None
    relocation_history: list[RelocationStepView] = Field(default_factory=list)
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CaseDetail(CaseSummary):
    user_text: str
    requested_fact_keys: list[FactKey]
    money: Money | None
    context: dict[str, JsonValue]
    sources: list[SourceView]


class CasePage(_View):
    items: list[CaseSummary]
    total: int
    limit: int
    offset: int


class RunView(_View):
    id: str
    case_id: str
    mode: Literal["replay", "live"]
    status: Literal["running", "succeeded", "failed"]
    content_revision: int
    base_case_version: int
    input_digest: str
    snapshot: AnalysisInput
    started_at: datetime
    finished_at: datetime | None
    generation_profile: dict[str, JsonValue]
    raw_output: str | None
    usage: dict[str, JsonValue] | None
    error: dict[str, JsonValue] | None
    proposal_revision_id: str | None


class IssueView(_View):
    code: str
    path: list[str | int]
    message: str


class SpanView(_View):
    source_id: str
    source_version_id: str
    source_sha256: str
    start_cp: int
    end_cp: int
    fragment: str
    path: list[str | int]


class ValidationView(_View):
    id: str
    proposal_revision_id: str
    profile_version: str
    result: Literal["blocked_for_approval", "needs_operator_review"]
    issues: list[IssueView]
    resolved_spans: list[SpanView]
    created_at: datetime


class DecisionView(_View):
    id: str
    case_id: str
    proposal_revision_id: str
    validation_check_id: str
    kind: Literal["approve", "reject"]
    actor: str
    reason: str
    body_sha256: str
    source_bindings_digest: str
    result_case_version: int
    created_at: datetime


class FormSubmissionView(_View):
    event: TimelineEvent
    index: int
    received_at: str


class ProposalView(_View):
    id: str
    case_id: str
    analysis_run_id: str | None
    parent_revision_id: str | None
    origin: Literal["model", "operator"]
    content_revision: int
    input_digest: str
    snapshot: AnalysisInput
    source_bindings: dict[str, JsonValue]
    body: AssemblyOutput
    body_sha256: str
    reason: str | None
    created_at: datetime
    active: bool
    stale: bool
    validation_current: bool
    status: CaseStatus
    latest_validation: ValidationView | None
    validations: list[ValidationView]
    blocking_issues: list[IssueView]
    decision: DecisionView | None
    decision_current: bool
    case_version: int
    form_submission: FormSubmissionView | None = None
    withdrawal_order: WithdrawalOrder | None = None
    hotel_review: HotelReview | None = None
    release_review: ReleaseReview | None = None
    cancellation_review: CancellationReview | None = None
    hotel_reply_source_ids: list[str] = Field(default_factory=list)
    departure_reply_source_ids: list[str] = Field(default_factory=list)
    withdrawal_source_ids: list[str] = Field(default_factory=list)
    withdrawal_original_id: str | None = None
    withdrawal_receipt_id: str | None = None
    guest_reply_source_ids: list[str] = Field(default_factory=list)
    return_source_ids: list[str] = Field(default_factory=list)
    room_decline_source_id: str | None = None
    stay_source_id: str | None = None
    street_consent_source_id: str | None = None
    hotel_refusal: HotelRefusal | None = None
    room_number: str | None = None
    confirmed_room_conditions: list[RoomCondition] = Field(default_factory=list)
    room_consent_valid: bool = False
