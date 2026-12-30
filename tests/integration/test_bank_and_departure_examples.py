"""Reproduce the two false blocks and challenge their boundaries on different source text."""

import json
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput
from proofline.validation import validate_assembly
from proofline.validation.assembly import validate_assembly_v6

STUDY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evals/generalization/v1/run.py"))
CREDIT = "Возврат по этому ARN зачислен на карту клиента в полном объёме."
POSTED = "Время зачисления на карту: "
REPLY = "Переоформляйте на 21:40. Это мой окончательный выбор, билет на 20:10 меняйте."


def sample(cid, kind="reference", *changes):
    _, data = STUDY["load"]()
    case = data["cases.json"][cid]
    body = data[f"{kind}.json"][cid]["body"]
    # Change documents and their quotations together. Literal span checks should still pass.
    case["case_id"] = body["case_id"] = "another-case"
    for old, new in changes:
        for obj in (case, body):
            updated = json.dumps(obj, ensure_ascii=False).replace(old, new)
            obj.update(json.loads(updated))
    return case, AssemblyOutput.model_validate(body)


def check(case, body, validator=validate_assembly):
    return validator(body, STUDY["make_snapshot"](case).to_validation_context())


@pytest.mark.parametrize(
    ("cid", "error"),
    [
        ("N07", "refund_posting_time_mismatch"),
        ("N08", "departure_reply_already_received"),
    ],
)
def test_review_correct_examples_only_and_keep_the_archived_evaluation(cid, error):
    case, body = sample(cid)
    assert check(case, body, validate_assembly_v6).state == "blocked_for_approval"
    assert check(case, body).state == "needs_operator_review"
    case, body = sample(cid, "probes")
    assert error in {i.code for i in check(case, body).issues}


def test_arn_does_not_override_the_booking_link_in_a_multi_payment_ledger():
    case, body = sample(
        "N11",
        "probes",
        ("Трасса: ", "ARN возврата: "),
        ("Дата проводки по карте получателя: ", POSTED),
        ("Кредитование карты получателя по указанной возвратной трассе завершено.", CREDIT),
        ("AR-74", "ARN-740"),
    )
    assert [i.code for i in check(case, body).issues] == ["refund_booking_mismatch"]
    case["user_text"] = "По заказу К-414 пришёл возврат?"
    assert not check(case, body).issues


def test_other_arn_and_posting_with_different_dates_and_amounts():
    case, body = sample(
        "N07",
        "reference",
        ("ARN-55194", "ARN-946205"),
        ("124 USD", "900 USD"),
        ("2026-06-10", "2026-06-11"),
    )
    assert not check(case, body).issues


@pytest.mark.parametrize(
    "change",
    [
        "different_trace",
        "negative",
        "pending",
        "second_trace",
        "second_date",
        "split",
        "no_confirmation",
        "wrong_time",
        "wrong_field",
        "early",
        "no_cited_date",
    ],
)
def test_a_matching_number_alone_never_confirms_a_refund(change):
    case, body = sample("N07")
    bank = case["sources"][1]
    event = body.timeline[-1]
    if change == "different_trace":
        case, body = sample(
            "N07", "reference", ("ARN возврата: ARN-55194", "ARN возврата: ARN-551940")
        )
    elif change in {"negative", "pending"}:
        text = (
            "Возврат по этому ARN не зачислен на карту клиента."
            if change == "negative"
            else "Возврат по этому ARN ожидает зачисления на карту."
        )
        case, body = sample("N07", "reference", (CREDIT, text))
    elif change == "second_trace":
        bank["text"] += "\nТрасса: ARN-222"
    elif change == "second_date":
        bank["text"] += "\n" + POSTED + "2026-06-11T00:02:13+02:00"
    elif change == "split":
        other = {**bank, "source_id": "other-bank", "text": CREDIT}
        case["sources"].append(other)
        bank["text"] = bank["text"].replace(CREDIT, "")
        for claim in [body.facts[0], event]:
            claim.evidence[-1].fragments.remove(CREDIT)
            claim.evidence.append(
                claim.evidence[-1].model_copy(
                    update={"source_id": "other-bank", "fragments": [CREDIT]}
                )
            )
    elif change == "no_confirmation":
        body.facts[0].evidence[1].fragments.remove(CREDIT)
    elif change == "wrong_time":
        case, body = sample("N07", "probes")
        body.timeline[-1].evidence[0].fragments.append(bank["text"].splitlines()[2])
    elif change == "wrong_field":
        case, body = sample("N07", "reference", (POSTED, "Время выдачи справки: "))
    elif change == "early":
        case, body = sample("N07", "reference", ("2026-06-10", "2026-06-08"))
        body.timeline.sort(key=lambda e: e.time.value)
    else:
        event.evidence[0].fragments.pop(0)
    result = check(case, body)
    assert result.state == "blocked_for_approval"
    assert not any(i.code == "fragment_not_literal" for i in result.issues)


@pytest.mark.parametrize(
    "reply",
    [
        "Переоформляйте на 21:40?",
        "Переоформляйте на 21:40. Только если без доплаты.",
        "Переоформляйте на 21:40. Пока не оформляйте.",
        "Переоформляйте на 21:41.",
        "Не переоформляйте на 21:40.",
        REPLY.replace("20:10", "20:11"),
    ],
)
def test_only_an_unconditional_change_can_make_a_request_redundant(reply):
    for kind in ("reference", "probes"):
        case, body = sample("N08", kind, (REPLY, reply))
        codes = {i.code for i in check(case, body).issues}
        if kind == "reference":
            assert "departure_consent_missing" in codes
        else:
            assert not codes


def test_newer_caution_overrides_the_instruction_even_if_only_the_old_mail_is_cited():
    case, body = sample("N08")
    original = case["sources"][1]
    later = original["text"].replace("10:09:42", "10:10:42").replace(REPLY, "Пока подождите.")
    case["sources"].append({**original, "source_id": "later", "text": later})
    assert "departure_consent_missing" in {i.code for i in check(case, body).issues}
    _, request = sample("N08", "probes")
    assert not check(case, request).issues


def test_an_excerpt_cannot_hide_a_condition_on_the_next_line():
    case, body = sample("N08")
    case["sources"][1]["text"] += "\nНо только если не нужно доплачивать."
    assert "departure_consent_missing" in {i.code for i in check(case, body).issues}
    _, request = sample("N08", "probes")
    assert not check(case, request).issues
