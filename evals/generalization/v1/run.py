"""Offline challenge for Proofline's validation layer. No provider or demo state."""

import argparse
import copy
import json
import sys
from pathlib import Path

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.inputs import AnalysisInput, canonical_json, json_digest
from proofline.domain.sources import SourceReference, SourceSnapshot

HERE = Path(__file__).resolve().parent


def read(name, root=HERE):
    return json.loads((root / name).read_bytes())


def load(root=HERE):
    manifest = read("manifest.json", root)
    data = {}
    for name, digest in manifest["sha256"].items():
        rows = read(name, root)
        if json_digest(rows) != digest:
            raise ValueError(f"{name}: the locked dataset changed")
        data[name] = {r["case_id"]: r for r in rows}
        if len(data[name]) != len(rows):
            raise ValueError(f"{name}: duplicate case")
    keys = set(data["cases.json"])
    if (
        len(keys) != manifest["cases"]
        or set(data["reference.json"]) != keys
        or set(data["probes.json"]) != keys
        or not set(data["wording.json"]) <= keys
    ):
        raise ValueError("Incomplete challenge")
    return manifest, data


def make_snapshot(case):
    catalog = []
    for pos, entry in enumerate(case["sources"]):
        source = SourceReference(
            case_id=case["case_id"],
            source_id=entry["source_id"],
            locator="offline/" + entry["source_id"],
            kind=entry["kind"],
        )
        version = SourceSnapshot.from_text(
            source, version_id=f"{case['case_id']}/{source.source_id}/1", text=entry["text"]
        )
        catalog.append(
            {
                **version.model_dump(),
                "title": entry["title"],
                "trust": entry["trust"],
                "position": pos,
                "included": True,
            }
        )
    payload = {
        "case_id": case["case_id"],
        "user_text": case["user_text"],
        "requested_fact_keys": case["requested_fact_keys"],
        "context": {},
        "money": None,
        "catalog": catalog,
    }
    return AnalysisInput.model_validate_json(canonical_json(payload))


def evidence(body):
    for item in body["facts"] + body["timeline"]:
        yield from item["evidence"]


def reword(case, card, change):
    """Change only the registered wording and update the literal quotes in lockstep."""
    case, card = copy.deepcopy((case, card))
    source = next(s for s in case["sources"] if s["source_id"] == change["source_id"])
    old, new = change["from"], change["to"]
    if source["text"].count(old) != 1:
        raise ValueError("Ambiguous paired control")
    source["text"] = source["text"].replace(old, new)
    substitutions = dict(zip(old.splitlines(), new.splitlines(), strict=True))
    for item in evidence(card):
        if item["source_id"] == source["source_id"]:
            item["fragments"] = [substitutions.get(q, q) for q in item["fragments"]]
    return case, card


def variants(data):
    for cid, case in data["cases.json"].items():
        good = data["reference.json"][cid]["body"]
        bad = data["probes.json"][cid]["body"]
        if good == bad:
            raise ValueError(f"Unchanged probe {cid}")
        yield cid, "reference", case, good
        yield cid, "probe", case, bad
        distorted = copy.deepcopy(good)
        next(evidence(distorted))["fragments"][0] += " [вставка вне документа]"
        yield cid, "nonliteral", case, distorted
        if change := data["wording.json"].get(cid):
            card = good if change["target"] == "reference" else bad
            yield cid, "reworded", *reword(case, card, change)


def evaluate(case, body, variant, validator=None):
    if validator is None:
        from proofline.validation import validate_assembly as validator

    snapshot = make_snapshot(case)
    context = snapshot.to_validation_context()
    parsed = AssemblyOutput.model_validate(body)
    if parsed.case_id != snapshot.case_id:
        raise ValueError("Case identity mismatch")
    sources = {s.source_id: s for s in context.sources}
    expected = 0
    for item in evidence(body):
        text = sources[item["source_id"]].text
        for quote in item["fragments"]:
            if quote and text.find(quote) >= 0 and text.find(quote) == text.rfind(quote):
                expected += 1
            elif variant != "nonliteral":
                raise ValueError(f"{parsed.case_id}: unbound quote {quote}")
    result = validator(parsed, context)
    if len(result.fragments) != expected:
        raise ValueError(f"{parsed.case_id}: unexpected span count")
    for span in result.fragments:
        source = sources[span.source_id]
        if (
            source.version_id != span.source_version_id
            or source.text_sha256 != span.source_sha256
            or source.text[span.start_cp : span.end_cp] != span.fragment
        ):
            raise ValueError("Incorrect evidence binding")
    return {
        "state": result.state,
        "spans": len(result.fragments),
        "body_sha256": json_digest(body),
        "issues": [
            {"code": i.code, "path": list(i.path), "message": i.message} for i in result.issues
        ],
    }


def run(*, current=False):
    manifest, data = load()
    if current:
        from proofline.config import Settings
        from proofline.validation import validate_assembly as validator

        profile = Settings.model_fields["validation_profile"].default
    else:
        from evals.historical_validation import validate_assembly_v6 as validator

        profile = manifest["profile"]
    rows = {}
    for cid, variant, case, card in variants(data):
        row = rows.setdefault(
            cid,
            {
                "id": cid,
                "group": data["reference.json"][cid]["group"],
                "topic": data["reference.json"][cid]["topic"],
                "axis": data["probes.json"][cid]["axis"],
            },
        )
        row[variant] = evaluate(case, card, variant, validator)

    def blocked(r, variant):
        return r[variant]["state"] == "blocked_for_approval"

    for r in rows.values():
        r["separates"] = not blocked(r, "reference") and blocked(r, "probe")
        if "reworded" in r:
            key = data["wording.json"][r["id"]]["target"]
            r["wording_target"] = key
            r["wording_changed_state"] = r[key]["state"] != r["reworded"]["state"]
    return {
        "dataset": manifest["dataset"],
        "profile": profile,
        "mode": "offline_authored_cards",
        "new_model_calls": 0,
        "model_cost_usd": 0,
        "human_reviews": 0,
        "totals": {
            "cases": len(rows),
            "documents": sum(len(c["sources"]) for c in data["cases.json"].values()),
            "reference_blocked": [k for k, r in rows.items() if blocked(r, "reference")],
            "probe_blocked": [k for k, r in rows.items() if blocked(r, "probe")],
            "probe_not_blocked": [k for k, r in rows.items() if not blocked(r, "probe")],
            "separates": [k for k, r in rows.items() if r["separates"]],
            "nonliteral_caught": sum(
                any(i["code"] == "fragment_not_literal" for i in r["nonliteral"]["issues"])
                for r in rows.values()
            ),
            "wording_changed_state": [k for k, r in rows.items() if r.get("wording_changed_state")],
        },
        "rows": list(rows.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare to the saved report")
    parser.add_argument("--output", type=Path, help="Write a new file, never overwrite a receipt")
    parser.add_argument(
        "--current",
        action="store_true",
        help="Evaluate with the current runtime instead of historical v6",
    )
    args = parser.parse_args()
    if args.current and args.check:
        parser.error("--check reproduces the v6 archive; use --current separately")
    if not args.current:
        sys.path.insert(0, str(HERE.parents[2]))
    result = run(current=args.current)
    if args.check and result != read("results.json"):
        raise SystemExit("Current checks differ from the saved offline results")
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(json.dumps(result["totals"], ensure_ascii=False))


if __name__ == "__main__":
    main()
