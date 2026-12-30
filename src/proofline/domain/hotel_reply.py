"""Operator-confirmed evidence for conditions attached to a room offer."""

import re
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

from proofline.domain.assembly import AssemblyOutput, Evidence, FollowUp
from proofline.domain.inputs import AnalysisInput, additional_sources

type RoomCondition = Literal["quiet_room", "courtyard_windows"]
type HotelNextStep = Literal["find_alternative", "consult_guest"]
ROOM_CONDITIONS: tuple[RoomCondition, ...] = get_args(RoomCondition.__value__)

_ROOM_REFERENCE = re.compile(
    r"(?:№|\bномер(?:а|е|у|ом)?|\bкомнат[аыуе])\s*([0-9]+)\b", re.IGNORECASE
)


class HotelRefusal(BaseModel):
    """The hotel cannot meet both requirements. The guest has not withdrawn consent."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: str
    next_step: HotelNextStep


class RoomOffer(BaseModel):
    """Server-owned links from the active offer to its supporting hotel documents."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    number: str | None
    sources: dict[RoomCondition, str]
    unavailable: HotelRefusal | None = None
    street_consent_source_id: str | None = None
    decline_source_id: str | None = None
    stay_source_id: str | None = None

    @property
    def requirements(self) -> tuple[RoomCondition, ...]:
        return ("quiet_room",) if self.street_consent_source_id else ROOM_CONDITIONS

    def evidence_ids(self) -> set[str]:
        """Only hotel proof is retired when replacing a room, never the guest's terms."""
        if self.unavailable:
            return {self.unavailable.source_id}
        return set(self.sources.values())


class InvalidRoomReply(ValueError):
    """The selected room or confirmations cannot be applied to this offer."""


def matches_room(text: str, fragment: str, number: str | None) -> bool:
    """Match complete references in the original document, never a clipped prefix."""
    start = text.index(fragment)
    end = start + len(fragment)
    references = list(_ROOM_REFERENCE.finditer(text))
    if not references:
        return number is None
    in_quote = {m[1] for m in references if start <= m.start() and m.end() <= end}
    return (
        number is not None
        and in_quote == {number}
        and set(_ROOM_REFERENCE.findall(fragment)) == in_quote
    )


def apply_offer(
    previous: AssemblyOutput,
    previous_offer: RoomOffer | None,
    evidence: Evidence,
    text: str,
    number: str | None,
    same_offer: bool,
    confirmed: list[RoomCondition],
) -> tuple[AssemblyOutput, RoomOffer]:
    """Only explicit continuity for the same identified room carries earlier proof."""
    if not confirmed or not matches_room(text, evidence.fragments[0], number):
        raise InvalidRoomReply("ROOM_NUMBER_MISMATCH")
    if previous_offer and not set(confirmed).issubset(previous_offer.requirements):
        raise InvalidRoomReply("CONDITION_NOT_REQUESTED")
    sources: dict[RoomCondition, str] = {}
    if same_offer:
        if not number or not previous_offer or previous_offer.number != number:
            raise InvalidRoomReply("ROOM_NUMBER_MISMATCH")
        sources.update(previous_offer.sources)
        if any(key in sources for key in confirmed):
            raise InvalidRoomReply("CONDITION_NOT_REQUESTED")
    sources.update({key: evidence.source_id for key in confirmed})
    offer = RoomOffer(
        number=number,
        sources=sources,
        street_consent_source_id=previous_offer.street_consent_source_id
        if previous_offer
        else None,
    )
    return _with_reply(previous, None if same_offer else previous_offer, evidence, offer), offer


def apply_unavailability(
    previous: AssemblyOutput,
    previous_offer: RoomOffer | None,
    evidence: Evidence,
    step: HotelNextStep,
) -> tuple[AssemblyOutput, RoomOffer]:
    """Retire the offer without interpreting the hotel's response as the guest's choice."""
    refusal = HotelRefusal(source_id=evidence.source_id, next_step=step)
    offer = RoomOffer(
        number=None,
        sources={},
        unavailable=refusal,
        street_consent_source_id=previous_offer.street_consent_source_id
        if previous_offer
        else None,
    )
    return _with_reply(previous, previous_offer, evidence, offer), offer


def apply_guest_consent(
    previous: AssemblyOutput, previous_offer: RoomOffer, evidence: Evidence
) -> tuple[AssemblyOutput, RoomOffer]:
    """Street-facing windows are acceptable. A new room still needs hotel proof."""
    offer = RoomOffer(number=None, sources={}, street_consent_source_id=evidence.source_id)
    return _with_reply(previous, previous_offer, evidence, offer), offer


def decline_room(
    previous: AssemblyOutput, number: str | None, evidence: Evidence
) -> tuple[AssemblyOutput, RoomOffer]:
    """The guest declines this placement only. Preserve the earlier agreement in its revision."""
    body = previous.model_copy(deep=True)
    acceptance = next(f for f in body.facts if f.key == "alternative_acceptance")
    acceptance.value = "not_accepted"
    acceptance.evidence = [evidence]
    body.timeline = [e for e in body.timeline if e.event_type != "alternative_accepted"]
    body.readiness = "human_review"
    body.follow_up = FollowUp(action="none", locator=None, requirements=[])
    return body, RoomOffer(number=number, sources={}, decline_source_id=evidence.source_id)


def stay_original(
    previous: AssemblyOutput, declined: RoomOffer, evidence: Evidence
) -> tuple[AssemblyOutput, RoomOffer]:
    """Keep the original decline and link the guest's separate final instruction."""
    body = previous.model_copy(deep=True)
    acceptance = next(f for f in body.facts if f.key == "alternative_acceptance")
    acceptance.evidence.append(evidence)
    return body, declined.model_copy(update={"stay_source_id": evidence.source_id})


def _with_reply(
    previous: AssemblyOutput, retired: RoomOffer | None, evidence: Evidence, offer: RoomOffer
) -> AssemblyOutput:
    body = previous.model_copy(deep=True)
    acceptance = next(f for f in body.facts if f.key == "alternative_acceptance")
    if retired:
        old_ids = retired.evidence_ids()
        acceptance.evidence = [e for e in acceptance.evidence if e.source_id not in old_ids]
    acceptance.evidence.append(evidence)
    remaining = [key for key in body.follow_up.requirements if key not in ROOM_CONDITIONS]
    if not offer.unavailable:
        remaining.extend(key for key in offer.requirements if key not in offer.sources)
    body.readiness = "request_evidence" if remaining else "human_review"
    body.follow_up = FollowUp(
        action="ask_user" if remaining else "none", locator=None, requirements=remaining
    )
    return body


def reply_sources(
    previous: AnalysisInput,
    current: AnalysisInput,
    body: AssemblyOutput,
    *,
    offer: RoomOffer | None = None,
    decision: str | None = None,
    reply: Literal["hotel", "street_if_quiet", "stay_original", "return"] = "hotel",
) -> list[str]:
    """The card and its save command must agree on which new replies apply."""
    if offer and offer.street_consent_source_id and decision == "reject":
        return []
    if reply == "hotel":
        if not offer and not set(ROOM_CONDITIONS).intersection(body.follow_up.requirements):
            return []
    elif not offer:
        return []
    elif reply == "stay_original":
        if (
            not offer.decline_source_id
            or offer.stay_source_id
            or decision == "reject"
            or body.follow_up.action != "none"
            or body.follow_up.requirements
        ):
            return []
    elif decision != "approve" or (reply == "street_if_quiet" and not offer.unavailable):
        return []

    expected = "not_accepted" if reply == "stay_original" else "conditional"
    if not any(f.key == "alternative_acceptance" and f.value == expected for f in body.facts):
        return []
    kinds = {"document", "provider_log"} if reply == "hotel" else {"guest_message"}
    # A previous message, even if reselected, cannot be the final instruction.
    old = {s.source_id for s in previous.catalog} if reply == "stay_original" else set()
    return [
        s.source_id
        for s in additional_sources(previous, current) or ()
        if s.kind in kinds and s.source_id not in old
    ]


def _legacy_reply(
    previous: AssemblyOutput, evidence: Evidence, confirmed: list[RoomCondition]
) -> AssemblyOutput:
    body = previous.model_copy(deep=True)
    acceptance = next(f for f in body.facts if f.key == "alternative_acceptance")
    acceptance.evidence.append(evidence)
    remaining = [key for key in body.follow_up.requirements if key not in confirmed]
    # The hotel can attest to the room, but only the guest can accept the offer.
    body.readiness = "request_evidence" if remaining else "human_review"
    body.follow_up = FollowUp(
        action="ask_user" if remaining else "none", locator=None, requirements=remaining
    )
    return body


def confirmed_by_reply(
    before: AssemblyOutput, after: AssemblyOutput, new_source_ids: list[str]
) -> list[RoomCondition]:
    """Recover operator choices from a recorded hotel reply, including older revisions."""
    confirmed = [
        key
        for key in ROOM_CONDITIONS
        if key in before.follow_up.requirements and key not in after.follow_up.requirements
    ]
    acceptance = next((f for f in after.facts if f.key == "alternative_acceptance"), None)
    # At least one earlier citation must support the guest's own conditional statement.
    if not confirmed or not acceptance or len(acceptance.evidence) < 2:
        return []
    proof = acceptance.evidence[-1]
    if proof.source_id not in new_source_ids or not proof.fragments:
        return []
    return confirmed if _legacy_reply(before, proof, confirmed) == after else []
