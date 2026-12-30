"""Cross-check the synthetic study at the HTTP and persistence boundary, with no model."""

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
                assert proposal["status"] == expected["state"]
                assert proposal["blocking_issues"] == expected["issues"]
                assert len(proposal["latest_validation"]["resolved_spans"]) == expected["spans"]
