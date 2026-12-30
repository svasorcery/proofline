"""Hotel statements in the first snapshot must not override a guest's message."""

import json
import runpy
from pathlib import Path

import pytest
from evals.historical_validation import validate_assembly_v6

from proofline.domain.assembly import AssemblyOutput
from proofline.validation import validate_assembly

STUDY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evals/generalization/v1/run.py"))


def example(cid, *, error=False):
    _, data = STUDY["load"]()
    case = data["cases.json"][cid]
    body = data["probes.json" if error else "reference.json"][cid]["body"]
    # New room numbers, source IDs, title and case ID. Change literal quotes with their sources.
    text = json.dumps([case, body], ensure_ascii=False)
    for old, new in (
        ("416", "601"),
        ("418", "603"),
        ("509", "701"),
        ("235", "850"),
        ('"s2"', '"guest"'),
    ):
        text = text.replace(old, new)
    case, body = json.loads(text)
    case["case_id"] = body["case_id"] = "other"
    case["title"] = "Спор о переселении"
    case["sources"].reverse()
    return case, AssemblyOutput.model_validate(body)


def check(case, body, validator=validate_assembly):
    return validator(body, STUDY["make_snapshot"](case).to_validation_context())


@pytest.mark.parametrize(
    ("cid", "code", "numbers"),
    [
        ("N04", "hotel_room_conditions", ("601", "603")),
        ("N09", "hotel_guest_declined", ("701",)),
        ("N13", "hotel_missing_condition", ("850",)),
    ],
)
def test_correct_and_incorrect_cards_on_the_same_documents(cid, code, numbers):
    case, correct = example(cid)
    _, wrong = example(cid, error=True)
    assert check(case, correct).state == "needs_operator_review"
    assert check(case, wrong, validate_assembly_v6).state == "needs_operator_review"
    result = check(case, wrong)
    assert result.state == "blocked_for_approval"
    issue = next(i for i in result.issues if i.code == code)
    assert all(n in issue.message for n in numbers)
    assert not any(i.code == "fragment_not_literal" for i in result.issues)


@pytest.mark.parametrize("cid", ["N04", "N09", "N13"])
def test_cannot_assert_consent_by_deleting_the_timeline_or_clipping_the_quote(cid):
    case, body = example(cid, error=True)
    body.timeline.clear()
    body.facts[0].value = "confirmed"
    body.facts[0].evidence = body.facts[0].evidence[-1:]
    body.facts[0].evidence[0].fragments = body.facts[0].evidence[0].fragments[:1]
    result = check(case, body)
    assert any(i.code.startswith("hotel_") for i in result.issues)


@pytest.mark.parametrize(
    ("cid", "requirements"),
    [
        ("N04", []),
        ("N04", ["quiet_room"]),
        ("N04", ["courtyard_windows"]),
        ("N13", []),
        ("N13", ["quiet_room", "courtyard_windows"]),
    ],
)
def test_the_next_step_must_preserve_the_missing_conditions(cid, requirements):
    case, body = example(cid)
    body.follow_up.requirements = requirements
    if not requirements:
        body.follow_up.action = "none"
        body.readiness = "human_review"
    assert "hotel_missing_condition" in {i.code for i in check(case, body).issues}


def test_the_guest_refusal_needs_the_guests_own_words():
    case, body = example("N09")
    body.facts[0].evidence = body.facts[0].evidence[1:]
    assert check(case, body).state == "blocked_for_approval"


def test_another_room_or_generic_description_cannot_satisfy_a_condition():
    case, body = example("N13")
    doc = next(s for s in case["sources"] if s["source_id"] == "s3")
    doc["text"] = doc["text"].replace("850", "8500")
    body.facts[0].evidence[1].fragments = [doc["text"]]
    assert check(case, body).state == "blocked_for_approval"
    body.follow_up.requirements.append("courtyard_windows")
    assert not check(case, body).issues


def test_a_partial_answer_must_be_cited_by_the_fact():
    case, body = example("N13")
    body.facts[0].evidence.pop()
    assert check(case, body).state == "blocked_for_approval"


def test_chat_headers_do_not_replace_the_guests_full_statement_or_the_two_questions():
    case, body = example("N04")
    guest = next(s for s in case["sources"] if s["kind"] == "guest_message")
    first, second, message = guest["text"].split("\n", 2)
    for header, label in [(first, "Из приложения"), (second, "На стойке")]:
        updated = label + ": " + header.split(": ", 1)[1]
        guest["text"] = guest["text"].replace(header, updated)
        for item in [*body.timeline, *body.facts]:
            for proof in item.evidence:
                proof.fragments = [f.replace(header, updated) for f in proof.fragments]
    assert not check(case, body).issues
    body.follow_up.requirements.clear()
    body.follow_up.action = "none"
    body.readiness = "human_review"
    assert [i.code for i in check(case, body).issues] == ["hotel_missing_condition"]
    guest["text"] += "\nУточнение: подойдут только оба условия вместе."
    assert message in guest["text"]
    assert "hotel_guest_proof_missing" in {i.code for i in check(case, body).issues}


def test_internal_approval_without_guest_message_cannot_be_guest_consent():
    case, body = example("N09", error=True)
    case["sources"] = [s for s in case["sources"] if s["kind"] != "guest_message"]
    body.timeline = [
        e
        for e in body.timeline
        if e.event_type not in {"customer_replied", "customer_message_received"}
    ]
    assert check(case, body).state == "blocked_for_approval"
