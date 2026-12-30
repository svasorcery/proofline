"""HTTP contract and real PostgreSQL operator workflow acceptance."""

import importlib
import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.orm import sessionmaker

from proofline.config import Settings
from proofline.persistence.database import Database
from proofline.persistence.migrate import upgrade_database
from proofline.providers.replay import ReplayCatalog


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        ("CaseCreate", {"title": " ", "user_text": "text", "requested_fact_keys": []}),
        ("CaseCreate", {"title": "case", "user_text": " ", "requested_fact_keys": []}),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": {"bad": "\ud800"},
            },
        ),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": {"\ud800": {"invalid": None}},
            },
        ),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": {"nested": [{"\ud800": {"invalid": None}}]},
            },
        ),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": {"bad": float("nan")},
            },
        ),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": {"bad": "\u0000"},
            },
        ),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": {"\u0000": "bad key"},
            },
        ),
        (
            "CaseCreate",
            {"title": "case", "user_text": "\u0000", "requested_fact_keys": []},
        ),
        (
            "CaseCreate",
            {
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": ["payment_outcome", "payment_outcome"],
            },
        ),
        ("CasePatch", {"expected_case_version": 1}),
        ("CasePatch", {"expected_case_version": True, "title": "case"}),
        ("CasePatch", {"expected_case_version": 1, "title": None}),
        ("SourcePatch", {"expected_case_version": 1, "current_version_id": None}),
        ("SourcePatch", {"expected_case_version": 1, "position": -1}),
        (
            "SourceCreate",
            {
                "expected_case_version": 1,
                "kind": "document",
                "locator": "local:receipt",
                "title": "Receipt",
                "source_id": "forged",
            },
        ),
        ("RunCreate", {"expected_case_version": 1, "mode": "replay"}),
        ("RunCreate", {"expected_case_version": 1, "mode": "live", "replay_id": "v01"}),
        ("DecisionCreate", {"expected_case_version": 1, "kind": "approve", "reason": " "}),
        (
            "DecisionCreate",
            {"expected_case_version": 1, "kind": "approve", "reason": "ok", "actor": "forged"},
        ),
    ],
)
def test_commands_reject_ambiguous_or_untrusted_mutations(
    model: str, payload: dict[str, object]
) -> None:
    commands = importlib.import_module("proofline.application.commands")
    with pytest.raises(ValidationError):
        getattr(commands, model).model_validate(payload)


def test_case_patch_distinguishes_cleared_money_from_unset_fields() -> None:
    commands = importlib.import_module("proofline.application.commands")
    patch = commands.CasePatch(expected_case_version=1, money=None)
    assert patch.model_fields_set == {"expected_case_version", "money"}


def test_commands_preserve_literal_unicode_escape_text() -> None:
    commands = importlib.import_module("proofline.application.commands")
    command = commands.CaseCreate(
        title="Literal escape",
        user_text=r"\u0000",
        requested_fact_keys=[],
        context={r"\u0000": [r"\u0000"]},
    )
    assert command.user_text == r"\u0000"
    assert command.context == {r"\u0000": [r"\u0000"]}


@pytest.fixture
def api_client(postgres_engine: Engine) -> Iterator[TestClient]:
    from proofline.api.app import create_app
    from proofline.application.seed import seed_demo

    upgrade_database(postgres_engine)
    database = Database(postgres_engine, sessionmaker(postgres_engine, expire_on_commit=False))
    catalog = ReplayCatalog(Path(__file__).resolve().parents[2] / "fixtures")
    seed_demo(database, catalog)
    settings = Settings(
        database_url=os.environ["TEST_DATABASE_URL"],
        fixtures_dir=Path(__file__).resolve().parents[2] / "fixtures",
    )
    injected_pool = postgres_engine.pool
    with TestClient(create_app(settings, database=database, provider=catalog)) as client:
        yield client
    # Shutdown must leave the caller-owned database available.
    assert postgres_engine.pool is injected_pool
    with postgres_engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1


def assert_error(response: Response, status: int, code: str | None = None) -> dict:
    assert response.status_code == status
    error = response.json()
    assert set(error) == {"code", "message", "details", "request_id"}
    assert error["request_id"] == response.headers["X-Request-ID"]
    if code:
        assert error["code"] == code
    return error


@pytest.fixture
def error_client(api_client: TestClient) -> Iterator[TestClient]:
    # The real application is already inside api_client's lifespan.
    client = TestClient(api_client.app, raise_server_exceptions=False)
    try:
        yield client
    finally:
        client.close()


@pytest.mark.postgres
@pytest.mark.parametrize("context", [{"\ud800": {"invalid": None}}, {"nested": [{"\ud800": None}]}])
def test_http_surrogate_context_keys_are_rejected_before_storage(
    error_client: TestClient,
    context: dict[str, object],
) -> None:
    payload = {
        "title": "sensitive-case",
        "user_text": "text",
        "requested_fact_keys": [],
        "context": context,
    }
    response = error_client.post(
        "/api/v1/cases",
        content=json.dumps(payload),
        headers={"Content-Type": "application/json", "X-Request-ID": "surrogate-key-request"},
    )
    error = assert_error(response, 422, "VALIDATION_ERROR")
    assert error["request_id"] == "surrogate-key-request"
    assert "sensitive-case" not in response.text
    assert "\\ud800" not in response.text
    assert "\\ufffd" not in response.text


@pytest.mark.postgres
def test_http_unexpected_exception_has_safe_correlated_error(error_client: TestClient) -> None:
    app = error_client.app
    assert isinstance(app, FastAPI)

    @app.post("/api/v1/controlled-error")
    def controlled_error(payload: dict[str, str]) -> None:
        raise RuntimeError(f"private exception: {payload['sensitive']}")

    response = error_client.post(
        "/api/v1/controlled-error",
        json={"sensitive": "private-input"},
        headers={"X-Request-ID": "unexpected-error-request"},
    )
    error = assert_error(response, 500, "INTERNAL_ERROR")
    assert error["request_id"] == "unexpected-error-request"
    assert error["details"] == {}
    assert "private-input" not in response.text
    assert "private exception" not in response.text
    assert "RuntimeError" not in response.text


@pytest.mark.postgres
def test_http_invalid_surrogate_field_path_still_returns_safe_validation_error(
    error_client: TestClient,
) -> None:
    response = error_client.post(
        "/api/v1/cases",
        content=(
            r'{"title":"case","user_text":"text","requested_fact_keys":[],"context":'
            r'{"\ud800":1e999}}'
        ),
        headers={"Content-Type": "application/json"},
    )
    error = assert_error(response, 422, "VALIDATION_ERROR")
    assert error["details"]["errors"]
    assert "\\ud800" not in response.text


def replay(client: TestClient, case_id: str) -> dict:
    case = client.get(f"/api/v1/cases/{case_id}").json()
    options = client.get(f"/api/v1/cases/{case_id}/replay-options").json()
    headers = {"Idempotency-Key": f"replay-{case_id}-{case['version']}"}
    response = client.post(
        f"/api/v1/cases/{case_id}/runs",
        json={
            "expected_case_version": case["version"],
            "mode": "replay",
            "replay_id": options[0]["replay_id"],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "succeeded"
    repeated = client.post(
        f"/api/v1/cases/{case_id}/runs",
        json={
            "expected_case_version": case["version"],
            "mode": "replay",
            "replay_id": options[0]["replay_id"],
        },
        headers=headers,
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["id"] == response.json()["id"]
    return client.get(f"/api/v1/proposals/{response.json()['proposal_revision_id']}").json()


@pytest.mark.postgres
def test_v05_operator_must_use_the_operation_timestamp(api_client: TestClient) -> None:
    client = api_client
    original = replay(client, "V05")
    assert original["status"] == "needs_operator_review"
    notice = next(
        s for s in original["snapshot"]["catalog"] if "Уведомление отправлено клиенту:" in s["text"]
    )
    sent = "2026-10-05T15:05:00+03:00"
    body = json.loads(json.dumps(original["body"]))
    cancellation = body["timeline"][1]
    assert cancellation["event_type"] == "supplier_cancelled"
    cancellation["time"]["value"] = sent
    cancellation["evidence"] = [{"source_id": notice["source_id"], "fragments": [sent]}]

    def save(parent: dict, data: dict) -> dict:
        response = client.post(
            f"/api/v1/proposals/{parent['id']}/revisions",
            json={
                "expected_case_version": parent["case_version"],
                "body": data,
                "reason": "Сверка времени отмены",
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    def approve(proposal: dict) -> Response:
        return client.post(
            f"/api/v1/proposals/{proposal['id']}/decision",
            json={
                "expected_case_version": proposal["case_version"],
                "kind": "approve",
                "reason": "Проверено",
            },
            headers={"Idempotency-Key": proposal["id"]},
        )

    bad = save(original, body)
    assert bad["status"] == "blocked_for_approval"
    assert [(i["code"], i["path"]) for i in bad["blocking_issues"]] == [
        ("notification_time_used_as_cancellation", ["timeline", 1, "evidence"])
    ]
    assert_error(approve(bad), 409, "VALIDATION_BLOCKED")
    path = f"/api/v1/proposals/{bad['id']}"
    checked = client.post(
        path + "/validate", json={"expected_case_version": bad["case_version"]}
    ).json()
    assert checked["status"] == "blocked_for_approval"
    assert_error(approve(checked), 409, "VALIDATION_BLOCKED")
    fixed = save(checked, original["body"])
    assert not fixed["blocking_issues"] and not fixed["decision"]
    assert approve(fixed).status_code == 201
    assert client.get("/api/v1/cases/V05").json()["status"] == "approved"
    historical = client.get(path).json()
    assert historical["body"] == body and historical["decision"] is None


@pytest.mark.postgres
def test_v03_submitted_refund_needs_a_matching_bank_posting(api_client: TestClient) -> None:
    client = api_client
    case = "/api/v1/cases/V03"
    bank = case + "/sources/649b9972ad454b5e"
    first = client.patch(
        bank, json={"expected_case_version": client.get(case).json()["version"], "included": False}
    )
    assert first.is_success
    initial = replay(client, "V03")
    assert initial["body"]["facts"][0]["value"] == "refund_pending"
    assert initial["body"]["follow_up"]["requirements"] == ["bank_settlement_document"]

    def path(p: dict) -> str:
        return f"/api/v1/proposals/{p['id']}"

    def revise(parent: dict, body: dict) -> dict:
        response = client.post(
            path(parent) + "/revisions",
            json={
                "expected_case_version": parent["case_version"],
                "body": body,
                "reason": "Проверка выписки",
            },
        )
        assert response.status_code == 201
        return response.json()

    def approve(p: dict) -> Response:
        return client.post(
            path(p) + "/decision",
            json={
                "expected_case_version": p["case_version"],
                "kind": "approve",
                "reason": "Проверено",
            },
            headers={"Idempotency-Key": p["id"]},
        )

    body = json.loads(json.dumps(initial["body"]))
    body["facts"][0]["value"] = "refund_settled"
    bad = revise(initial, body)
    assert bad["status"] == "blocked_for_approval"
    assert bad["blocking_issues"][0]["code"] == "refund_settlement_link_missing"
    assert_error(approve(bad), 409, "VALIDATION_BLOCKED")
    body["timeline"][-1]["event_type"] = "refund_settled"
    forged = revise(bad, body)
    checked = client.post(
        path(forged) + "/validate", json={"expected_case_version": forged["case_version"]}
    ).json()
    assert {i["code"] for i in checked["blocking_issues"]} == {
        "refund_settlement_link_missing",
        "refund_event_evidence_missing",
    }
    assert_error(approve(checked), 409, "VALIDATION_BLOCKED")
    assert client.get(path(checked)).json()["decision"] is None
    fixed = revise(checked, initial["body"])
    decision = approve(fixed)
    assert decision.status_code == 201
    assert client.patch(
        bank,
        json={
            "expected_case_version": decision.json()["result_case_version"],
            "included": True,
        },
    ).is_success
    complete = replay(client, "V03")
    assert not client.get(path(fixed)).json()["decision_current"]
    assert complete["body"]["facts"][0]["value"] == "refund_settled"
    assert complete["body"]["timeline"][-1]["time"]["value"] == "2026-07-06T17:42:00+03:00"
    assert approve(complete).status_code == 201
    assert len(client.get(case + "/runs").json()) == 2


@pytest.mark.postgres
def test_v06_operator_cannot_approve_refund_on_released_hold(api_client: TestClient) -> None:
    client = api_client
    original = replay(client, "V06")
    assert original["status"] == "needs_operator_review"
    assert original["body"]["facts"][0]["value"] == "authorization_release"

    def revise(parent: dict, value: str) -> dict:
        body = json.loads(json.dumps(parent["body"]))
        body["facts"][0]["value"] = value
        response = client.post(
            f"/api/v1/proposals/{parent['id']}/revisions",
            json={
                "expected_case_version": parent["case_version"],
                "body": body,
                "reason": "Проверка результата по журналу",
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    def approve(proposal: dict) -> Response:
        return client.post(
            f"/api/v1/proposals/{proposal['id']}/decision",
            json={
                "expected_case_version": proposal["case_version"],
                "kind": "approve",
                "reason": "Сверено",
            },
            headers={"Idempotency-Key": proposal["id"]},
        )

    bad = revise(original, "refund_settled")
    assert bad["status"] == "blocked_for_approval"
    assert bad["blocking_issues"][0]["code"] == "release_not_refund"
    assert bad["blocking_issues"][0]["path"] == ["facts", 0, "value"]
    assert_error(approve(bad), 409, "VALIDATION_BLOCKED")
    assert client.get(f"/api/v1/proposals/{bad['id']}").json()["decision"] is None
    checked = client.post(
        f"/api/v1/proposals/{bad['id']}/validate",
        json={"expected_case_version": bad["case_version"]},
    ).json()
    assert checked["status"] == "blocked_for_approval"
    fixed = revise(checked, "authorization_release")
    assert fixed["status"] == "needs_operator_review" and not fixed["blocking_issues"]
    assert approve(fixed).status_code == 201
    assert client.get("/api/v1/cases/V06").json()["status"] == "approved"
    assert (
        client.get(f"/api/v1/proposals/{bad['id']}").json()["body"]["facts"][0]["value"]
        == "refund_settled"
    )
    assert approve(replay(client, "V03")).status_code == 201


@pytest.mark.postgres
def test_http_seed_replay_evidence_and_idempotent_operator_approval(api_client: TestClient) -> None:
    client = api_client
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/health").status_code == 200
    correlated = client.get("/api/v1/health", headers={"X-Request-ID": "request-123"})
    assert correlated.headers["X-Request-ID"] == "request-123"
    replaced = client.get("/api/v1/health", headers={"X-Request-ID": "unsafe/request"})
    assert str(UUID(replaced.headers["X-Request-ID"])) == replaced.headers["X-Request-ID"]
    assert client.get("/api/v1/ready").status_code == 200
    page = client.get("/api/v1/cases").json()
    assert page["total"] == 6
    assert {item["id"] for item in page["items"]} == {"V01", "V02", "V03", "V04", "V05", "V06"}
    proposal = replay(client, "V01")
    assert proposal["status"] == "needs_operator_review"
    assert proposal["latest_validation"]["resolved_spans"]
    span = proposal["latest_validation"]["resolved_spans"][0]
    version = client.get(
        f"/api/v1/cases/V01/sources/{span['source_id']}/versions/{span['source_version_id']}"
    ).json()
    assert version["text"][span["start_cp"] : span["end_cp"]] == span["fragment"]
    body = {
        "expected_case_version": proposal["case_version"],
        "kind": "approve",
        "reason": "Reviewed source evidence",
    }
    url = f"/api/v1/proposals/{proposal['id']}/decision"
    headers = {"Idempotency-Key": "approval-V01"}
    approved = client.post(url, json=body, headers=headers)
    assert approved.status_code == 201, approved.text
    assert approved.json()["actor"] == "demo_operator"
    repeated = client.post(url, json=body, headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["id"] == approved.json()["id"]
    conflict = client.post(url, json={**body, "reason": "Different reason"}, headers=headers)
    assert_error(conflict, 409, "IDEMPOTENCY_CONFLICT")
    assert client.get("/api/v1/cases/V01").json()["status"] == "approved"
    # Transport exposes neither command hashes nor idempotency storage.
    assert "request_hash" not in approved.text
    assert "idempotency_key" not in approved.text
    assert len(client.get("/api/v1/cases/V01/runs").json()) == 1
    assert (
        client.get(
            "/api/v1/runs/" + client.get("/api/v1/cases/V01/runs").json()[0]["id"]
        ).status_code
        == 200
    )


@pytest.mark.postgres
def test_http_v04_block_edit_validate_and_approve(api_client: TestClient) -> None:
    client = api_client
    proposal = replay(client, "V04")
    assert proposal["status"] == "blocked_for_approval"
    blocked = client.post(
        f"/api/v1/proposals/{proposal['id']}/decision",
        json={
            "expected_case_version": proposal["case_version"],
            "kind": "approve",
            "reason": "Check blocked guard",
        },
        headers={"Idempotency-Key": "blocked-approval"},
    )
    assert_error(blocked, 409, "VALIDATION_BLOCKED")
    body = proposal["body"]
    body["timeline"] = [
        event for event in body["timeline"] if event["event_type"] != "alternative_accepted"
    ]
    body["follow_up"]["action"] = "ask_user"
    body["follow_up"]["locator"] = None
    revision = client.post(
        f"/api/v1/proposals/{proposal['id']}/revisions",
        json={
            "expected_case_version": proposal["case_version"],
            "body": body,
            "reason": "Remove unsupported acceptance and request missing hotel confirmation",
        },
    )
    assert revision.status_code == 201, revision.text
    child = revision.json()
    assert child["origin"] == "operator"
    assert child["parent_revision_id"] == proposal["id"]
    assert child["status"] == "needs_operator_review", child["blocking_issues"]
    validated = client.post(
        f"/api/v1/proposals/{child['id']}/validate",
        json={"expected_case_version": child["case_version"]},
    )
    assert validated.status_code == 200, validated.text
    child = validated.json()
    assert child["latest_validation"]["id"] != revision.json()["latest_validation"]["id"]
    assert {check["id"] for check in child["validations"]} >= {
        child["latest_validation"]["id"],
        revision.json()["latest_validation"]["id"],
    }
    approved = client.post(
        f"/api/v1/proposals/{child['id']}/decision",
        json={
            "expected_case_version": child["case_version"],
            "kind": "approve",
            "reason": "Reviewed corrected conditional result",
        },
        headers={"Idempotency-Key": "corrected-approval"},
    )
    assert approved.status_code == 201, approved.text
    historical = client.get(f"/api/v1/proposals/{child['id']}").json()
    assert historical["decision_current"] is True
    assert approved.json()["validation_check_id"] in {
        check["id"] for check in historical["validations"]
    }
    edited = client.patch(
        "/api/v1/cases/V04",
        json={
            "expected_case_version": approved.json()["result_case_version"],
            "context": {"operator_note": "New reference context"},
        },
    )
    assert edited.status_code == 200, edited.text
    historical = client.get(f"/api/v1/proposals/{child['id']}").json()
    assert historical["stale"] is True
    assert historical["decision_current"] is False
    assert historical["decision"]["id"] == approved.json()["id"]
    assert (
        client.get(f"/api/v1/proposals/{proposal['id']}").json()["body"]["timeline"][-1][
            "event_type"
        ]
        == "alternative_accepted"
    )
    assert len(client.get("/api/v1/cases/V04/proposals").json()) == 2


@pytest.mark.postgres
def test_http_missing_evidence_uses_explicit_compatible_ablation(api_client: TestClient) -> None:
    client = api_client
    case = client.get("/api/v1/cases/V01").json()
    removed = client.patch(
        "/api/v1/cases/V01/sources/f9a88d5b726a4d4b",
        json={"expected_case_version": case["version"], "included": False},
    )
    assert removed.status_code == 200, removed.text
    options = client.get("/api/v1/cases/V01/replay-options").json()
    assert [option["replay_id"] for option in options] == ["v3-ablation-V01"]
    proposal = replay(client, "V01")
    assert proposal["body"]["readiness"] == "request_evidence"
    assert proposal["decision"] is None
    snapshot_source = next(
        source
        for source in proposal["snapshot"]["catalog"]
        if source["source_id"] == "f9a88d5b726a4d4b"
    )
    assert snapshot_source["included"] is False
    assert snapshot_source["text"] is None
    assert snapshot_source["version_id"] is None

    # A transport receipt proves only that a message arrived.
    proposal["body"]["facts"][0]["value"] = "confirmed"
    edited = client.post(
        f"/api/v1/proposals/{proposal['id']}/revisions",
        json={
            "expected_case_version": proposal["case_version"],
            "reason": "Только журнал",
            "body": proposal["body"],
        },
    ).json()
    assert edited["status"] == "blocked_for_approval"
    assert edited["blocking_issues"][0]["code"] == "departure_consent_missing"


@pytest.mark.postgres
def test_ambiguous_departure_reply_is_blocked_then_clarified(api_client: TestClient) -> None:
    client = api_client
    case = "/api/v1/cases/V01"
    original = client.get(case).json()
    assert client.patch(
        case + "/sources/f9a88d5b726a4d4b",
        json={
            "expected_case_version": original["version"],
            "included": False,
        },
    ).is_success
    start = replay(client, "V01")
    root = f"/api/v1/proposals/{start['id']}"

    def add(version: int, reply: str, sent: str, received: str) -> dict:
        updated = client.post(
            case + "/sources",
            json={
                "expected_case_version": version,
                "kind": "document",
                "title": "Письмо клиента",
                "locator": f"mail:{version}",
                "text": f"Date: 2026-08-14T{sent}:00+03:00\n"
                f"Received by supplier: 2026-08-14T{received}:00+03:00\n"
                "In-Reply-To: предложение выезда в 18:20 вместо 16:00\n" + reply,
            },
        ).json()
        source = updated["sources"][-1]
        return {
            "source_id": source["source_id"],
            "source_version_id": source["current_version_id"],
            "expected_case_version": updated["version"],
            "assessment": "confirmed",
            "reason": "Проверяю ответ",
        }

    first = add(
        start["case_version"],
        "Вроде подходит, уточню у семьи. Пока не оформляйте.",
        "09:34",
        "09:36",
    )
    path = root + "/departure-replies"
    assert client.get(root).json()["departure_reply_source_ids"] == [first["source_id"]]
    for bad, status in [
        ({"source_id": "b8821b7c6a2d432a"}, 409),
        ({"source_version_id": "old"}, 422),
        ({"assessment": "maybe"}, 422),
        ({"body": start["body"]}, 422),
    ]:
        assert_error(client.post(path, json={**first, **bad}), status)
    review = client.post(path, json=first).json()
    assert_error(client.post(path, json=first), 409, "CASE_VERSION_CONFLICT")
    assert review["status"] == "blocked_for_approval"
    assert {issue["code"] for issue in review["blocking_issues"]} == {
        "departure_consent_missing",
        "departure_event_unsupported",
    }
    attempt = f"/api/v1/proposals/{review['id']}"
    assert_error(
        client.post(
            attempt + "/decision",
            json={
                "expected_case_version": review["case_version"],
                "kind": "approve",
                "reason": "Вроде подходит",
            },
            headers={"Idempotency-Key": "blocked-reply"},
        ),
        409,
        "VALIDATION_BLOCKED",
    )
    assert client.get(attempt).json()["decision"] is None
    body = review["body"]
    body["facts"][0]["value"] = "unconfirmed"
    body["timeline"] = [
        event for event in body["timeline"] if event["event_type"] != "alternative_accepted"
    ]
    body["readiness"] = "request_evidence"
    body["follow_up"] = {
        "action": "ask_user",
        "locator": None,
        "requirements": ["original_acceptance_reply"],
    }
    pending = client.post(
        attempt + "/revisions",
        json={
            "expected_case_version": review["case_version"],
            "body": body,
            "reason": "Нужен прямой ответ",
        },
    ).json()
    assert not pending["blocking_issues"]
    pending_url = f"/api/v1/proposals/{pending['id']}"
    ask = client.post(
        pending_url + "/decision",
        json={
            "expected_case_version": pending["case_version"],
            "kind": "approve",
            "reason": "Запрос уточнения",
        },
        headers={"Idempotency-Key": "ask"},
    ).json()
    second = add(
        ask["result_case_version"], "Согласен на выезд в 18:20. Оформляйте.", "09:52", "09:53"
    )
    assert_error(client.post(path, json=second), 409, "PROPOSAL_NOT_ACTIVE")
    confirmed = client.post(pending_url + "/departure-replies", json=second).json()
    assert confirmed["status"] == "needs_operator_review", confirmed["blocking_issues"]
    assert confirmed["decision"] is None and not client.get(pending_url).json()["decision_current"]
    assert confirmed["body"]["follow_up"]["action"] == "none"
    accepted = [
        e for e in confirmed["body"]["timeline"] if e["event_type"] == "alternative_accepted"
    ]
    assert len(accepted) == 1 and accepted[0]["time"]["value"] == "2026-08-14T09:53:00+03:00"
    assert accepted[0]["evidence"][0]["source_id"] == second["source_id"]
    assert len(confirmed["body"]["timeline"]) == 6
    assert (
        client.post(
            f"/api/v1/proposals/{confirmed['id']}/decision",
            json={
                "expected_case_version": confirmed["case_version"],
                "kind": "approve",
                "reason": "Явное согласие",
            },
            headers={"Idempotency-Key": "final"},
        ).status_code
        == 201
    )
    assert len(client.get(case + "/runs").json()) == 1


@pytest.mark.postgres
@pytest.mark.parametrize("first", ["original", "receipt", "together"])
def test_withdrawal_continues_on_bound_documents_without_another_run(
    api_client: TestClient, first: str
) -> None:
    client = api_client
    case = "/api/v1/cases/V02"
    recorded = replay(client, "V02")
    assert recorded["status"] == "blocked_for_approval"
    assert [issue["code"] for issue in recorded["blocking_issues"]] == ["support_form_send_missing"]
    parent = f"/api/v1/proposals/{recorded['id']}"
    blocked = client.post(
        parent + "/decision",
        json={
            "expected_case_version": recorded["case_version"],
            "kind": "approve",
            "reason": "Запрос",
        },
        headers={"Idempotency-Key": "missing-form-send"},
    )
    assert_error(blocked, 409, "VALIDATION_BLOCKED")
    fix = recorded["form_submission"]
    assert fix["index"] == 1
    assert fix["received_at"] == "2026-09-18T12:10:00+03:00"
    event = fix["event"]
    assert event["event_type"] == "customer_replied"
    assert event["time"] == {"value": "2026-09-18T12:09:55+03:00", "role": "sent"}
    assert event["evidence"] == [
        {
            "source_id": "5c3fe2fc12a3430e",
            "fragments": ["Отправлено клиентом через форму: 2026-09-18T12:09:55+03:00"],
        }
    ]
    body = recorded["body"]
    timeline = list(body["timeline"])
    timeline.insert(fix["index"], event)
    edited = {**body, "timeline": timeline}
    response = client.post(
        parent + "/revisions",
        json={
            "expected_case_version": recorded["case_version"],
            "body": edited,
            "reason": "Сверены обе отметки формы",
        },
    )
    assert response.status_code == 201, response.text
    initial = response.json()
    assert initial["body"] == edited
    assert initial["snapshot"] == recorded["snapshot"]
    assert initial["decision"] is None and not initial["blocking_issues"]
    assert initial["form_submission"] is None
    assert client.get(parent).json()["body"] == body
    assert client.get(parent).json()["form_submission"] is None
    root = f"/api/v1/proposals/{initial['id']}"
    initial_body = initial["body"]
    decision = client.post(
        root + "/decision",
        json={
            "expected_case_version": initial["case_version"],
            "kind": "approve",
            "reason": "Запрос",
        },
        headers={"Idempotency-Key": "request"},
    ).json()
    version = decision["result_case_version"]

    def add(title: str, text: str) -> dict:
        nonlocal version
        data = client.post(
            case + "/sources",
            json={
                "expected_case_version": version,
                "kind": "document",
                "title": title,
                "locator": "mail:" + title,
                "text": text,
            },
        ).json()
        version = data["version"]
        source = data["sources"][-1]
        return {"source_id": source["source_id"], "source_version_id": source["current_version_id"]}

    original = "Message-ID: <A>\nDate: 2026-09-18T09:05:00+03:00\nОтказываюсь от поездки."
    # 07:21 UTC is later than 10:20 Moscow time, even if the letter was sent earlier.
    received = "2026-09-18T07:21:00Z" if first == "receipt" else "2026-09-18T09:07:00+03:00"
    receipt = f"Message-ID: <A>\nПолучено поставщиком: {received}"
    path = root + "/withdrawal-evidence"
    request = {"verified": True, "reason": "Проверено по оригиналу и журналу"}
    pieces = {"original": original, "receipt": receipt}
    if first != "together":
        ref = add(first, pieces.pop(first))
        payload = {**request, first: ref, "expected_case_version": version}
        assert client.get(root).json()["withdrawal_source_ids"] == [ref["source_id"]]
        for bad in [
            {"verified": False},
            {first: {**ref, "source_version_id": "wrong"}},
            {"receipt" if first == "original" else "original": ref},
        ]:
            assert_error(client.post(path, json={**payload, **bad}), 422)
        partial = client.post(path, json=payload).json()
        assert partial["body"]["facts"][0]["value"] == "unconfirmed"
        assert partial["body"]["follow_up"]["requirements"] == [
            "delivery_receipt" if first == "original" else "original_customer_message"
        ]
        assert not any(
            e["event_type"] == "customer_withdrawal" for e in partial["body"]["timeline"]
        )
        assert not partial["blocking_issues"]
        version = partial["case_version"]
        parent = f"/api/v1/proposals/{partial['id']}"
        path = parent + "/withdrawal-evidence"
        partial["body"]["facts"][0]["value"] = "before_supplier_cancel"
        assert_error(
            client.post(
                parent + "/revisions",
                json={
                    "body": partial["body"],
                    "reason": "Вручную",
                    "expected_case_version": version,
                },
            ),
            422,
            "WITHDRAWAL_PROOF_CONFLICT",
        )
    refs = {role: add(role, text) for role, text in pieces.items()}
    payload = {**request, **refs, "expected_case_version": version}
    assert_error(client.post(path, json={**payload, "expected_case_version": version - 1}), 409)
    result = client.post(path, json=payload)
    assert result.status_code == 201, result.text
    review = result.json()
    assert review["decision"] is None and review["status"] == "needs_operator_review"
    assert not review["blocking_issues"] and review["analysis_run_id"] is None
    body = review["body"]
    assert body["follow_up"] == {"action": "none", "locator": None, "requirements": []}
    assert body["readiness"] == "human_review"
    assert body["facts"][0]["value"] == (
        "after_supplier_cancel" if first == "receipt" else "before_supplier_cancel"
    )
    event = next(e for e in body["timeline"] if e["event_type"] == "customer_withdrawal")
    assert event["time"] == {"role": "received", "value": received}
    assert len(event["evidence"]) == 2
    assert all(e in body["timeline"] for e in initial_body["timeline"])
    assert any(e["time"]["value"] == "2026-09-18T12:09:55+03:00" for e in body["timeline"])
    assert client.get(root).json()["body"] == initial_body
    assert client.get(root).json()["decision"]["id"] == decision["id"]
    assert not client.get(root).json()["decision_current"]
    assert len(client.get(case + "/runs").json()) == 1
    assert (
        client.post(
            f"/api/v1/proposals/{review['id']}/decision",
            json={
                "kind": "approve",
                "expected_case_version": review["case_version"],
                "reason": "Сверено",
            },
            headers={"Idempotency-Key": "proof"},
        ).status_code
        == 201
    )


@pytest.mark.postgres
def test_withdrawal_checks_identity_time_and_source_scope_before_saving(
    api_client: TestClient,
) -> None:
    client = api_client
    proposal = replay(client, "V02")
    root = f"/api/v1/proposals/{proposal['id']}"
    case = "/api/v1/cases/V02"
    version = proposal["case_version"]
    path = root + "/withdrawal-evidence"

    def add(text: str) -> dict:
        nonlocal version
        data = client.post(
            case + "/sources",
            json={
                "expected_case_version": version,
                "kind": "document",
                "title": "Письмо",
                "locator": f"mail:{version}",
                "text": text,
            },
        ).json()
        version = data["version"]
        source = data["sources"][-1]
        return {"source_id": source["source_id"], "source_version_id": source["current_version_id"]}

    def submit(letter: dict, receipt: dict | None) -> Response:
        return client.post(
            path,
            json={
                "expected_case_version": version,
                "original": letter,
                "receipt": receipt,
                "verified": True,
                "reason": "Сверено с бронью",
            },
        )

    original = "Message-ID: A\nDate: 2026-09-18T09:05:00+03:00\nОтказываюсь от поездки."
    accepted = "Received by supplier: 2026-09-18T10:20:00+03:00"
    letter = add(original)
    for receipt_text, error in [
        ("Message-ID: B\n" + accepted, "WITHDRAWAL_MESSAGE_MISMATCH"),
        (accepted, "WITHDRAWAL_MESSAGE_MISMATCH"),
        (
            "Message-ID: A\nReceived by supplier: 2026-09-18T09:04:59+03:00",
            "WITHDRAWAL_DATE_CONFLICT",
        ),
        ("Message-ID: A\nReceived by supplier: 2026-09-18T09:10:00", "INVALID_DELIVERY_RECEIPT"),
        ("Message-ID: A\n" + accepted + "\n" + accepted, "INVALID_DELIVERY_RECEIPT"),
        ("Message-ID: A\nОтправлено: 2026-09-18T09:07:00+03:00", "INVALID_DELIVERY_RECEIPT"),
    ]:
        assert_error(submit(letter, add(receipt_text)), 422, error)
    assert len(client.get(case + "/proposals").json()) == 1
    combined = add(original + "\n" + accepted)
    result = submit(combined, combined)
    assert result.status_code == 201
    review = result.json()
    assert review["body"]["facts"][0]["value"] == "unconfirmed"
    assert review["body"]["readiness"] == "human_review"
    assert review["body"]["follow_up"]["requirements"] == []
    assert review["blocking_issues"] == []
    assert review["withdrawal_source_ids"] == []


@pytest.mark.postgres
def test_withdrawal_does_not_rebind_changed_earlier_materials(api_client: TestClient) -> None:
    client = api_client
    proposal = replay(client, "V02")
    root = f"/api/v1/proposals/{proposal['id']}"
    case = "/api/v1/cases/V02"
    data = client.post(
        case + "/sources",
        json={
            "expected_case_version": proposal["case_version"],
            "kind": "document",
            "title": "Оригинал",
            "locator": "mail:1",
            "text": "Date: 2026-09-18T09:05:00+03:00\nОтказываюсь от поездки.",
        },
    ).json()
    source = data["sources"][-1]
    original = {"source_id": source["source_id"], "source_version_id": source["current_version_id"]}
    earlier = data["sources"][0]
    updated = client.patch(
        case + "/sources/" + earlier["source_id"],
        json={
            "expected_case_version": data["version"],
            "included": False,
        },
    ).json()
    assert client.get(root).json()["withdrawal_source_ids"] == []
    assert_error(
        client.post(
            root + "/withdrawal-evidence",
            json={
                "expected_case_version": updated["version"],
                "original": original,
                "verified": True,
                "reason": "Сверено",
            },
        ),
        409,
        "REPLY_NOT_APPLICABLE",
    )


@pytest.mark.postgres
@pytest.mark.parametrize("split", [False, True])
def test_hotel_reply_starts_a_review_on_new_sources_without_rewriting_history(
    api_client: TestClient,
    split: bool,
) -> None:
    client = api_client
    case = "/api/v1/cases/V04"
    original = replay(client, "V04")
    body = original["body"]
    body["timeline"] = [e for e in body["timeline"] if e["event_type"] != "alternative_accepted"]
    body["follow_up"].update(action="ask_user", locator=None)
    edited = client.post(
        f"/api/v1/proposals/{original['id']}/revisions",
        json={"expected_case_version": original["case_version"], "body": body, "reason": "Условия"},
    ).json()
    parent = f"/api/v1/proposals/{edited['id']}"
    first_decision = client.post(
        parent + "/decision",
        json={
            "expected_case_version": edited["case_version"],
            "kind": "approve",
            "reason": "Запрос",
        },
        headers={"Idempotency-Key": "request"},
    ).json()
    assert not client.get(parent).json()["room_consent_valid"]
    assert_error(
        client.post(
            parent + "/relocation",
            json={"expected_case_version": first_decision["result_case_version"]},
            headers={"Idempotency-Key": "missing-reply"},
        ),
        409,
        "RELOCATION_NOT_READY",
    )
    room = "Номер № 214" if split else "Предложенный номер"
    letter = f"{room} тихий. Окна этого номера выходят во двор."
    updated = client.post(
        case + "/sources",
        json={
            "expected_case_version": first_decision["result_case_version"],
            "kind": "document",
            "title": "Письмо отеля",
            "locator": "mail:1",
            "text": "📩 " + letter,
        },
    ).json()
    source = updated["sources"][-1]
    request = {
        "expected_case_version": updated["version"],
        "source_id": source["source_id"],
        "source_version_id": source["current_version_id"],
        "fragment": letter,
        "confirmed": ["quiet_room", "courtyard_windows"],
        "reason": "Отель подтвердил оба условия для выбранного номера",
    }
    assert client.get(case + "/replay-options").json() == []
    assert client.get(parent).json()["hotel_reply_source_ids"] == [source["source_id"]]
    assert_error(
        client.post(
            parent + "/revisions",
            json={
                "body": body,
                "expected_case_version": updated["version"],
                "reason": "Правка",
            },
        ),
        409,
        "PROPOSAL_STALE",
    )
    path = parent + "/hotel-replies"
    for bad in [
        {"source_version_id": "unrelated"},
        {"source_id": "unknown"},
        {"fragment": "Выдумка"},
        {"confirmed": []},
        {"confirmed": ["quiet_room", "quiet_room"]},
        {"body": body},
        {
            "source_id": updated["sources"][0]["source_id"],
            "source_version_id": updated["sources"][0]["current_version_id"],
        },
    ]:
        assert_error(client.post(path, json={**request, **bad}), 422)
    assert_error(
        client.post(f"/api/v1/proposals/{original['id']}/hotel-replies", json=request),
        409,
        "PROPOSAL_NOT_ACTIVE",
    )
    assert len(client.get(case + "/proposals").json()) == 2
    if split:
        partial = client.post(
            path,
            json={
                **request,
                "confirmed": ["quiet_room"],
                "room_number": "214",
                "fragment": "Номер № 214 тихий.",
                "reason": "Проверена только тишина",
            },
        )
        assert partial.status_code == 201
        interim = partial.json()
        assert interim["body"]["readiness"] == "request_evidence"
        assert interim["body"]["follow_up"] == {
            "action": "ask_user",
            "requirements": ["courtyard_windows"],
            "locator": None,
        }
        assert interim["decision"] is None
        assert interim["confirmed_room_conditions"] == ["quiet_room"]
        assert not interim["room_consent_valid"]
        second = client.post(
            case + "/sources",
            json={
                "expected_case_version": interim["case_version"],
                "kind": "document",
                "title": "Письмо об окнах",
                "locator": "mail:2",
                "text": "📩 " + letter,
            },
        ).json()
        source = second["sources"][-1]
        path = f"/api/v1/proposals/{interim['id']}/hotel-replies"
        request.update(
            expected_case_version=second["version"],
            source_id=source["source_id"],
            source_version_id=source["current_version_id"],
            room_number="214",
            same_offer=True,
        )
        assert_error(client.post(path, json=request), 422, "CONDITION_NOT_REQUESTED")
        request["confirmed"] = ["courtyard_windows"]
    saved = client.post(path, json=request)
    assert saved.status_code == 201, saved.text
    child = saved.json()
    assert child["parent_revision_id"] == (interim["id"] if split else edited["id"])
    assert child["origin"] == "operator" and child["analysis_run_id"] is None
    assert child["status"] == "needs_operator_review" and child["decision"] is None
    assert child["content_revision"] == (second if split else updated)["content_revision"]
    assert child["input_digest"] != edited["input_digest"]
    assert child["body"]["facts"][0]["value"] == "conditional"
    assert child["body"]["timeline"] == body["timeline"]
    assert child["body"]["readiness"] == "human_review"
    assert child["body"]["follow_up"] == {"action": "none", "locator": None, "requirements": []}
    assert child["room_consent_valid"]
    assert child["room_number"] == ("214" if split else None)
    assert set(child["confirmed_room_conditions"]) == {"quiet_room", "courtyard_windows"}
    transfer_url = f"/api/v1/proposals/{child['id']}/relocation"
    headers = {"Idempotency-Key": "send-to-relocation"}
    assert_error(
        client.post(
            transfer_url, json={"expected_case_version": child["case_version"]}, headers=headers
        ),
        409,
        "RELOCATION_NOT_READY",
    )
    spans = child["latest_validation"]["resolved_spans"]
    (proof,) = [s for s in spans if s["source_id"] == source["source_id"]]
    assert proof["source_version_id"] == source["current_version_id"]
    assert proof["start_cp"] == 2 and proof["fragment"] == letter
    assert_error(client.post(path, json=request), 409, "CASE_VERSION_CONFLICT")
    review = client.post(
        f"/api/v1/proposals/{child['id']}/decision",
        headers={"Idempotency-Key": "received"},
        json={
            "expected_case_version": child["case_version"],
            "kind": "approve",
            "reason": "Сверено",
        },
    )
    assert review.status_code == 201
    old = client.get(parent).json()
    assert old["decision"] == first_decision and not old["decision_current"]
    assert old["snapshot"] == edited["snapshot"] and old["body"] == edited["body"]
    assert client.get(case).json()["status"] == "approved"
    assert len(client.get(case + "/runs").json()) == 1
    check_relocation(client, child, review.json()["result_case_version"], parent, split)


def check_relocation(
    client: TestClient, child: dict, version: int, parent: str, split: bool
) -> None:
    case = "/api/v1/cases/V04"
    transfer_url = f"/api/v1/proposals/{child['id']}/relocation"
    headers = {"Idempotency-Key": "send-to-relocation"}
    queue = "/api/v1/cases?relocation_only=true"
    assert client.get(queue).json()["total"] == 0
    assert_error(
        client.post(transfer_url, json={"expected_case_version": version - 1}, headers=headers),
        409,
        "CASE_VERSION_CONFLICT",
    )
    transfer = {"expected_case_version": version}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            pool.submit(client.post, transfer_url, json=transfer, headers=headers) for _ in range(2)
        ]
        repeated, sent = sorted(
            (r.result(timeout=30) for r in results), key=lambda r: r.status_code
        )
    assert (repeated.status_code, sent.status_code) == (200, 201)
    receipt = sent.json()
    assert receipt["proposal_revision_id"] == child["id"]
    assert receipt["actor"] == "demo_operator"
    assert receipt["result_case_version"] == version + 1
    assert repeated.json() == receipt
    assert_error(
        client.post(parent + "/relocation", json=transfer, headers=headers),
        409,
        "IDEMPOTENCY_CONFLICT",
    )
    assert_error(
        client.post(
            transfer_url,
            json={"expected_case_version": version + 1},
            headers={"Idempotency-Key": "another-key"},
        ),
        409,
        "ALREADY_TRANSFERRED",
    )
    (item,) = client.get(queue).json()["items"]
    assert item["id"] == "V04" and item["status"] == "approved"
    assert item["relocation"] == client.get(case).json()["relocation"] == receipt
    assert client.get(f"/api/v1/proposals/{child['id']}").json()["decision_current"]
    if split:
        check_executor_workflow(client, item, queue)
        return
    changed = client.patch(
        case, json={"expected_case_version": version + 1, "user_text": "Новое обращение"}
    )
    assert changed.json()["status"] == "stale"
    assert_error(
        client.post(
            case + "/relocation/steps",
            headers={"Idempotency-Key": "obsolete"},
            json={"action": "claim", "expected_case_version": changed.json()["version"]},
        ),
        409,
        "PROPOSAL_STALE",
    )
    assert not client.get(f"/api/v1/proposals/{child['id']}").json()["room_consent_valid"]
    assert client.get(queue).json()["items"][0]["relocation"] == receipt


def check_executor_workflow(client: TestClient, item: dict, queue: str) -> None:
    case = "/api/v1/cases/" + item["id"]
    url = case + "/relocation/steps"
    version = item["version"]

    def post(action: str, key: str, at: int, **fields: object) -> Response:
        return client.post(
            url,
            headers={"Idempotency-Key": key},
            json={"action": action, "expected_case_version": at, **fields},
        )

    assert item["relocation_history"] == []
    assert_error(post("close", "early", version), 409, "INVALID_RELOCATION_STEP")
    assert_error(post("claim", "fake", version, actor="someone"), 422)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(post, "claim", key, version) for key in ("first", "second")]
        won, lost = sorted((a.result(timeout=30) for a in attempts), key=lambda r: r.status_code)
    assert won.status_code == 201 and won.json()["actor"] == "demo_executor"
    assert_error(lost, 409, "CASE_VERSION_CONFLICT")
    assert_error(post("claim", "again", version + 1), 409, "INVALID_RELOCATION_STEP")
    assert_error(post("arrange", "missing", version + 1, destination=" "), 422)
    assert_error(
        post(
            "arrange",
            "unchecked",
            version + 1,
            destination="Соседний корпус",
            conditions_verified=False,
        ),
        422,
        "ROOM_CHECK_REQUIRED",
    )
    assert_error(
        post("arrange", "other", version + 1, destination="Номер № 218", conditions_verified=True),
        422,
        "ROOM_NUMBER_MISMATCH",
    )
    arranged = post(
        "arrange", "booking", version + 1, destination="Номер № 214", conditions_verified=True
    )
    assert arranged.status_code == 201 and arranged.json()["reference"]
    assert_error(
        post(
            "arrange", "booking", version + 1, destination="Другой корпус", conditions_verified=True
        ),
        409,
        "IDEMPOTENCY_CONFLICT",
    )
    assert_error(post("close", "too-soon", version + 2), 409, "INVALID_RELOCATION_STEP")
    pending = post("record", "problem", version + 2, outcome="needs_attention", note="Нужна сверка")
    assert pending.status_code == 201
    assert_error(post("close", "problem-close", version + 3), 409, "INVALID_RELOCATION_STEP")
    assert_error(post("record", "invalid", version + 3, outcome="completed", note=" "), 422)
    result = post(
        "record", "done", version + 3, outcome="completed", note="Размещение подтверждено"
    )
    assert result.status_code == 201
    assert client.get(queue).json()["items"][0]["relocation_history"][-1] == result.json()
    closed = post("close", "close", version + 4)
    assert closed.status_code == 201
    assert post("close", "close", version + 4).json() == closed.json()
    assert (
        post(
            "arrange",
            "booking",
            version + 1,
            destination="Номер № 214",
            conditions_verified=True,
        ).json()
        == arranged.json()
    )
    detail = client.get(case).json()
    assert detail["status"] == "closed" and detail["version"] == version + 5
    assert detail["relocation"] == item["relocation"]
    assert detail["relocation_history"] == [
        won.json(),
        arranged.json(),
        pending.json(),
        result.json(),
        closed.json(),
    ]
    assert client.get(queue).json()["total"] == 0
    assert client.get(queue + "&status=closed").json()["items"][0]["id"] == item["id"]
    assert_error(post("claim", "reopen", version + 5), 409, "CASE_CLOSED")
    assert_error(
        client.patch(case, json={"expected_case_version": version + 5, "title": "Test"}),
        409,
        "CASE_CLOSED",
    )


@pytest.mark.postgres
def test_replacement_room_reopens_conditions_and_preserves_history(api_client: TestClient) -> None:
    client = api_client
    original = replay(client, "V04")
    body = original["body"]
    body["timeline"] = [e for e in body["timeline"] if e["event_type"] != "alternative_accepted"]
    body["follow_up"].update(action="ask_user", locator=None)
    edited = client.post(
        f"/api/v1/proposals/{original['id']}/revisions",
        json={"expected_case_version": original["case_version"], "body": body, "reason": "Условия"},
    ).json()

    def letter(parent: dict, number: str, message: str, condition: str) -> tuple[str, dict]:
        updated = client.post(
            "/api/v1/cases/V04/sources",
            json={
                "expected_case_version": parent["case_version"],
                "kind": "document",
                "title": f"Отель № {number}",
                "locator": "mail:" + parent["id"],
                "text": message,
            },
        ).json()
        source = updated["sources"][-1]
        return f"/api/v1/proposals/{parent['id']}/hotel-replies", {
            "expected_case_version": updated["version"],
            "source_id": source["source_id"],
            "source_version_id": source["current_version_id"],
            "fragment": message,
            "confirmed": [condition],
            "room_number": number,
            "reason": "Сверено с письмом",
        }

    path, first = letter(edited, "214", "Номер № 214 тихий.", "quiet_room")
    room214 = client.post(path, json=first).json()
    assert room214["confirmed_room_conditions"] == ["quiet_room"]
    message = "№ 214 занят. Окна № 218 выходят во двор. Тишина пока не подтверждена."
    path, replacement = letter(room214, "218", message, "courtyard_windows")
    assert_error(client.post(path, json=replacement), 422, "ROOM_NUMBER_MISMATCH")
    replacement["fragment"] = "Окна № 218 выходят во двор."
    for bad in [
        {"same_offer": True},
        {"same_offer": True, "room_number": "214"},
        {"room_number": None},
        {"room_number": "21"},
    ]:
        assert_error(client.post(path, json={**replacement, **bad}), 422, "ROOM_NUMBER_MISMATCH")
    changed = client.post(path, json=replacement)
    assert changed.status_code == 201, changed.text
    url = f"/api/v1/proposals/{changed.json()['id']}"
    room218 = client.get(url).json()
    assert room218["room_number"] == "218"
    assert not room218["room_consent_valid"]
    assert room218["confirmed_room_conditions"] == ["courtyard_windows"]
    assert room218["body"]["follow_up"]["requirements"] == ["quiet_room"]
    assert room218["body"]["readiness"] == "request_evidence"
    assert first["source_id"] not in [
        e["source_id"] for e in room218["body"]["facts"][0]["evidence"]
    ]
    assert client.get(f"/api/v1/proposals/{room214['id']}").json()["body"] == room214["body"]
    decision = client.post(
        url + "/decision",
        json={
            "expected_case_version": room218["case_version"],
            "kind": "approve",
            "reason": "Запрос",
        },
        headers={"Idempotency-Key": "missing-quiet"},
    ).json()
    room218["case_version"] = decision["result_case_version"]
    assert_error(
        client.post(
            url + "/relocation",
            json={"expected_case_version": room218["case_version"]},
            headers={"Idempotency-Key": "try-transfer"},
        ),
        409,
        "RELOCATION_NOT_READY",
    )
    path, final = letter(room218, "218", "Номер 218 тихий.", "quiet_room")
    completed = client.post(path, json={**final, "same_offer": True}).json()
    assert completed["room_consent_valid"] and completed["decision"] is None
    assert completed["room_number"] == "218"
    path, another = letter(completed, "221", "Номер 221 тихий.", "quiet_room")
    reset = client.post(path, json=another).json()
    assert reset["confirmed_room_conditions"] == ["quiet_room"]
    assert reset["body"]["follow_up"]["requirements"] == ["courtyard_windows"]
    assert not reset["room_consent_valid"]


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("prior", "step"),
    [
        ([], "consult_guest"),
        (["quiet_room"], "find_alternative"),
        (["quiet_room", "courtyard_windows"], "consult_guest"),
    ],
)
def test_hotel_unavailable_requires_review_and_prevents_relocation(
    api_client: TestClient, prior: list[str], step: str
) -> None:
    client = api_client
    case = "/api/v1/cases/V04"
    original = replay(client, "V04")
    body = original["body"]
    body["timeline"] = [e for e in body["timeline"] if e["event_type"] != "alternative_accepted"]
    body["follow_up"].update(action="ask_user", locator=None)
    review = client.post(
        f"/api/v1/proposals/{original['id']}/revisions",
        json={"expected_case_version": original["case_version"], "body": body, "reason": "Условия"},
    ).json()

    def letter(parent: dict, message: str) -> tuple[str, dict]:
        updated = client.post(
            case + "/sources",
            json={
                "expected_case_version": parent["case_version"],
                "kind": "document",
                "title": "Отель",
                "locator": "mail:" + parent["id"],
                "text": "Ответ отеля. " + message,
            },
        ).json()
        source = updated["sources"][-1]
        return f"/api/v1/proposals/{parent['id']}/hotel-replies", {
            "expected_case_version": updated["version"],
            "source_id": source["source_id"],
            "source_version_id": source["current_version_id"],
            "fragment": message,
            "reason": "Проверено по письму",
        }

    def approve(parent: dict) -> dict:
        url = f"/api/v1/proposals/{parent['id']}"
        result = client.post(
            url + "/decision",
            json={
                "expected_case_version": parent["case_version"],
                "kind": "approve",
                "reason": "Проверено",
            },
            headers={"Idempotency-Key": parent["id"]},
        )
        assert result.status_code == 201
        return client.get(url).json()

    if prior:
        path, message = letter(review, "Номер № 218 тихий, окна во двор.")
        review = client.post(
            path, json={**message, "confirmed": prior, "room_number": "218"}
        ).json()
    parent = approve(review)
    assert parent["room_consent_valid"] == (len(prior) == 2)
    path, command = letter(parent, "Тихих номеров с окнами во двор больше нет.")
    command.update(outcome="unavailable", confirmed=[], next_step=step)
    for bad in [
        {"next_step": None},
        {"next_step": "close"},
        {"same_offer": True},
        {"room_number": "218"},
        {"confirmed": ["quiet_room"]},
        {"outcome": "conditions"},
        {"fragment": "Нет мест."},
    ]:
        assert_error(client.post(path, json={**command, **bad}), 422)
    response = client.post(path, json=command)
    assert response.status_code == 201, response.text
    child = response.json()
    assert child["status"] == "needs_operator_review" and child["decision"] is None
    assert child["hotel_refusal"] == {"source_id": command["source_id"], "next_step": step}
    assert child["room_number"] is None and child["confirmed_room_conditions"] == []
    assert child["body"]["follow_up"] == {"action": "none", "requirements": [], "locator": None}
    assert child["body"]["readiness"] == "human_review"
    assert child["body"]["timeline"] == body["timeline"]
    fact = child["body"]["facts"][0]
    assert fact["value"] == "conditional"
    assert fact["evidence"] == [
        *body["facts"][0]["evidence"],
        {"source_id": command["source_id"], "fragments": [command["fragment"]]},
    ]
    assert client.get(case).json()["hotel_next_step"] is None
    assert_error(client.post(path, json=command), 409, "CASE_VERSION_CONFLICT")
    verified = approve(child)
    assert not verified["room_consent_valid"] and verified["decision_current"]
    assert client.get(case).json()["hotel_next_step"] == step
    item = next(c for c in client.get("/api/v1/cases").json()["items"] if c["id"] == "V04")
    assert item["hotel_next_step"] == step and item["closed_at"] is None
    assert_error(
        client.post(
            f"/api/v1/proposals/{child['id']}/relocation",
            json={"expected_case_version": verified["case_version"]},
            headers={"Idempotency-Key": "blocked"},
        ),
        409,
        "RELOCATION_NOT_READY",
    )
    assert client.get("/api/v1/cases?relocation_only=true").json()["total"] == 0
    historical = client.get(f"/api/v1/proposals/{parent['id']}").json()
    assert historical["body"] == parent["body"] and historical["decision"] == parent["decision"]
    assert not historical["decision_current"] and not historical["room_consent_valid"]
    path, fresh = letter(verified, "Освободился номер № 218. Окна во двор.")
    assert client.get(case).json()["hotel_next_step"] is None
    fresh.update(confirmed=["courtyard_windows"], room_number="218")
    assert_error(client.post(path, json={**fresh, "same_offer": True}), 422, "ROOM_NUMBER_MISMATCH")
    new = client.post(path, json=fresh).json()
    assert new["hotel_refusal"] is None and new["decision"] is None
    assert new["confirmed_room_conditions"] == ["courtyard_windows"]
    assert new["body"]["follow_up"]["requirements"] == ["quiet_room"]
    assert not new["room_consent_valid"]
    assert len(client.get(case + "/runs").json()) == 1


@pytest.mark.postgres
@pytest.mark.parametrize("stage", ["reject", "queue", "claimed", "arranged"])
def test_guest_can_relax_view_only_and_hotel_must_prove_quiet_again(
    api_client: TestClient, stage: str
) -> None:
    client = api_client
    case = "/api/v1/cases/V04"

    def path(p: dict) -> str:
        return f"/api/v1/proposals/{p['id']}"

    def add(p: dict, kind: str, message: str) -> dict:
        created = client.post(
            case + "/sources",
            json={
                "expected_case_version": p["case_version"],
                "kind": kind,
                "title": kind,
                "locator": "mail:" + p["id"],
                "text": "📩 " + message,
            },
        )
        assert created.status_code == 201, created.text
        data = created.json()
        source = data["sources"][-1]
        return {
            "expected_case_version": data["version"],
            "source_id": source["source_id"],
            "source_version_id": source["current_version_id"],
            "fragment": message,
            "reason": "Сверено с письмом",
        }

    def approve(p: dict) -> dict:
        response = client.post(
            path(p) + "/decision",
            json={
                "expected_case_version": p["case_version"],
                "kind": "approve",
                "reason": "Сверено",
            },
            headers={"Idempotency-Key": p["id"]},
        )
        assert response.status_code == 201, response.text
        return client.get(path(p)).json()

    def transfer(p: dict) -> Response:
        return client.post(
            path(p) + "/relocation",
            json={"expected_case_version": p["case_version"]},
            headers={"Idempotency-Key": "send-" + p["id"]},
        )

    original = replay(client, "V04")
    body = original["body"]
    body["timeline"] = [e for e in body["timeline"] if e["event_type"] != "alternative_accepted"]
    body["follow_up"].update(action="ask_user", locator=None)
    review = client.post(
        path(original) + "/revisions",
        json={
            "expected_case_version": original["case_version"],
            "body": body,
            "reason": "Проверить условия",
        },
    ).json()
    hotel = add(review, "document", "Тихих номеров с окнами во двор нет.")
    refusal = client.post(
        path(review) + "/hotel-replies",
        json={**hotel, "confirmed": [], "outcome": "unavailable", "next_step": "consult_guest"},
    ).json()
    refused = approve(refusal)
    guest = add(refused, "guest_message", "Согласен на окна на улицу, если номер тихий.")
    guest_url = path(refused) + "/guest-replies"
    stale = client.get(path(refused)).json()
    assert stale["guest_reply_source_ids"] == [guest["source_id"]]
    assert not stale["hotel_reply_source_ids"]
    assert_error(
        client.post(path(refused) + "/hotel-replies", json={**guest, "confirmed": ["quiet_room"]}),
        409,
    )
    assert_error(client.post(guest_url, json=guest), 422)
    guest["consent"] = "street_if_quiet"
    for bad in [
        {"fragment": "Другая фраза"},
        {"confirmed": ["quiet_room"]},
        {"consent": "unconditional"},
        {"source_version_id": "old"},
        {"source_id": hotel["source_id"]},
    ]:
        assert_error(client.post(guest_url, json={**guest, **bad}), 422)
    result = client.post(guest_url, json=guest)
    assert result.status_code == 201, result.text
    changed = result.json()
    assert changed["street_consent_source_id"] == guest["source_id"]
    assert changed["room_number"] is None and not changed["confirmed_room_conditions"]
    assert not changed["room_consent_valid"] and changed["hotel_refusal"] is None
    assert changed["decision"] is None and changed["body"]["readiness"] == "request_evidence"
    assert changed["body"]["follow_up"]["requirements"] == ["quiet_room"]
    assert changed["body"]["timeline"] == body["timeline"]
    fact = changed["body"]["facts"][0]
    assert fact["value"] == "conditional"
    assert fact["evidence"] == [
        *body["facts"][0]["evidence"],
        {"source_id": guest["source_id"], "fragments": [guest["fragment"]]},
    ]
    assert_error(client.post(guest_url, json=guest), 409, "CASE_VERSION_CONFLICT")
    assert client.get(path(refused)).json()["decision"] == refused["decision"]
    if stage == "reject":
        rejected = client.post(
            path(changed) + "/decision",
            json={
                "expected_case_version": changed["case_version"],
                "kind": "reject",
                "reason": "Уточнить согласие",
            },
            headers={"Idempotency-Key": "reject-guest"},
        )
        assert rejected.status_code == 201
        denied = client.get(path(changed)).json()
        answer = add(denied, "document", "Номер № 312 тихий, окна на улицу.")
        assert not client.get(path(changed)).json()["hotel_reply_source_ids"]
        assert_error(
            client.post(
                path(changed) + "/hotel-replies",
                json={**answer, "room_number": "312", "confirmed": ["quiet_room"]},
            ),
            409,
            "REPLY_NOT_APPLICABLE",
        )
        return
    waiting = approve(changed)
    assert_error(transfer(waiting), 409, "RELOCATION_NOT_READY")
    assert client.get(case).json()["hotel_next_step"] == "request_quiet_room"
    answer = add(waiting, "document", "Номер № 312 тихий, окна на улицу.")
    assert not client.get(path(waiting)).json()["guest_reply_source_ids"]
    assert_error(
        client.post(
            path(waiting) + "/guest-replies", json={**answer, "consent": "street_if_quiet"}
        ),
        409,
    )
    answer.update(room_number="312", confirmed=["quiet_room"])
    url = path(waiting) + "/hotel-replies"
    assert_error(client.post(url, json={**answer, "confirmed": ["courtyard_windows"]}), 422)
    ready = client.post(url, json=answer).json()
    assert ready["room_consent_valid"] and ready["room_number"] == "312"
    assert ready["confirmed_room_conditions"] == ["quiet_room"] and ready["decision"] is None
    assert ready["body"]["follow_up"]["requirements"] == []
    assert ready["street_consent_source_id"] == guest["source_id"]
    assert_error(transfer(ready), 409, "RELOCATION_NOT_READY")
    current = approve(ready)
    assert client.get(case).json()["hotel_next_step"] is None
    sent = transfer(current)
    assert sent.status_code == 201
    check_guest_decline(client, current, sent.json(), stage)
    assert len(client.get(case + "/runs").json()) == 1


def check_guest_decline(client: TestClient, approved: dict, handoff: dict, stage: str) -> None:
    case = "/api/v1/cases/V04"
    steps = case + "/relocation/steps"
    queue = "/api/v1/cases?relocation_only=true"
    old = "/api/v1/proposals/" + approved["id"]
    version = handoff["result_case_version"]

    def post(data: dict, key: str) -> Response:
        return client.post(steps, json=data, headers={"Idempotency-Key": key})

    if stage != "queue":
        claimed = post({"action": "claim", "expected_case_version": version}, "claim")
        assert claimed.status_code == 201
        version = claimed.json()["result_case_version"]
    booking = {
        "action": "arrange",
        "expected_case_version": version,
        "destination": "Номер № 312",
        "conditions_verified": True,
    }
    if stage == "arranged":
        booked = post(booking, "booking")
        assert booked.status_code == 201
        version = booked.json()["result_case_version"]
    text = "Передумал переселяться в номер № 312. Прошу остановить оформление."
    updated = client.post(
        case + "/sources",
        json={
            "expected_case_version": version,
            "kind": "guest_message",
            "title": "Отказ гостя",
            "locator": "decline-312",
            "text": "Ранее обсуждали № 218. " + text,
        },
    ).json()
    source = updated["sources"][-1]
    stale = client.get(old).json()
    assert not stale["room_consent_valid"] and not stale["decision_current"]
    assert_error(post(booking, "from-old-tab"), 409, "CASE_VERSION_CONFLICT")
    assert_error(
        post({**booking, "expected_case_version": updated["version"]}, "fresh"),
        409,
        "PROPOSAL_STALE",
    )
    command = {
        "action": "return",
        "handoff_id": handoff["id"],
        "expected_case_version": updated["version"],
        "source_id": source["source_id"],
        "source_version_id": source["current_version_id"],
        "fragment": text,
        "guest_declined": True,
        "note": "Гость отозвал согласие на № 312.",
    }
    if stage == "arranged":
        assert stale["return_source_ids"] == []
        assert_error(post(command, "late"), 409, "RELOCATION_ALREADY_ARRANGED")
        assert_error(
            post(
                {
                    "action": "close_without_relocation",
                    "handoff_id": handoff["id"],
                    "expected_case_version": updated["version"],
                    "proposal_revision_id": approved["id"],
                    "original_room_verified": True,
                    "note": "Уже оформлено",
                },
                "invalid-close",
            ),
            409,
            "STAY_NOT_READY",
        )
        item = client.get(queue).json()["items"][0]
        assert item["relocation_history"][-1]["reference"] == booked.json()["reference"]
        return
    assert stale["return_source_ids"] == [source["source_id"]]
    for bad in [
        {"fragment": "Другая цитата"},
        {"fragment": "Ранее обсуждали № 218."},
        {"guest_declined": False},
        {"source_id": approved["street_consent_source_id"]},
        {"source_version_id": "old"},
        {"note": " "},
    ]:
        assert_error(post({**command, **bad}, "invalid"), 422)
    assert_error(post({**command, "handoff_id": "other"}, "wrong-handoff"), 409)
    assert client.get(case).json()["version"] == updated["version"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(post, command, "return") for _ in range(2)]
        repeated, returned = sorted(
            (a.result(timeout=30) for a in attempts), key=lambda r: r.status_code
        )
    assert (repeated.status_code, returned.status_code) == (200, 201), returned.text
    assert repeated.json() == returned.json()
    assert_error(post({**command, "note": "Иная причина"}, "return"), 409, "IDEMPOTENCY_CONFLICT")
    assert client.get(queue).json()["total"] == 0
    detail = client.get(case).json()
    assert detail["closed_at"] is None and detail["status"] == "needs_operator_review"
    assert detail["version"] == updated["version"] + 1 == returned.json()["result_case_version"]
    assert detail["relocation"]["return_revision_id"] == detail["current_proposal_revision_id"]
    assert [s["action"] for s in detail["relocation_history"]] == (
        ["return"] if stage == "queue" else ["claim", "return"]
    )
    assert all(not s["reference"] for s in detail["relocation_history"])
    assert returned.json()["note"] == command["note"]
    assert client.get(old).json()["decision"] == approved["decision"]
    new_url = "/api/v1/proposals/" + detail["current_proposal_revision_id"]
    child = client.get(new_url).json()
    assert child["parent_revision_id"] == approved["id"] and not child["decision"]
    assert child["room_decline_source_id"] == source["source_id"] and child["room_number"] == "312"
    assert not child["room_consent_valid"] and not child["confirmed_room_conditions"]
    fact = child["body"]["facts"][0]
    assert fact["value"] == "not_accepted"
    assert fact["evidence"] == [{"source_id": source["source_id"], "fragments": [text]}]
    for action in ["claim", "arrange", "close"]:
        data = booking if action == "arrange" else {"action": action}
        assert_error(
            post({**data, "expected_case_version": detail["version"]}, "again-" + action),
            409,
            "RELOCATION_RETURNED",
        )
    reviewed = client.post(
        new_url + "/decision",
        json={
            "expected_case_version": detail["version"],
            "kind": "approve",
            "reason": "Уточнить дальнейшие пожелания гостя.",
        },
        headers={"Idempotency-Key": "received-back"},
    )
    assert reviewed.status_code == 201, reviewed.text
    assert client.get(case).json()["hotel_next_step"] == "clarify_after_decline"
    assert_error(
        client.post(
            new_url + "/relocation",
            json={"expected_case_version": reviewed.json()["result_case_version"]},
            headers={"Idempotency-Key": "try-again"},
        ),
        409,
        "RELOCATION_NOT_READY",
    )
    check_guest_stay(client, handoff, client.get(new_url).json(), stage)


def check_guest_stay(client: TestClient, handoff: dict, returned: dict, stage: str) -> None:
    case = "/api/v1/cases/V04"
    prior = "/api/v1/proposals/" + returned["id"]
    close = {
        "action": "close_without_relocation",
        "handoff_id": handoff["id"],
        "proposal_revision_id": returned["id"],
        "expected_case_version": returned["case_version"],
        "original_room_verified": True,
        "note": "Гость остаётся в исходном номере.",
    }

    def finish(key: str = "stay", **updates: object) -> Response:
        return client.post(
            case + "/relocation/steps", json={**close, **updates}, headers={"Idempotency-Key": key}
        )

    # Declining a single alternative cannot close a case.
    assert_error(finish(), 409, "STAY_NOT_READY")
    message = "Я остаюсь в исходном номере. Переселение не требуется."
    updated = client.post(
        case + "/sources",
        json={
            "expected_case_version": returned["case_version"],
            "kind": "guest_message",
            "title": "Решение гостя",
            "locator": "stay-original",
            "text": "Спасибо! " + message,
        },
    ).json()
    source = updated["sources"][-1]
    stale = client.get(prior).json()
    assert stale["guest_reply_source_ids"] == [source["source_id"]]
    assert not stale["return_source_ids"] and not stale["hotel_reply_source_ids"]
    request = {
        "expected_case_version": updated["version"],
        "source_id": source["source_id"],
        "source_version_id": source["current_version_id"],
        "fragment": message,
        "reason": "Гость прямо отказался от дальнейшего подбора.",
        "consent": "stay_original",
    }
    for bad in [
        {"fragment": "Другая цитата"},
        {"source_id": returned["room_decline_source_id"]},
        {"source_version_id": "old"},
    ]:
        assert_error(client.post(prior + "/guest-replies", json={**request, **bad}), 422)
    assert_error(
        client.post(prior + "/guest-replies", json={**request, "consent": "street_if_quiet"}), 409
    )
    result = client.post(prior + "/guest-replies", json=request)
    assert result.status_code == 201, result.text
    final = result.json()
    assert final["status"] == "needs_operator_review" and final["decision"] is None
    assert final["stay_source_id"] == source["source_id"] and not final["room_consent_valid"]
    assert final["body"]["facts"][0]["evidence"] == [
        *returned["body"]["facts"][0]["evidence"],
        {"source_id": source["source_id"], "fragments": [message]},
    ]
    assert final["body"]["follow_up"]["action"] == "none"
    assert final["body"]["timeline"] == returned["body"]["timeline"]
    close.update(proposal_revision_id=final["id"], expected_case_version=final["case_version"])
    assert_error(finish(), 409, "STAY_NOT_READY")
    reviewed = client.post(
        "/api/v1/proposals/" + final["id"] + "/decision",
        json={
            "expected_case_version": final["case_version"],
            "kind": "approve",
            "reason": "Проверено",
        },
        headers={"Idempotency-Key": "stay-review"},
    )
    assert reviewed.status_code == 201, reviewed.text
    assert_error(finish(), 409, "CASE_VERSION_CONFLICT")
    close.update(expected_case_version=reviewed.json()["result_case_version"])
    assert client.get(case).json()["hotel_next_step"] == "close_without_relocation"
    assert_error(finish(original_room_verified=False), 422, "STAY_VERIFICATION_REQUIRED")
    assert_error(finish(note=" "), 422)
    assert_error(finish(proposal_revision_id=returned["id"]), 409, "STAY_NOT_READY")
    assert_error(finish(handoff_id="another"), 409, "STAY_NOT_READY")
    if stage == "queue":
        late = client.post(
            case + "/sources",
            json={
                "expected_case_version": close["expected_case_version"],
                "kind": "guest_message",
                "title": "Ещё одно сообщение",
                "locator": "later",
                "text": "Подождите, я уточню.",
            },
        ).json()
        assert_error(finish(expected_case_version=late["version"]), 409, "PROPOSAL_STALE")
        assert client.get(case).json()["closed_at"] is None
        return
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(finish) for _ in range(2)]
        repeated, created = sorted(
            (a.result(timeout=30) for a in attempts), key=lambda r: r.status_code
        )
    assert (repeated.status_code, created.status_code) == (200, 201), created.text
    assert repeated.json() == created.json()
    assert_error(finish(note="другая причина"), 409, "IDEMPOTENCY_CONFLICT")
    assert_error(finish("another-key"), 409, "CASE_CLOSED")
    detail = client.get(case).json()
    assert detail["status"] == "closed" and detail["closed_at"] == created.json()["created_at"]
    assert detail["version"] == close["expected_case_version"] + 1
    assert (
        detail["hotel_next_step"] is None and detail["current_proposal_revision_id"] == final["id"]
    )
    steps = detail["relocation_history"]
    assert [s["action"] for s in steps] == ["claim", "return", "close_without_relocation"]
    assert steps[-1]["actor"] == "demo_operator" and steps[-1]["note"] == close["note"]
    assert all(not s["reference"] and not s["destination"] and not s["outcome"] for s in steps)
    assert client.get("/api/v1/cases?status=closed").json()["total"] == 1
    assert client.get("/api/v1/cases?status=closed&relocation_only=true").json()["total"] == 0
    assert client.get(prior).json()["decision"] == returned["decision"]
    assert_error(
        client.patch(case, json={"expected_case_version": detail["version"], "title": "Изменить"}),
        409,
        "CASE_CLOSED",
    )


@pytest.mark.postgres
def test_clearing_requests_manually_cannot_create_effective_consent(api_client: TestClient) -> None:
    original = replay(api_client, "V04")
    body = original["body"]
    body["timeline"] = [e for e in body["timeline"] if e["event_type"] != "alternative_accepted"]
    body.update(
        readiness="human_review", follow_up={"action": "none", "locator": None, "requirements": []}
    )
    edited = api_client.post(
        f"/api/v1/proposals/{original['id']}/revisions",
        json={"expected_case_version": original["case_version"], "body": body, "reason": "Очистка"},
    ).json()
    url = f"/api/v1/proposals/{edited['id']}"
    approved = api_client.post(
        url + "/decision",
        headers={"Idempotency-Key": "approve"},
        json={
            "expected_case_version": edited["case_version"],
            "kind": "approve",
            "reason": "Проверено",
        },
    )
    assert approved.status_code == 201
    assert not api_client.get(url).json()["room_consent_valid"]
    assert_error(
        api_client.post(
            url + "/relocation",
            headers={"Idempotency-Key": "transfer"},
            json={"expected_case_version": approved.json()["result_case_version"]},
        ),
        409,
        "RELOCATION_NOT_READY",
    )


@pytest.mark.postgres
def test_hotel_reply_cannot_rebind_existing_evidence(api_client: TestClient) -> None:
    client = api_client
    case = "/api/v1/cases/V04"
    original = replay(client, "V04")
    parent = f"/api/v1/proposals/{original['id']}"
    added = client.post(
        case + "/sources",
        json={
            "expected_case_version": original["case_version"],
            "kind": "document",
            "title": "Ответ",
            "locator": "mail",
            "text": "Тихий номер. Тихий номер.",
        },
    ).json()
    reply = added["sources"][-1]
    request = {
        "expected_case_version": added["version"],
        "source_id": reply["source_id"],
        "source_version_id": reply["current_version_id"],
        "fragment": "Тихий номер.",
        "confirmed": ["quiet_room"],
        "reason": "Ответ",
    }
    path = parent + "/hotel-replies"
    assert_error(client.post(path, json=request), 422, "INVALID_REPLY_QUOTE")
    prior = added["sources"][0]["source_id"]
    changed = client.post(
        f"{case}/sources/{prior}/versions",
        json={
            "expected_case_version": added["version"],
            "text": "Документ заменён",
        },
    ).json()
    assert_error(client.post(path, json=request), 409, "CASE_VERSION_CONFLICT")
    request.update(expected_case_version=changed["version"], fragment="Тихий номер. Тихий номер.")
    assert_error(client.post(path, json=request), 409, "REPLY_NOT_APPLICABLE")
    assert client.get(parent).json()["hotel_reply_source_ids"] == []
    assert len(client.get(case + "/proposals").json()) == 1


@pytest.mark.postgres
def test_http_changed_input_refuses_recording_without_fallback(api_client: TestClient) -> None:
    client = api_client
    changed = client.patch(
        "/api/v1/cases/V01",
        json={"expected_case_version": 1, "user_text": "Different synthetic request"},
    )
    assert changed.status_code == 200, changed.text
    assert client.get("/api/v1/cases/V01/replay-options").json() == []
    rejected = client.post(
        "/api/v1/cases/V01/runs",
        json={
            "expected_case_version": changed.json()["version"],
            "mode": "replay",
            "replay_id": "v3-full-V01",
        },
        headers={"Idempotency-Key": "mismatched-replay"},
    )
    assert_error(rejected, 409, "REPLAY_INPUT_MISMATCH")
    assert client.get("/api/v1/cases/V01/runs").json() == []


@pytest.mark.postgres
def test_http_source_registration_versions_selection_and_metadata(api_client: TestClient) -> None:
    client = api_client
    created = client.post(
        "/api/v1/cases",
        json={"title": "Synthetic", "user_text": "Review receipt", "requested_fact_keys": []},
    )
    assert created.status_code == 201, created.text
    case = created.json()
    case_id = case["id"]
    registered = client.post(
        f"/api/v1/cases/{case_id}/sources",
        json={
            "expected_case_version": case["version"],
            "kind": "document",
            "locator": "local:receipt",
            "title": "Expected receipt",
        },
    )
    assert registered.status_code == 201, registered.text
    case = registered.json()
    source = case["sources"][0]
    assert source["included"] is False
    assert source["current_version_id"] is None
    source_url = f"/api/v1/cases/{case_id}/sources/{source['source_id']}"
    added = client.post(
        source_url + "/versions",
        json={
            "expected_case_version": case["version"],
            "text": "🙂 receipt\r\n<script>inert</script>",
        },
    )
    assert added.status_code == 201, added.text
    case = added.json()
    source = case["sources"][0]
    first_version = source["current_version_id"]
    changed = client.patch(
        source_url,
        json={
            "expected_case_version": case["version"],
            "included": True,
            "title": "Receipt",
            "trust": "operator",
            "position": 0,
        },
    )
    assert changed.status_code == 200, changed.text
    case = changed.json()
    assert case["sources"][0]["included"] is True
    assert case["content_revision"] > created.json()["content_revision"]
    old = client.get(source_url + f"/versions/{first_version}")
    assert old.status_code == 200
    assert old.json()["text"] == "🙂 receipt\n<script>inert</script>"
    added = client.post(
        source_url + "/versions",
        json={"expected_case_version": case["version"], "text": "Replacement receipt"},
    )
    assert added.status_code == 201, added.text
    case = added.json()
    restored = client.patch(
        source_url,
        json={"expected_case_version": case["version"], "current_version_id": first_version},
    )
    assert restored.status_code == 200, restored.text
    assert len(restored.json()["sources"][0]["versions"]) == 2
    assert (
        client.get(source_url + f"/versions/{first_version}").json()["text"] == old.json()["text"]
    )
    stale = client.patch(
        f"/api/v1/cases/{case_id}", json={"expected_case_version": 1, "title": "Late edit"}
    )
    assert_error(stale, 409, "CASE_VERSION_CONFLICT")


@pytest.mark.postgres
def test_http_error_shape_origins_limits_and_disabled_live(api_client: TestClient) -> None:
    client = api_client
    assert_error(client.get("/api/v1/cases/missing", headers={"X-Request-ID": "request-123"}), 404)
    assert_error(client.get("/missing"), 404)
    assert_error(client.get("/api/v1/cases?limit=101"), 422)
    assert_error(client.get("/api/v1/cases?status=unknown"), 422)
    invalid = client.post(
        "/api/v1/cases", json={"title": "secret-value", "user_text": 42, "requested_fact_keys": []}
    )
    error = assert_error(invalid, 422)
    assert "secret-value" not in str(error)
    surrogate = client.post(
        "/api/v1/cases",
        content=r'{"title":"case","user_text":"text","requested_fact_keys":[],"context":{"bad":"\ud800"}}',
        headers={"Content-Type": "application/json"},
    )
    assert_error(surrogate, 422, "VALIDATION_ERROR")
    for context in ({"bad": "\u0000"}, {"\u0000": "bad key"}):
        nul = client.post(
            "/api/v1/cases",
            json={
                "title": "case",
                "user_text": "text",
                "requested_fact_keys": [],
                "context": context,
            },
        )
        assert_error(nul, 422, "VALIDATION_ERROR")
    literal_escape = client.post(
        "/api/v1/cases",
        json={
            "title": "Literal escape",
            "user_text": r"\u0000",
            "requested_fact_keys": [],
            "context": {r"\u0000": [r"\u0000"]},
        },
    )
    assert literal_escape.status_code == 201, literal_escape.text
    assert literal_escape.json()["user_text"] == r"\u0000"
    assert literal_escape.json()["context"] == {r"\u0000": [r"\u0000"]}
    forbidden = client.post(
        "/api/v1/cases", json={}, headers={"Origin": "https://untrusted.example"}
    )
    assert_error(forbidden, 403, "ORIGIN_NOT_ALLOWED")
    preflight = client.options(
        "/api/v1/cases",
        headers={
            "Origin": "http://127.0.0.1:8000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type,Idempotency-Key",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:8000"
    assert "Access-Control-Allow-Credentials" not in preflight.headers
    oversized = client.post(
        "/api/v1/cases", json={"title": "Large", "user_text": "x" * 8001, "requested_fact_keys": []}
    )
    assert_error(oversized, 413)
    case = client.get("/api/v1/cases/V01").json()
    request = {"expected_case_version": case["version"], "mode": "live"}
    assert_error(client.post("/api/v1/cases/V01/runs", json=request), 422)
    assert_error(
        client.post("/api/v1/cases/V01/runs", json=request, headers={"Idempotency-Key": " "}), 422
    )
    disabled = client.post(
        "/api/v1/cases/V01/runs", json=request, headers={"Idempotency-Key": "disabled-live"}
    )
    assert_error(disabled, 503, "LIVE_NOT_CONFIGURED")
    assert client.get("/api/v1/cases/V01/runs").json() == []
    assert client.get("/api/v1/capabilities").status_code == 200


@pytest.mark.postgres
def test_http_unmigrated_database_keeps_health_and_normalizes_readiness(
    postgres_engine: Engine,
) -> None:
    from proofline.api.app import create_app

    database = Database(postgres_engine, sessionmaker(postgres_engine, expire_on_commit=False))
    settings = Settings(database_url=os.environ["TEST_DATABASE_URL"])
    with TestClient(create_app(settings, database=database)) as client:
        assert client.get("/health").status_code == 200
        assert_error(client.get("/ready"), 503, "DATABASE_UNAVAILABLE")
        error = assert_error(client.get("/api/v1/cases"), 503, "DATABASE_UNAVAILABLE")
        assert "SELECT" not in str(error)


@pytest.mark.postgres
def test_http_database_connection_failure_does_not_break_process_health() -> None:
    from proofline.api.app import create_app

    settings = Settings(
        database_url="postgresql+psycopg://proofline:proofline_test@127.0.0.1:1/proofline_test?connect_timeout=1"
    )
    app = create_app(settings)
    database = app.state.service.database
    owned_pool = database.engine.pool
    try:
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            assert_error(client.get("/ready"), 503, "DATABASE_UNAVAILABLE")
            assert_error(client.get("/api/v1/cases"), 503, "DATABASE_UNAVAILABLE")
        assert database.engine.pool is not owned_pool
    finally:
        database.dispose()
