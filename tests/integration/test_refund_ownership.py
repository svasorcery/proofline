"""Credit ownership must come from the question and linked source versions."""

import hashlib
import json
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.inputs import AnalysisInput
from proofline.validation import validate_assembly

STUDY = Path(__file__).resolve().parents[2] / "evals/generalization/v1"


def record(name):
    rows = json.loads((STUDY / f"{name}.json").read_bytes())
    return next(row for row in rows if row["case_id"] == "N11")


def pair():
    snapshot = runpy.run_path(str(STUDY / "run.py"))["make_snapshot"](record("cases"))
    return snapshot.model_dump(mode="json"), record("probes")["body"]


def check(data, body):
    return validate_assembly(
        AssemblyOutput.model_validate(body),
        AnalysisInput.model_validate_json(json.dumps(data)).to_validation_context(),
    )


def test_same_card_and_amount_do_not_make_another_bookings_refund_valid():
    data, body = pair()
    assert check(data, record("reference")["body"]).issues == ()
    (issue,) = check(data, body).issues
    assert issue.code == "refund_booking_mismatch"
    assert "К-411" in issue.message and "К-414" in issue.message


def target_credit(data, body):
    data["user_text"] = "Что с возвратом по заказу К-414?"
    data["requested_fact_keys"] = ["payment_outcome"]
    body["facts"] = body["facts"][:1]
    body["timeline"] = body["timeline"][-1:]


def test_owned_posting_in_the_same_mixed_snapshot_is_reviewable():
    data, body = pair()
    target_credit(data, body)
    assert check(data, body).issues == ()
    data["user_text"] = "Заказ К-414 или К-411?"
    assert check(data, body).state == "blocked_for_approval"
    data["user_text"] = "Проверьте мой платёж."
    assert check(data, body).state == "blocked_for_approval"
    data["context"]["booking_id"] = "К-414"
    assert check(data, body).issues == ()


@pytest.mark.parametrize(
    "mutation",
    [
        "no_release_event",
        "event_only",
        "clipped",
        "ambiguous",
        "wrong_operation",
        "another_bank",
        "missing_header",
        "same_trace",
        "conflicting_metadata",
    ],
)
def test_cannot_bypass_binding(mutation):
    data, body = pair()

    def change(n, old, new):
        s = data["catalog"][n]
        s["text"] = s["text"].replace(old, new)
        s["text_sha256"] = hashlib.sha256(s["text"].encode()).hexdigest()

    if mutation == "no_release_event":
        body["timeline"] = body["timeline"][-1:]
        data["case_id"] = body["case_id"] = "unrelated"
        for s in data["catalog"]:
            s["case_id"] = "unrelated"
    elif mutation == "event_only":
        body["facts"][0] = record("reference")["body"]["facts"][0]
    else:
        for item in [body["facts"][0], body["timeline"][-1]]:
            for entry in item["evidence"]:
                entry["fragments"] = [f for f in entry["fragments"] if "К-414" not in f]
        if mutation != "clipped":
            target_credit(data, body)
        if mutation == "ambiguous":
            data["user_text"] = "Брони К-411 и К-414. По какой из них возврат?"
        if mutation == "wrong_operation":
            change(3, "H74", "H71")
        if mutation == "another_bank":
            change(3, "К-414", "К-411")
        if mutation == "missing_header":
            change(2, "К-414 · H74 · 95 USD", "")
        if mutation == "same_trace":
            change(1, "Списаний по H71 нет.", data["catalog"][2]["text"].splitlines()[-1])
        if mutation == "conflicting_metadata":
            data["context"]["booking_id"] = "К-411"
    result = check(data, body)
    assert result.state == "blocked_for_approval"
    assert any(i.code.startswith("refund_booking_") for i in result.issues)
