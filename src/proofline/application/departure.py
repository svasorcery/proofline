"""Continue an unanswered departure offer, retaining the original run and each reply."""

from proofline.application.commands import DepartureReplyCreate
from proofline.application.errors import ApplicationError
from proofline.domain.assembly import AssemblyOutput, EventTime, Evidence, FollowUp, TimelineEvent
from proofline.domain.inputs import AnalysisInput, additional_sources
from proofline.validation.departure import departure_offers, latest_reply
from proofline.validation.timestamps import parse_instant


def reply_candidates(
    previous: AnalysisInput, current: AnalysisInput, body: AssemblyOutput
) -> list[str]:
    if (
        previous.requested_fact_keys != ("alternative_acceptance",)
        or body.follow_up.requirements != ["original_acceptance_reply"]
        or not any(
            f.key == "alternative_acceptance" and f.value in {"conditional", "unconfirmed"}
            for f in body.facts
        )
        or len(departure_offers(previous.to_validation_context())) != 1
        or any(e.event_type == "alternative_accepted" for e in body.timeline)
    ):
        return []
    added = additional_sources(previous, current)
    return [s.source_id for s in added or [] if s.kind in {"document", "guest_message"}]


def apply_departure_reply(
    previous: AssemblyOutput, snapshot: AnalysisInput, command: DepartureReplyCreate
) -> AssemblyOutput:
    context = snapshot.to_validation_context()
    source = next((s for s in context.sources if s.source_id == command.source_id), None)
    if not source or source.version_id != command.source_version_id:
        raise ApplicationError(
            "INVALID_REPLY_SOURCE", "Select the current reply version.", status_code=422
        )
    offers = departure_offers(context)
    reply = latest_reply(context, offers[0]) if len(offers) == 1 else None
    if not reply or reply.source_id != source.source_id:
        raise ApplicationError(
            "INVALID_DEPARTURE_REPLY", "Check reply headers, thread and dates.", status_code=422
        )
    sent = parse_instant(reply.sent)
    received = parse_instant(reply.received)
    for event in previous.timeline:
        if event.event_type == "alternative_offered" and parse_instant(event.time.value) > sent:
            raise ApplicationError(
                "INVALID_DEPARTURE_REPLY", "Reply predates the offer.", status_code=422
            )
        if (
            event.event_type == "customer_message_received"
            and parse_instant(event.time.value) > received
        ):
            raise ApplicationError(
                "INVALID_DEPARTURE_REPLY", "A newer receipt exists.", status_code=422
            )

    body = previous.model_copy(deep=True)
    fact = next(f for f in body.facts if f.key == "alternative_acceptance")
    fact.value = command.assessment
    fact.evidence = [Evidence(source_id=source.source_id, fragments=[reply.thread, reply.body])]
    sent_proof = Evidence(source_id=source.source_id, fragments=[reply.sent_header, reply.body])
    delivered_proof = Evidence(
        source_id=source.source_id,
        fragments=[reply.receipt_header, reply.body],
    )
    for event in (
        TimelineEvent(
            event_type="customer_replied",
            time=EventTime(value=reply.sent, role="sent"),
            evidence=[sent_proof],
        ),
        TimelineEvent(
            event_type="customer_message_received",
            time=EventTime(value=reply.received, role="received"),
            evidence=[delivered_proof],
        ),
    ):
        # The gateway may already have recorded this receipt without the message body.
        existing = next(
            (
                e
                for e in body.timeline
                if e.event_type == event.event_type
                and parse_instant(e.time.value) == parse_instant(event.time.value)
            ),
            None,
        )
        if existing:
            existing.evidence.extend(event.evidence)
        else:
            body.timeline.append(event)
    if command.assessment == "confirmed":
        body.timeline.append(
            TimelineEvent(
                event_type="alternative_accepted",
                time=EventTime(value=reply.received, role="received"),
                evidence=[delivered_proof],
            )
        )
    unresolved = command.assessment in {"unconfirmed", "conditional"}
    body.readiness = "request_evidence" if unresolved else "human_review"
    body.follow_up = FollowUp(
        action="ask_user" if unresolved else "none",
        locator=None,
        requirements=["original_acceptance_reply"] if unresolved else [],
    )
    body.timeline.sort(key=lambda event: parse_instant(event.time.value))
    return body
