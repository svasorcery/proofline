"""Use the cited timestamp's position in the original, not the case or model identity."""

import pytest

from proofline.domain.assembly import AssemblyOutput, EventTime, Evidence, FollowUp, TimelineEvent
from proofline.domain.sources import SourceReference, SourceSnapshot, ValidationContext
from proofline.validation import validate_assembly

SENT = "2026-10-05T15:05:00+03:00"
CREATED = "2026-10-05T15:00:00+03:00"
CANCELLED = "2026-10-04T10:00:00+03:00"
NOTICE = f"Уведомление отправлено клиенту: {SENT}"
OPERATION = f"{CANCELLED} | операция поставщика | бронирование снято с исполнения"


def check_time(
    time: str, document: str, quote: str, log: str = OPERATION, *, cite_log: bool = False
):
    notice = SourceReference(case_id="other", source_id="mail", kind="document", locator="mail")
    journal = SourceReference(case_id="other", source_id="log", kind="provider_log", locator="log")
    ctx = ValidationContext(
        case_id="other",
        requested_fact_keys=(),
        catalog=(notice, journal),
        sources=(
            SourceSnapshot.from_text(notice, version_id="n2", text=document),
            SourceSnapshot.from_text(journal, version_id="l3", text=log),
        ),
    )
    evidence = [Evidence(source_id="mail", fragments=[quote])]
    if cite_log:
        evidence.append(Evidence(source_id="log", fragments=[log]))
    output = AssemblyOutput(
        case_id="other",
        facts=[],
        readiness="human_review",
        follow_up=FollowUp(action="none", locator=None, requirements=[]),
        timeline=[
            TimelineEvent(
                event_type="supplier_cancelled",
                time=EventTime(value=time, role="occurred"),
                evidence=evidence,
            )
        ],
    )
    return validate_assembly(output, ctx)


@pytest.mark.parametrize("quote", [SENT, NOTICE, NOTICE + "\nУведомляем об отмене рейса."])
def test_sending_a_notice_is_not_supplier_cancellation(quote: str) -> None:
    document = f"📩 Отель\nДокумент сформирован: {CREATED}\n{NOTICE}\nУведомляем об отмене рейса."
    result = check_time(SENT, document, quote, cite_log=True)
    assert result.state == "blocked_for_approval"
    assert [(issue.code, issue.path) for issue in result.issues] == [
        ("notification_time_used_as_cancellation", ("timeline", 0, "evidence"))
    ]
    assert result.fragments[0].fragment == quote


def test_check_uses_real_source_labels_and_other_timestamps() -> None:
    time = "2027-01-03T17:22:30Z"
    document = f"Уведомление об отмене\n  Дата отправки уведомления:   {time}  "
    assert (
        check_time(time, document, time).issues[0].code == "notification_time_used_as_cancellation"
    )
    generated = f"Документ сформирован: {CREATED}\n{NOTICE}"
    assert (
        check_time(CREATED, generated, CREATED).issues[0].code
        == "document_time_used_as_cancellation"
    )


def test_coincident_operation_requires_its_own_citation() -> None:
    journal = OPERATION.replace(CANCELLED, SENT)
    assert check_time(SENT, NOTICE, SENT, journal).state == "blocked_for_approval"
    assert check_time(SENT, NOTICE, SENT, journal, cite_log=True).issues == ()
    assert check_time(CANCELLED, NOTICE, NOTICE, cite_log=True).issues == ()


def test_dispatch_logged_by_provider_does_not_count_as_operation() -> None:
    log = f"{SENT} | отправка уведомления | рейс отменён"
    message = f"Уведомление об отмене отправлено клиенту: {SENT}"
    result = check_time(SENT, message, SENT, log, cite_log=True)
    assert [issue.code for issue in result.issues] == ["notification_time_used_as_cancellation"]


def test_notice_can_also_contain_an_independent_operation_time() -> None:
    actual = f"Бронирование отменено: {SENT}"
    mixed = f"{NOTICE}\n{actual}"
    assert check_time(SENT, mixed, actual).issues == ()
    assert check_time(SENT, mixed, NOTICE).state == "blocked_for_approval"
    assert check_time(SENT, mixed, mixed).issues == ()
    assert check_time(CANCELLED, NOTICE, NOTICE).issues[0].code == "time_not_in_fragments"
