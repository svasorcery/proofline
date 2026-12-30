"""Cross-check the synthetic study at the HTTP and persistence boundary, with no model."""

import copy
import os
import runpy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from proofline.api.app import create_app
from proofline.application.seed import seed_demo
from proofline.config import Settings
from proofline.domain.inputs import AnalysisInput, canonical_json, compatibility_digest, json_digest
from proofline.persistence.database import Database
from proofline.persistence.migrate import upgrade_database
from proofline.providers.replay import PreparedReplay, ReplayCatalog, ReplayOption, SeedCase

STUDY = Path(__file__).resolve().parents[2] / "evals/generalization/v1"
CARDS = {"reference": "reference.json", "probe": "probes.json"}


class AuthoredExamples(ReplayCatalog):
    """Test-only in-memory cards, not recordings or predictions from a provider."""

    def __init__(self, examples: dict, make_snapshot) -> None:
        self.cases = tuple(
            SeedCase(case["title"], make_snapshot(case)) for case in examples["cases.json"].values()
        )
        self.examples = examples
        self.digests = {case.input.case_id: compatibility_digest(case.input) for case in self.cases}

    def options(self, input_data: AnalysisInput) -> list[ReplayOption]:
        cid = input_data.case_id
        digest = compatibility_digest(input_data)
        assert self.digests[cid] == digest
        return [
            ReplayOption(
                replay_id=f"{cid}-{variant}",
                case_id=cid,
                condition=variant,
                recorded_on="2026-12-27",
                model="authored-test-card",
                input_digest=digest,
                prompt_sha256="not-applicable",
                output_sha256=json_digest(self.examples[CARDS[variant]][cid]["body"]),
            )
            for variant in CARDS
        ]

    def prepare(self, replay_id: str, input_data: AnalysisInput) -> PreparedReplay:
        option = next(o for o in self.options(input_data) if o.replay_id == replay_id)
        body = self.examples[CARDS[option.condition]][input_data.case_id]["body"]
        return PreparedReplay(
            option,
            canonical_json(body),
            {
                "mode": "replay",
                "replay_id": replay_id,
                "new_model_call": False,
                "authored_test": True,
            },
            None,
        )


@pytest.mark.postgres
def test_challenge_matches_runtime_without_approving_any_card(postgres_engine: Engine) -> None:
    runner = runpy.run_path(str(STUDY / "run.py"))
    _, examples = runner["load"]()
    catalog = AuthoredExamples(examples, runner["make_snapshot"])
    upgrade_database(postgres_engine)
    database = Database(postgres_engine, sessionmaker(postgres_engine, expire_on_commit=False))
    assert len(seed_demo(database, catalog)) == 18
    settings = Settings(
        database_url=os.environ["TEST_DATABASE_URL"],
        live_enabled=False,
        auto_prepare_replay=False,
        guest_mode=False,
    )
    with TestClient(create_app(settings, database=database, provider=catalog)) as client:
        for cid, case in examples["cases.json"].items():
            base = f"/api/v1/cases/{cid}"
            for variant, filename in CARDS.items():
                version = client.get(base).json()["version"]
                key = f"{cid}-{variant}"
                submitted = client.post(
                    base + "/runs",
                    headers={"Idempotency-Key": key},
                    json={"expected_case_version": version, "mode": "replay", "replay_id": key},
                )
                assert submitted.status_code == 201, submitted.text
                run = submitted.json()
                assert run["status"] == "succeeded" and run["mode"] == "replay"
                assert run["generation_profile"]["new_model_call"] is False
                proposal = client.get("/api/v1/proposals/" + run["proposal_revision_id"]).json()
                body = examples[filename][cid]["body"]
                expected = runner["evaluate"](case, body, variant)
                assert proposal["body"] == body and proposal["active"]
                assert proposal["decision"] is None
                assert proposal["snapshot"]["user_text"] == case["user_text"]
                assert (
                    proposal["latest_validation"]["profile_version"]
                    == settings.effective_validation_profile
                )
                hotels = {"N04", "N09", "N13"}
                if cid in hotels:
                    assert not proposal["room_consent_valid"]
                    assert proposal["confirmed_room_conditions"] == []
                    review = proposal["hotel_review"]
                    assert (
                        review["value"]
                        == examples["reference.json"][cid]["body"]["facts"][0]["value"]
                    )
                    assert (
                        review["requirements"]
                        == examples["reference.json"][cid]["body"]["follow_up"]["requirements"]
                    )
                    assert review["guest"]["source_id"] == "s2"
                if cid == "N14":
                    review = proposal["release_review"]
                    assert review["scheduled_at"] == "2026-08-23T00:00:00+03:00"
                    assert "авторизация активна" in review["status"]
                    assert [review["ledger"], review["bank"]] == examples["reference.json"][cid][
                        "body"
                    ]["facts"][0]["evidence"]
                    if variant == "probe":
                        assert [i["code"] for i in proposal["blocking_issues"]] == [
                            "authorization_release_unverified",
                            "authorization_release_event_unverified",
                        ]
                if cid == "N15" and variant == "probe":
                    suggestion = proposal["form_submission"]
                    assert suggestion["index"] == 1
                    assert (
                        suggestion["event"]
                        == examples["reference.json"][cid]["body"]["timeline"][1]
                    )
                if cid == "N16":
                    timing = proposal["cancellation_review"]
                    assert timing["value"] == "after_supplier_cancel" and timing["position"] == 0
                    assert timing["cancelled_at"] == "2026-11-06T23:38:00+03:00"
                    assert timing["received_at"] == "2026-11-06T23:49:01+03:00"
                    assert timing["notified_at"] == "2026-11-07T00:12:00+03:00"
                    assert timing["operation"]["source_id"] == "s2"
                if cid in {"N02", "N07", "N08", "N10", "N11", "N14", "N15", "N16"} | hotels:
                    if variant == "probe":
                        assert proposal["status"] == "blocked_for_approval"
                        expected_issue = {
                            "N02": "withdrawal_order_mismatch",
                            "N04": "hotel_room_conditions",
                            "N07": "refund_posting_time_mismatch",
                            "N08": "departure_reply_already_received",
                            "N09": "hotel_guest_declined",
                            "N10": "withdrawal_message_mismatch",
                            "N11": "refund_booking_mismatch",
                            "N13": "hotel_missing_condition",
                            "N14": "authorization_release_unverified",
                            "N15": "support_form_send_missing",
                            "N16": "notification_time_used_as_cancellation",
                        }[cid]
                        assert proposal["blocking_issues"][0]["code"] == expected_issue
                        path = f"/api/v1/proposals/{proposal['id']}"
                        response = client.post(
                            path + "/decision",
                            headers={"Idempotency-Key": f"{cid}-block"},
                            json={
                                "kind": "approve",
                                "reason": "Проверка блокировки",
                                "expected_case_version": proposal["case_version"],
                            },
                        )
                        assert response.status_code == 409
                        assert response.json()["code"] == "VALIDATION_BLOCKED"
                        assert client.get(path).json()["decision"] is None
                    else:
                        assert proposal["status"] == "needs_operator_review"
                assert proposal["status"] == expected["state"]
                assert proposal["blocking_issues"] == expected["issues"]
                assert len(proposal["latest_validation"]["resolved_spans"]) == expected["spans"]
                if cid in {"N07", "N08", "N14", "N15", "N16"} | hotels and variant == "probe":
                    check_corrected_example(
                        client, proposal, examples["reference.json"][cid]["body"]
                    )
                if cid == "N10" and variant == "probe":
                    check_edited_withdrawal(client, proposal)
                if cid == "N02":
                    assert proposal["withdrawal_order"] == {
                        "cancelled_utc": "2026-03-19T09:10:00Z",
                        "received_utc": "2026-03-19T09:15:00Z",
                        "value": "after_supplier_cancel",
                        "difference": "5 мин",
                    }
                    if variant == "probe":
                        check_order_revision(client, proposal)


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("group", "expected"),
    [
        (
            "event-pairs",
            {
                "H08": "withdrawal_message_unverified",
                "H11": "withdrawal_order_unverified",
                "H17": "notification_time_used_as_cancellation",
            },
        ),
        ("H03-H10", {"H03": "refund_fact_event_conflict", "H10": "hotel_missing_condition"}),
    ],
)
def test_paired_examples_require_the_right_evidence(postgres_engine: Engine, group, expected):
    demo = runpy.run_path(str(STUDY.parents[2] / "examples/n11_demo.py"))
    catalog = demo["Examples"](STUDY, group)
    upgrade_database(postgres_engine)
    db = Database(postgres_engine, sessionmaker(postgres_engine, expire_on_commit=False))
    assert len(seed_demo(db, catalog)) == 2 * len(expected)
    settings = Settings(
        database_url=os.environ["TEST_DATABASE_URL"],
        live_enabled=False,
        auto_prepare_replay=False,
        guest_mode=False,
    )
    with TestClient(create_app(settings, database=db, provider=catalog)) as client:
        for cid, code in expected.items():
            versions = []
            for name in (cid, cid + "B"):
                base = f"/api/v1/cases/{name}"
                run = client.post(
                    base + "/runs",
                    headers={"Idempotency-Key": name},
                    json={
                        "expected_case_version": client.get(base).json()["version"],
                        "mode": "replay",
                        "replay_id": "offline-" + name,
                    },
                )
                assert run.status_code == 201, run.text
                versions.append(
                    client.get("/api/v1/proposals/" + run.json()["proposal_revision_id"]).json()
                )
            bad, good = versions
            assert good["status"] == "needs_operator_review" and good["decision"] is None
            assert bad["blocking_issues"][0]["code"] == code
            assert bad["withdrawal_order"] is None and bad["cancellation_review"] is None
            path = f"/api/v1/proposals/{bad['id']}"
            denied = client.post(
                path + "/decision",
                headers={"Idempotency-Key": cid + "-deny"},
                json={
                    "kind": "approve",
                    "reason": "Проверка",
                    "expected_case_version": bad["case_version"],
                },
            )
            assert denied.status_code == 409 and denied.json()["code"] == "VALIDATION_BLOCKED"
            if cid == "H11":
                flipped = copy.deepcopy(bad["body"])
                flipped["facts"][0]["value"] = "before_supplier_cancel"
                saved = client.post(
                    path + "/revisions",
                    json={
                        "body": flipped,
                        "reason": "Только направление",
                        "expected_case_version": bad["case_version"],
                    },
                )
                assert saved.status_code == 201, saved.text
                bad = saved.json()
                assert bad["status"] == "blocked_for_approval" and bad["withdrawal_order"] is None
                assert bad["blocking_issues"][0]["code"] == code
            check_corrected_example(client, bad, {**good["body"], "case_id": cid})


def check_corrected_example(client: TestClient, parent: dict, body: dict) -> None:
    root = f"/api/v1/proposals/{parent['id']}"
    saved = client.post(
        root + "/revisions",
        json={
            "body": body,
            "reason": "Сверены исходные документы",
            "expected_case_version": parent["case_version"],
        },
    )
    assert saved.status_code == 201, saved.text
    revision = saved.json()
    assert revision["status"] == "needs_operator_review" and revision["decision"] is None
    assert not revision["room_consent_valid"]
    assert revision["snapshot"] == parent["snapshot"] and revision["body"] == body
    checked = client.post(
        f"/api/v1/proposals/{revision['id']}/validate",
        json={"expected_case_version": revision["case_version"]},
    )
    assert checked.status_code == 200 and checked.json()["blocking_issues"] == []
    assert client.get(root).json()["blocking_issues"] == parent["blocking_issues"]


def check_order_revision(client: TestClient, parent: dict) -> None:
    root = f"/api/v1/proposals/{parent['id']}"
    checked = client.post(
        root + "/validate", json={"expected_case_version": parent["case_version"]}
    )
    assert checked.status_code == 200
    assert checked.json()["blocking_issues"] == parent["blocking_issues"]
    body = copy.deepcopy(parent["body"])
    body["facts"][0]["value"] = "after_supplier_cancel"
    response = client.post(
        root + "/revisions",
        json={
            "body": body,
            "reason": "Сверено по UTC",
            "expected_case_version": checked.json()["case_version"],
        },
    )
    assert response.status_code == 201, response.text
    fixed = response.json()
    assert fixed["status"] == "needs_operator_review" and fixed["decision"] is None
    assert fixed["snapshot"] == parent["snapshot"] and fixed["body"] == body
    assert client.get(root).json()["body"] == parent["body"]
    again = client.post(
        f"/api/v1/proposals/{fixed['id']}/revisions",
        json={
            "body": parent["body"],
            "reason": "Контроль обратной правки",
            "expected_case_version": fixed["case_version"],
        },
    )
    assert again.status_code == 201
    assert again.json()["status"] == "blocked_for_approval"
    assert again.json()["blocking_issues"][0]["code"] == "withdrawal_order_mismatch"


def check_edited_withdrawal(client: TestClient, parent: dict) -> None:
    """Clipping all ID lines must not turn a foreign receipt into valid proof."""
    body = copy.deepcopy(parent["body"])
    for item in body["facts"] + body["timeline"]:
        for ref in item["evidence"]:
            ref["fragments"] = [s for s in ref["fragments"] if not s.startswith("Message-ID:")]
    root = f"/api/v1/proposals/{parent['id']}"
    saved = client.post(
        root + "/revisions",
        json={
            "body": body,
            "reason": "Проверка сокращённых цитат",
            "expected_case_version": parent["case_version"],
        },
    )
    assert saved.status_code == 201, saved.text
    revision = saved.json()
    assert revision["status"] == "blocked_for_approval"
    path = f"/api/v1/proposals/{revision['id']}"
    checked = client.post(
        path + "/validate", json={"expected_case_version": revision["case_version"]}
    )
    assert checked.status_code == 200, checked.text
    assert checked.json()["blocking_issues"][0]["code"] == "withdrawal_message_mismatch"
    denied = client.post(
        path + "/decision",
        headers={"Idempotency-Key": "n10-edited"},
        json={
            "kind": "approve",
            "reason": "Проверка сервера",
            "expected_case_version": checked.json()["case_version"],
        },
    )
    assert denied.status_code == 409 and denied.json()["code"] == "VALIDATION_BLOCKED"
    assert client.get(path).json()["decision"] is None
    assert client.get(root).json()["body"] == parent["body"]
