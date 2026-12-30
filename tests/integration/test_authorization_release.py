"""The scheduled expiry of a hold is not a completed bank reversal."""

import copy
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput, Evidence
from proofline.validation import validate_assembly
from proofline.validation.assembly import validate_assembly_v6

STUDY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evals/generalization/v1/run.py"))
RELEASED = "2026-08-25T10:42:11+03:00"
POSTING = f"{RELEASED} | auth.reverse | резерв 300 USD снят полностью"


def sample(*, correct=False):
    _, data = STUDY["load"]()
    case = data["cases.json"]["N14"]
    body = data["reference.json" if correct else "probes.json"]["N14"]["body"]
    body["case_id"] = case["case_id"] = "other"
    return case, AssemblyOutput.model_validate(body)


def check(case, body, validator=validate_assembly):
    return validator(body, STUDY["make_snapshot"](case).to_validation_context())


def posted(line=POSTING, source="s2"):
    case, body = sample()
    doc = next(s for s in case["sources"] if s["source_id"] == source)
    doc["text"] += "\n" + line
    body.facts[0].evidence = [Evidence(source_id=source, fragments=[line])]
    event = body.timeline[-1]
    event.time.value = RELEASED
    event.evidence = copy.deepcopy(body.facts[0].evidence)
    return case, body


def test_the_forecast_is_blocked_but_the_manual_check_is_reviewable():
    case, body = sample()
    original = copy.deepcopy(body)
    assert not check(case, body, validate_assembly_v6).issues
    result = check(case, body)
    assert [(i.code, i.path) for i in result.issues] == [
        ("authorization_release_unverified", ("facts", 0, "evidence")),
        ("authorization_release_event_unverified", ("timeline", 1, "evidence")),
    ]
    assert body == original
    _, correct = sample(correct=True)
    assert not check(case, correct).issues


@pytest.mark.parametrize(
    "change",
    ["no_event", "event_only", "bare_stamp", "admin", "other_label", "date_passed", "auth_open"],
)
def test_a_plan_cannot_be_promoted_by_editing_the_card(change):
    case, body = sample()
    event = body.timeline[-1]
    if change == "no_event":
        body.timeline.pop()
    elif change == "event_only":
        body.facts[0].value = "unconfirmed"
        body.readiness = "human_review"
    elif change == "bare_stamp":
        body.facts[0].evidence[0].fragments = [event.time.value]
        event.evidence[0].fragments = [event.time.value]
    elif change == "admin":
        body.timeline.pop()
        body.facts[0].evidence.pop(0)
    elif change == "other_label":
        label = "Разблокировка запланирована на "
        case["sources"][1]["text"] = label + event.time.value
        for item in (body.facts[0], event):
            item.evidence[0].fragments = [label + event.time.value]
    elif change == "date_passed":
        at = "2020-01-02T00:00:00Z"
        line = f"До {at} банк намерен снять блокировку."
        case["sources"][1]["text"] = line
        event.time.value = at
        body.timeline = [event]
        for item in (body.facts[0], event):
            item.evidence[0].fragments = [line]
    else:
        body.timeline.pop()
        body.facts[0].evidence[0].fragments = [case["sources"][1]["text"].splitlines()[0]]
    result = check(case, body)
    assert result.state == "blocked_for_approval"
    assert all(i.code.startswith("authorization_release_") for i in result.issues)


@pytest.mark.parametrize(
    "line",
    [
        f"{RELEASED} | auth.reverse.pending | банк снял резерв",
        f"{RELEASED} | auth.reverse | банк снимет резерв завтра",
        f"{RELEASED} | auth.reverse | резерв не снят",
        f"{RELEASED} | auth.reverse | запланировано",
        f"{RELEASED} | note | ожидаем auth.reverse",
        f"{RELEASED} | auth.reverse | банк снял резерв? Ожидается ответ.",
    ],
)
def test_neither_a_code_in_prose_nor_a_nonfinal_status_proves_release(line):
    assert check(*posted(line)).state == "blocked_for_approval"


@pytest.mark.parametrize(
    "change",
    [
        "wrong_kind",
        "fact_plan",
        "event_plan",
        "clipped",
        "second_event",
        "another_ledger",
        "wrong_time",
    ],
)
def test_only_the_cited_operation_can_support_the_claim(change):
    case, body = posted(source="s3" if change == "wrong_kind" else "s2")
    _, forecast = sample()
    if change == "fact_plan":
        body.facts[0] = forecast.facts[0]
    elif change == "event_plan":
        body.timeline[-1] = forecast.timeline[-1]
    elif change == "clipped":
        body.timeline[-1].evidence[0].fragments = [RELEASED]
    elif change == "second_event":
        body.timeline.insert(1, forecast.timeline[-1])
    elif change == "another_ledger":
        case["sources"].append({**case["sources"][1], "source_id": "different", "text": POSTING})
        body.timeline[-1].evidence[0].source_id = "different"
    elif change == "wrong_time":
        body.timeline[-1].evidence.extend(forecast.timeline[-1].evidence)
        body.timeline[-1].time.value = forecast.timeline[-1].time.value
    assert check(case, body).state == "blocked_for_approval"


def test_an_actual_reversal_after_the_forecast_is_reviewable():
    case, body = posted()
    assert not check(case, body).issues
    body.timeline[-1].evidence[0].fragments = [case["sources"][1]["text"]]
    assert not check(case, body).issues
