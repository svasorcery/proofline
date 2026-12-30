"""The right pair of events must be established before comparing their clocks."""

import copy
import json
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput
from proofline.validation import validate_assembly

ROOT = Path(__file__).resolve().parents[2]
snapshot = runpy.run_path(str(ROOT / "examples/n11_demo.py"))["snapshot"]


def pair(cid, *, good=False):
    data = json.loads((ROOT / "examples/event_pairs.json").read_bytes())
    row = next(item for item in data if item["case"]["case_id"] == cid)
    case = row["case"]
    body = row["reference" if good else "probe"]
    body["case_id"] = case["case_id"] = "different-case"
    return case, AssemblyOutput.model_validate(body)


def check(case, body):
    return validate_assembly(body, snapshot(case).to_validation_context())


@pytest.mark.parametrize(
    ("cid", "issue"),
    [
        ("H08", "withdrawal_message_unverified"),
        ("H11", "withdrawal_order_unverified"),
        ("H17", "notification_time_used_as_cancellation"),
    ],
)
def test_wrong_event_blocks_both_directions_even_when_only_the_time_is_quoted(cid, issue):
    case, body = pair(cid)
    _, good = pair(cid, good=True)
    case["sources"].reverse()
    assert not check(case, good).issues
    for direction in ("before_supplier_cancel", "after_supplier_cancel", "unconfirmed"):
        card = copy.deepcopy(body)
        card.facts[0].value = direction
        card.readiness = "human_review"
        for short in (False, True):
            if short:
                for e in card.timeline:
                    e.evidence[0].fragments = [e.time.value]
            result = check(case, card)
            assert result.state == "blocked_for_approval"
            assert result.issues[0].code == issue
            assert result.issues[0].path[0] == "timeline"
            assert all(i.code != "withdrawal_order_mismatch" for i in result.issues)


def test_sms_date_in_a_fact_cannot_survive_replacing_only_the_event():
    case, good = pair("H17", good=True)
    _, bad = pair("H17")
    good.facts[1] = bad.facts[1]
    assert check(case, good).issues[0].code == "withdrawal_order_unverified"


def test_shortened_recipient_timestamp_has_to_come_from_the_receipt_field():
    case, body = pair("H08")
    case["sources"][0]["text"] += "\nReceived by supplier: " + body.timeline[1].time.value
    assert check(case, body).state == "blocked_for_approval"


def test_another_segment_in_only_one_fact_is_also_a_conflict():
    case, good = pair("H11", good=True)
    _, bad = pair("H11")
    for idx in (0, 1):
        changed = copy.deepcopy(good)
        changed.facts[idx].evidence = bad.facts[idx].evidence
        assert check(case, changed).issues[0].code == "withdrawal_order_unverified"


def test_two_segments_without_an_identified_target_or_operation_are_not_comparable():
    case, good = pair("H11", good=True)
    case["user_text"] = "Сравните отказ и отмену."
    original = case["sources"][1]
    original["text"] = original["text"].replace("плечо B", "поездка")
    for item in [good.timeline[0], good.facts[0]]:
        item.evidence[0].fragments = [original["text"].splitlines()[1]]
    assert check(case, good).issues[0].code == "withdrawal_order_unverified"


def test_a_second_candidate_for_the_selected_leg_is_not_chosen_by_position():
    case, body = pair("H11", good=True)
    log = case["sources"][0]
    log["text"] += "\n" + log["text"].splitlines()[1].replace("15:52", "15:53")
    assert check(case, body).issues[0].code == "withdrawal_order_unverified"


def test_no_record_for_the_return_leg_allows_an_open_question_only():
    case, body = pair("H11")
    case["sources"][0]["text"] = case["sources"][0]["text"].splitlines()[0]
    assert check(case, body).issues[0].code == "withdrawal_order_unverified"
    body.timeline.pop(0)
    for f in body.facts:
        f.value = "unconfirmed"
        f.evidence = []
    body.readiness = "human_review"
    assert not check(case, body).issues


@pytest.mark.parametrize(
    "label",
    ["Передано СМС-оператору", "Время доставки уведомления абоненту", "Доставлено на телефон"],
)
def test_dispatch_and_delivery_are_not_the_time_of_cancellation(label):
    case, body = pair("H17")
    sms = case["sources"][1]
    line = sms["text"].splitlines()[-1]
    new = line.replace("Доставлено на телефон", label)
    sms["text"] = sms["text"].replace(line, new)
    for item in [body.timeline[1], *body.facts]:
        item.evidence[-1].fragments = [new if f == line else f for f in item.evidence[-1].fragments]
    assert check(case, body).issues[0].code == "notification_time_used_as_cancellation"
