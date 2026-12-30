"""Different field names must not change the meaning of the recorded instants."""

import copy
import runpy
from pathlib import Path

import pytest

from proofline.domain.assembly import AssemblyOutput, Evidence
from proofline.validation import validate_assembly
from proofline.validation.assembly import validate_assembly_v6
from proofline.validation.cancellation import cancellation_review
from proofline.validation.support_form import form_submission

STUDY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "evals/generalization/v1/run.py"))


def example(cid, kind="probes"):
    _, data = STUDY["load"]()
    case = data["cases.json"][cid]
    body = data[f"{kind}.json"][cid]["body"]
    case["case_id"] = body["case_id"] = "other"
    return case, AssemblyOutput.model_validate(body)


def context(case):
    return STUDY["make_snapshot"](case).to_validation_context()


@pytest.mark.parametrize(
    ("cid", "code"),
    [
        ("N15", "support_form_send_missing"),
        ("N16", "notification_time_used_as_cancellation"),
    ],
)
def test_both_probes_are_blocked_with_the_original_source_wording(cid, code):
    case, body = example(cid)
    original = copy.deepcopy(body)
    ctx = context(case)
    assert not validate_assembly_v6(body, ctx).issues
    assert [i.code for i in validate_assembly(body, ctx).issues] == [code]
    assert body == original
    _, correct = example(cid, "reference")
    assert not validate_assembly(correct, ctx).issues


def test_unambiguous_operation_and_notice_use_full_instants_across_dates():
    case, body = example("N16")
    log = case["sources"][1]
    log["text"] = log["text"].replace("2026-11-06T23:38:00+03:00", "2026-11-07T01:38:00+05:00")
    review = cancellation_review(body, context(case))
    assert review and review.cancelled_at == "2026-11-07T01:38:00+05:00"
    assert review.received_at == "2026-11-06T23:49:01+03:00"
    assert review.value == "after_supplier_cancel" and review.position == 0
    assert review.operation.fragments == [log["text"].splitlines()[0]]
    log["text"] = log["text"].replace("01:38:00", "01:52:00")
    review = cancellation_review(body, context(case))
    assert review and review.value == "before_supplier_cancel" and review.position == 1


@pytest.mark.parametrize(
    "change",
    [
        "different_trip",
        "two_operations",
        "two_notices",
        "later",
        "tie",
        "unknown_offset",
        "different_letter",
        "other_document",
    ],
)
def test_no_suggested_replacement_on_weak_or_contradictory_evidence(change):
    case, body = example("N16")
    notice, log, letter = case["sources"]
    if change == "different_trip":
        log["text"] = log["text"].replace("К-312", "К-3120")
    elif change == "two_operations":
        log["text"] += "\n" + log["text"].splitlines()[0].replace("23:38", "23:39")
    elif change == "two_notices":
        notice["text"] += "\n" + notice["text"].splitlines()[1].replace("00:12", "00:14")
    elif change == "later":
        log["text"] = log["text"].replace("11-06T23:38", "11-07T00:15")
    elif change == "tie":
        log["text"] = log["text"].replace("23:38:00", "23:49:01")
    elif change == "unknown_offset":
        log["text"] = log["text"].replace("+03:00", "")
    elif change == "different_letter":
        letter["text"] = letter["text"].replace("К-312", "К-3120")
        body.timeline[0].evidence[0].fragments[1] = letter["text"].splitlines()[2]
    elif change == "other_document":
        log["kind"] = "document"
    assert cancellation_review(body, context(case)) is None
    assert validate_assembly(body, context(case)).state == "blocked_for_approval"


def test_mobile_submission_keeps_exact_headers_text_and_email_question():
    case, body = example("N15")
    ctx = context(case)
    form = form_submission(ctx)
    assert form and form.position(body) == 1
    assert form.line == case["sources"][0]["text"].splitlines()[0]
    body.timeline.insert(form.position(body), form.event(body))
    assert body == example("N15", "reference")[1]
    assert not validate_assembly(body, ctx).issues


@pytest.mark.parametrize(
    "change", ["duplicate", "mixed", "split", "quoted", "naive", "reversed", "another_form"]
)
def test_do_not_suggest_a_send_from_ambiguous_mobile_fields(change):
    case, _ = example("N15")
    form = case["sources"][0]
    lines = form["text"].splitlines()
    if change == "duplicate":
        form["text"] += "\n" + lines[0]
    elif change == "mixed":
        form["text"] = form["text"].replace(
            "Карточка создана в поддержке", "Получено службой поддержки"
        )
    elif change == "split":
        form["text"] = lines[0]
        case["sources"][2]["text"] = lines[1]
    elif change == "quoted":
        form["text"] = "Пересылаю текст формы:\n" + form["text"]
    elif change == "naive":
        form["text"] = form["text"].replace("+04:00", "")
    elif change == "reversed":
        form["text"] = form["text"].replace("11:37:22+04:00", "11:37:22+03:00")
    else:
        case["sources"].append({**form, "source_id": "different"})
    assert form_submission(context(case)) is None


def test_the_form_receipt_is_not_delivery_of_the_original_refusal():
    case, body = example("N15", "reference")
    body.timeline[-1].event_type = "customer_withdrawal"
    body.facts[0].value = "after_supplier_cancel"
    assert validate_assembly(body, context(case)).state == "blocked_for_approval"


@pytest.mark.parametrize("change", ["time", "text", "source"])
def test_mobile_receipt_must_be_separately_proven(change):
    case, body = example("N15", "reference")
    receipt = body.timeline[-1]
    if change == "time":
        receipt.time.value = body.timeline[1].time.value
        receipt.evidence = body.timeline[1].evidence
    elif change == "text":
        receipt.evidence[0].fragments = [receipt.time.value]
    else:
        case["sources"][2]["text"] += "\n" + receipt.evidence[0].fragments[0]
        receipt.evidence = [Evidence(source_id="s3", fragments=[receipt.evidence[0].fragments[0]])]
    assert "support_form_receipt_conflict" in {
        i.code for i in validate_assembly(body, context(case)).issues
    }


@pytest.mark.parametrize(
    "label",
    ["Когда письмо ушло пассажиру", "Когда письмо ушло клиенту", "КОГДА   ПИСЬМО УШЛО ПАССАЖИРУ"],
)
def test_a_clipped_dispatch_timestamp_cannot_prove_cancellation(label):
    case, body = example("N16")
    event = body.timeline[-1]
    event.evidence[0].fragments = [event.time.value]
    case["sources"][0]["text"] = case["sources"][0]["text"].replace(
        "Когда письмо ушло пассажиру", label
    )
    body.facts[0].evidence[-1].fragments = [event.time.value]
    body.facts[1].evidence[0].fragments[-1] = event.time.value
    assert [i.code for i in validate_assembly(body, context(case)).issues] == [
        "notification_time_used_as_cancellation"
    ]
