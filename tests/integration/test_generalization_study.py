"""Dataset and scoring invariants, independent of whether the runtime later improves."""

import copy
import json
import runpy
from collections import Counter
from pathlib import Path

import pytest
from evals.historical_validation import validate_assembly_v5, validate_assembly_v6

ROOT = Path(__file__).resolve().parents[2]
RUNNER = runpy.run_path(str(ROOT / "evals/generalization/v1/run.py"))


def test_original_v6_report_still_matches_every_recorded_variant():
    assert RUNNER["run"]() == RUNNER["read"]("results.json")


def test_only_v6_checks_the_original_support_form_and_neither_handles_mobile():
    _, data = RUNNER["load"]()
    for cid in ("N05", "N15"):
        case = data["cases.json"][cid]
        body = data["probes.json"][cid]["body"]
        before = RUNNER["evaluate"](case, body, "probe", validate_assembly_v5)
        after = RUNNER["evaluate"](case, body, "probe", validate_assembly_v6)
        assert not before["issues"]
        assert after["spans"] == before["spans"]
        assert [issue["code"] for issue in after["issues"]] == (
            ["support_form_send_missing"] if cid == "N05" else []
        )


def test_inputs_are_separate_from_keys_and_not_copies_of_the_demo():
    manifest, data = RUNNER["load"]()
    cases = list(data["cases.json"].values())
    refs = data["reference.json"]
    assert manifest["budget"] == {"calls": 0, "USD": 0}
    assert Counter(row["group"] for row in refs.values()) == {f"V0{n}": 3 for n in range(1, 7)}
    old = json.loads((ROOT / "fixtures/cases/travel-cases.json").read_bytes())
    original = {s["text"] for c in old for s in c["initial_sources"] + c["sources"]}
    old_questions = {c["user_text"] for c in old}
    old_ids = {c["id"] for c in old}
    texts = []
    for case in cases:
        assert set(case) == {"case_id", "title", "user_text", "requested_fact_keys", "sources"}
        assert case["case_id"] not in old_ids
        assert case["user_text"] not in old_questions
        for source in case["sources"]:
            assert set(source) == {"source_id", "kind", "title", "text", "trust"}
            texts.append(source["text"])
    assert not original.intersection(texts)
    assert len(set(texts)) == len(texts) == manifest["documents"]


def test_all_semantic_probes_use_real_spans_and_controls_do_not_mutate_cases():
    _, data = RUNNER["load"]()
    originals = copy.deepcopy(data)
    variants = Counter()
    for _, kind, case, card in RUNNER["variants"](data):
        variants[kind] += 1
        result = RUNNER["evaluate"](case, card, kind)
        codes = {i["code"] for i in result["issues"]}
        if kind == "nonliteral":
            assert "fragment_not_literal" in codes
        else:
            assert not codes.intersection(
                {
                    "ambiguous_fragment",
                    "fragment_not_literal",
                    "empty_fragment",
                    "source_not_visible",
                    "time_not_in_fragments",
                    "invalid_or_naive_time",
                    "timeline_not_sorted",
                    "wrong_time_role",
                    "duplicate_events",
                }
            )
    assert variants == {"reference": 18, "probe": 18, "nonliteral": 18, "reworded": 4}
    assert originals == data


def test_loader_refuses_an_edited_reference(tmp_path):
    source = RUNNER["HERE"]
    for filename in [
        "manifest.json",
        "cases.json",
        "reference.json",
        "probes.json",
        "wording.json",
    ]:
        (tmp_path / filename).write_bytes((source / filename).read_bytes())
    (tmp_path / "reference.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match=r"reference\.json"):
        RUNNER["load"](tmp_path)
