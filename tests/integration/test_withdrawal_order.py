"""The declared order must agree with the instants, independently of local clocks."""

import copy
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput
from proofline.validation import validate_assembly

STUDY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evals/generalization/v1/run.py"))
BEFORE = "before_supplier_cancel"
AFTER = "after_supplier_cancel"


def pair(received="2026-03-19T12:15:00+03:00", cancelled="2026-03-19T14:10:00+05:00"):
    _, data = STUDY["load"]()
    case = data["cases.json"]["N02"]
    case["case_id"] = "different-case"
    case["sources"][0]["text"] = case["sources"][0]["text"].replace(
        "2026-03-19T12:15:00+03:00", received
    )
    case["sources"][1]["text"] = case["sources"][1]["text"].replace(
        "2026-03-19T14:10:00+05:00", cancelled
    )
    output = data["probes.json"]["N02"]["body"]
    output["case_id"] = case["case_id"]
    for entry, stamp, line in [
        (output["timeline"][0], cancelled, case["sources"][1]["text"]),
        (output["timeline"][1], received, case["sources"][0]["text"].splitlines()[1]),
    ]:
        entry["time"]["value"] = stamp
        entry["evidence"][0]["fragments"][0] = line
    output["facts"][0]["evidence"][0]["fragments"][0] = case["sources"][0]["text"].splitlines()[1]
    output["facts"][0]["evidence"][1]["fragments"][0] = case["sources"][1]["text"]
    output["facts"][1]["evidence"][0]["fragments"][0] = case["sources"][1]["text"]
    return AssemblyOutput.model_validate(output), STUDY["make_snapshot"](
        case
    ).to_validation_context()


def test_a_sorted_timeline_can_still_have_the_wrong_answer():
    body, context = pair()
    original = copy.deepcopy(body)
    result = validate_assembly(body, context)
    assert body == original
    (issue,) = result.issues
    assert (issue.code, issue.path) == ("withdrawal_order_mismatch", ("facts", 0, "value"))
    assert "09:10" in issue.message and "09:15" in issue.message and "UTC" in issue.message
    body.facts[0].value = AFTER
    assert not validate_assembly(body, context).issues


@pytest.mark.parametrize(
    ("received", "cancelled", "correct"),
    [
        ("2026-03-19T23:59:00-03:00", "2026-03-20T01:00:00Z", AFTER),
        ("2026-03-20T00:01:00+05:30", "2026-03-19T21:40:00+02:00", BEFORE),
        ("2026-03-19T09:10:00.000001Z", "2026-03-19T14:10:00+05:00", AFTER),
        ("2026-03-19T14:15:00+05:00", "2026-03-19T12:20:00+0300", BEFORE),
    ],
)
def test_time_order_across_dates_and_offsets(received, cancelled, correct):
    body, context = pair(received, cancelled)
    if correct == BEFORE:
        body.timeline.reverse()
    body.facts[0].value = correct
    assert not validate_assembly(body, context).issues
    body.facts[0].value = BEFORE if correct == AFTER else AFTER
    assert [i.code for i in validate_assembly(body, context).issues] == [
        "withdrawal_order_mismatch"
    ]


def test_equal_instants_cannot_be_ordered():
    body, context = pair("2026-03-19T12:10:00+03:00")
    for value in (BEFORE, AFTER):
        body.facts[0].value = value
        assert validate_assembly(body, context).state == "blocked_for_approval"
    body.facts[0].value = "unconfirmed"
    body.readiness = "human_review"
    assert not validate_assembly(body, context).issues


@pytest.mark.parametrize(
    "change",
    ["no_receipt", "no_cancel", "two_receipts", "sent_time", "form", "no_offset", "wrong_role"],
)
def test_a_direction_requires_a_single_evidenced_receipt_and_cancellation(change):
    body, context = pair()
    if change == "no_receipt":
        body.timeline.pop()
    elif change == "no_cancel":
        body.timeline.pop(0)
    elif change == "two_receipts":
        body.timeline.append(copy.deepcopy(body.timeline[1]))
    elif change == "sent_time":
        event = body.timeline[1]
        event.time.value = "2026-03-19T11:58:00+03:00"
        event.evidence[0].fragments[0] = event.time.value
        body.timeline.reverse()
    elif change == "form":
        body.timeline[1].event_type = "customer_message_received"
    elif change == "no_offset":
        body.timeline[1].time.value = "2026-03-19T12:15:00"
    else:
        body.timeline[1].time.role = "sent"
    assert validate_assembly(body, context).state == "blocked_for_approval"
