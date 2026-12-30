"""Only an unambiguous timestamp in the selected form can supply its sending event."""

import pytest

from proofline.domain.assembly import AssemblyOutput, EventTime, Evidence, TimelineEvent
from proofline.domain.sources import SourceReference, SourceSnapshot, ValidationContext
from proofline.validation import validate_assembly
from proofline.validation.support_form import form_submission

SENT = "2026-09-18T12:09:55+03:00"
RECEIVED = "2026-09-18T12:10:00+03:00"
LINE = f"Отправлено клиентом через форму: {SENT}"
RECEIPT = f"Получено службой поддержки: {RECEIVED}"
FORM = f"Входящее обращение клиента\n{LINE}\n{RECEIPT}\nГде ответ?"


def context(*texts: str) -> ValidationContext:
    refs = tuple(
        SourceReference(case_id="other", source_id=str(i), kind="document", locator=f"doc:{i}")
        for i in range(len(texts))
    )
    return ValidationContext(
        case_id="other",
        requested_fact_keys=("withdrawal_timing",),
        catalog=refs,
        sources=tuple(
            SourceSnapshot.from_text(ref, version_id="v2", text=text)
            for ref, text in zip(refs, texts, strict=True)
        ),
    )


def body() -> AssemblyOutput:
    return AssemblyOutput.model_validate(
        {
            "case_id": "other",
            "facts": [{"key": "withdrawal_timing", "value": "unconfirmed", "evidence": []}],
            "timeline": [
                {
                    "event_type": "customer_message_received",
                    "time": {"value": RECEIVED, "role": "received"},
                    "evidence": [{"source_id": "0", "fragments": [RECEIPT]}],
                }
            ],
            "readiness": "request_evidence",
            "follow_up": {
                "action": "ask_user",
                "locator": None,
                "requirements": ["original_customer_message", "delivery_receipt"],
            },
        }
    )


@pytest.mark.parametrize(
    "text",
    [
        FORM.replace(LINE, "Date: " + SENT),
        "Пересказ клиента\n" + FORM,
        FORM.replace(SENT, "2026-09-18T12:09:55"),
        FORM.replace(SENT, "2026-09-18T11:10:00+01:00"),
        FORM.replace(RECEIVED, "вчера"),
        FORM + "\n" + LINE,
        FORM + "\n" + RECEIPT,
    ],
)
def test_no_suggested_event_from_ambiguous_or_unusable_headers(text: str) -> None:
    assert form_submission(context(text)) is None


def test_no_cross_document_or_unselected_evidence() -> None:
    assert form_submission(context(LINE, RECEIPT)) is None
    assert form_submission(context(FORM, FORM)) is None
    assert form_submission(context(FORM).model_copy(update={"sources": ()})) is None


def test_distinguish_an_email_and_the_form_by_source_and_instant() -> None:
    original = "Date: 2026-09-18T07:00:00Z"
    ctx = context(FORM, original)
    output = body()
    output.timeline.insert(
        0,
        TimelineEvent(
            event_type="customer_replied",
            time=EventTime(role="sent", value=original[6:]),
            evidence=[Evidence(source_id="1", fragments=[original])],
        ),
    )
    assert [i.code for i in validate_assembly(output, ctx).issues] == ["support_form_send_missing"]
    mark = form_submission(ctx)
    assert mark and mark.position(output) == 1
    output.timeline.insert(1, mark.event())
    checked = validate_assembly(output, ctx)
    assert checked.issues == ()
    assert checked.fragments[1].source_version_id == "v2"
    assert checked.fragments[1].fragment == LINE
    output.timeline.insert(1, mark.event())
    assert "duplicate_events" in {i.code for i in validate_assembly(output, ctx).issues}


@pytest.mark.parametrize(
    ("sid", "value", "quote"), [("0", RECEIVED, RECEIPT), ("0", SENT, SENT), ("1", SENT, LINE)]
)
def test_wrong_send_requires_manual_review_instead_of_a_duplicate(
    sid: str, value: str, quote: str
) -> None:
    output = body()
    output.timeline.insert(
        0,
        TimelineEvent(
            event_type="customer_replied",
            time=EventTime(role="sent", value=value),
            evidence=[Evidence(source_id=sid, fragments=[quote])],
        ),
    )
    assert [i.code for i in validate_assembly(output, context(FORM, "Копия\n" + LINE)).issues] == [
        "support_form_send_conflict"
    ]
