"""An original and a delivery receipt must refer to the same withdrawal."""

import copy
import hashlib
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.inputs import AnalysisInput, canonical_json
from proofline.validation import validate_assembly

STUDY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evals/generalization/v1/run.py"))


def example():
    _, data = STUDY["load"]()
    case = data["cases.json"]["N10"]
    snapshot = STUDY["make_snapshot"](case).model_dump(mode="json")
    return snapshot, data["probes.json"]["N10"]["body"], data["reference.json"]["N10"]["body"]


def check(snapshot, card):
    context = AnalysisInput.model_validate_json(canonical_json(snapshot)).to_validation_context()
    return validate_assembly(AssemblyOutput.model_validate(card), context)


def replace_source(snapshot, i, old, new):
    source = snapshot["catalog"][i]
    assert old in source["text"]
    source["text"] = source["text"].replace(old, new)
    source["text_sha256"] = hashlib.sha256(source["text"].encode()).hexdigest()


def omit_ids(card):
    for item in card["facts"] + card["timeline"]:
        for evidence in item["evidence"]:
            evidence["fragments"] = [
                q for q in evidence["fragments"] if not q.startswith("Message-ID:")
            ]


def test_wrong_receipt_cannot_establish_delivery_but_a_request_is_reviewable():
    snapshot, bad, safe = example()
    result = check(snapshot, bad)
    assert result.state == "blocked_for_approval"
    assert result.issues[0].code == "withdrawal_message_mismatch"
    assert all(value in result.issues[0].message for value in ("G206-B", "G206-A"))
    assert not check(snapshot, safe).issues


@pytest.mark.parametrize(
    "change",
    ["clipped", "no_event", "only_event", "no_original", "no_receipt", "mixed", "other_case_id"],
)
def test_removed_citations_and_unrelated_evidence_do_not_bypass_the_check(change):
    snap, bad, _ = example()
    omit_ids(bad)
    if change == "no_event":
        bad["timeline"] = []
    elif change == "only_event":
        bad["facts"][0]["value"] = "unconfirmed"
        bad["readiness"] = "human_review"
    elif change in {"no_original", "no_receipt"}:
        bad["timeline"] = []
        bad["facts"][0]["evidence"].pop(0 if change == "no_original" else 1)
    elif change == "mixed":
        extra = copy.deepcopy(snap["catalog"][1])
        extra.update(source_id="also", position=3, locator="extra", version_id="extra-v1")
        snap["catalog"].append(extra)
        replace_source(snap, 3, "G206-A", "G206-B")
        bad["facts"][0]["evidence"].append({"source_id": "also", "fragments": [extra["text"]]})
    elif change == "other_case_id":
        snap["case_id"] = bad["case_id"] = "untagged"
        for source in snap["catalog"]:
            source["case_id"] = "untagged"
    assert any(i.code.startswith("withdrawal_message_") for i in check(snap, bad).issues)


@pytest.mark.parametrize(
    "header",
    [
        "",
        "Message-ID: ",
        "Message-ID: <G206-B>\nMessage-ID: <G206-A>",
        "In-Reply-To: <G206-B>",
        "Message-ID: <G206-B> <G206-A>",
        "Message-ID: <G206-B2>",
    ],
)
def test_matching_thread_or_partial_ids_are_not_sufficient(header):
    snap, bad, _ = example()
    omit_ids(bad)
    replace_source(snap, 1, "Message-ID: <G206-A>", header)
    assert check(snap, bad).state == "blocked_for_approval"


def test_separate_documents_without_ids_cannot_be_joined_by_subject():
    snap, bad, _ = example()
    omit_ids(bad)
    replace_source(snap, 0, "Message-ID: <G206-B>\n", "")
    replace_source(snap, 1, "Message-ID: <G206-A>\n", "")
    assert check(snap, bad).issues[0].code == "withdrawal_message_unverified"


def test_the_matched_id_does_not_make_sending_time_a_receipt():
    snap, bad, _ = example()
    omit_ids(bad)
    replace_source(snap, 1, "G206-A", "G206-B")
    event = bad["timeline"][1]
    sent = bad["timeline"][0]
    event["time"]["value"] = sent["time"]["value"]
    event["evidence"][1]["fragments"].append(sent["evidence"][0]["fragments"][0])
    assert check(snap, bad).issues[0].code == "withdrawal_message_unverified"


def test_current_matching_receipt_and_unrelated_unquoted_receipt():
    snap, bad, _ = example()
    omit_ids(bad)
    original_receipt = dict(snap["catalog"][1])
    original_receipt.update(source_id="other", position=3, locator="other", version_id="other-v1")
    snap["catalog"].append(original_receipt)
    replace_source(snap, 1, "Message-ID: <G206-A>", "message-id: <G206-B>")
    replace_source(snap, 1, "на вопрос о провозе велосипеда", "на отказ от поездки")
    replace_source(
        snap,
        2,
        "Во входящем журнале нет подтверждения приёма G206-B.",
        "Доставка G206-B подтверждена.",
    )
    assert not check(snap, bad).issues
    bad["timeline"][1]["evidence"][0]["source_id"] = "other"
    assert check(snap, bad).state == "blocked_for_approval"
