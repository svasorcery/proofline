"""A delivery log, excerpt or conditional reply is not consent to change departure."""

import pytest

from proofline.domain.assembly import (
    AssemblyOutput,
    EventTime,
    Evidence,
    Fact,
    FollowUp,
    TimelineEvent,
)
from proofline.domain.sources import SourceReference, SourceSnapshot, ValidationContext
from proofline.validation import validate_assembly

OFFER = "Можем предложить выезд в 19:45 вместо 17:00, с тем же местом посадки."
RECEIVED = "2026-08-14T09:36:00+03:00"
SUBJECT = "In-Reply-To: предложение выезда в 19:45 вместо 17:00"
YES = "Подтверждаю перенос на выезд в 19:45."


def letter(reply: str, subject: str = SUBJECT) -> str:
    return f"Date: 2026-08-14T09:34:00+03:00\nReceived by supplier: {RECEIVED}\n{subject}\n{reply}"


def context(*texts: str) -> ValidationContext:
    sources = []
    references = []
    for i, text in enumerate((OFFER, *texts)):
        ref = SourceReference(case_id="other", source_id=str(i), kind="document", locator=str(i))
        references.append(ref)
        sources.append(SourceSnapshot.from_text(ref, version_id="v", text=text))
    return ValidationContext(
        case_id="other",
        requested_fact_keys=("alternative_acceptance",),
        sources=tuple(sources),
        catalog=tuple(references),
    )


def approval(quote: str, source: str = "1") -> AssemblyOutput:
    return AssemblyOutput(
        case_id="other",
        facts=[
            Fact(
                key="alternative_acceptance",
                value="confirmed",
                evidence=[Evidence(source_id=source, fragments=[quote])],
            )
        ],
        timeline=[
            TimelineEvent(
                event_type="alternative_accepted",
                time=EventTime(value=RECEIVED, role="received"),
                evidence=[Evidence(source_id=source, fragments=[RECEIVED, quote])],
            )
        ],
        readiness="human_review",
        follow_up=FollowUp(action="none", locator=None, requirements=[]),
    )


@pytest.mark.parametrize(
    "reply",
    [
        "Ок",
        "Спасибо, письмо получил.",
        "Вроде подходит, вечером уточню.",
        "Нужно подумать.",
        "Да?",
        "Подтверждаю получение предложения.",
        "Если место посадки то же, согласен на выезд в 19:45.",
        "Подтверждаю перенос на выезд в 19:45?",
        "Не подтверждаю перенос на выезд в 19:45.",
        "Подтверждаю перенос на выезд в 17:00.",
        "Согласен на выезд в 18:20.",
        YES + " Но пока не оформляйте.",
        YES + "\nТолько если без доплаты.",
        "> " + YES,
        "Передумал, оставьте прежнюю бронь.",
    ],
)
def test_ambiguous_or_different_change_never_supports_confirmation(reply: str) -> None:
    result = validate_assembly(approval(reply), context(letter(reply)))
    assert "departure_consent_missing" in {i.code for i in result.issues}


@pytest.mark.parametrize(
    "reply",
    [
        YES,
        "Да, согласна на перенос выезда на 19:45!",
        "Согласен на выезд в 19:45. Оформляйте.",
        "Переоформите билет на 19:45!",
        "Переоформляйте на 19:45. Это мой окончательный выбор, билет на 17:00 меняйте.",
    ],
)
def test_clear_reply_is_reviewable_but_not_approved(reply: str) -> None:
    assert (
        validate_assembly(approval(reply), context(letter(reply))).state == "needs_operator_review"
    )


def test_check_complete_message_and_cited_reply_even_without_acceptance_event() -> None:
    for original, quote in [
        (letter(YES + "\nПока подождите."), YES),
        (letter(YES), SUBJECT),
        (letter(YES), "Подтверждаю"),
        (letter(YES, SUBJECT.replace("17:00", "16:00")), YES),
        (f"{RECEIVED} — шлюз принял ответ.", "шлюз принял ответ."),
    ]:
        body = approval(quote)
        body.timeline.clear()
        result = validate_assembly(body, context(original))
        assert "departure_consent_missing" in {i.code for i in result.issues}


def test_stale_reply_or_another_messages_event_cannot_supply_proof() -> None:
    ambiguous = "Обсужу с семьёй."
    old = letter(YES).replace("09:36", "09:35")
    result = validate_assembly(approval(YES), context(old, letter(ambiguous)))
    assert "departure_consent_missing" in {i.code for i in result.issues}
    body = approval(YES, "2")
    body.timeline[0].evidence = [Evidence(source_id="1", fragments=[RECEIVED, ambiguous])]
    result = validate_assembly(
        body, context(letter(ambiguous).replace("09:36", "09:35"), letter(YES))
    )
    assert "departure_event_unsupported" in {i.code for i in result.issues}
