"""Replay the three v1 conditions, then check saved cards with the original v5 rules.

The input sequences are demonstrations, not participant data. The reference never
repairs a raw draft. All corrections are explicit actions in the second playback.
"""

import argparse
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from proofline.domain.assembly import AssemblyOutput
from proofline.domain.sources import SourceReference, SourceSnapshot, ValidationContext

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "v1"), str(HERE.parents[2])]
import study as pilot  # noqa: E402
from evals.historical_validation import validate_assembly_v5 as validate_assembly  # noqa: E402

SIMULATION_HASH = "910ed87416af34097e53874812dcf848a583eff7964d1aecebc745c7ab98b137"
# Reproduce the original experiment even after runtime validation advances.
PROFILE = "proofline-validation-v5"
REQUIREMENTS = {
    "original": "original_customer_message",
    "receipt": "delivery_receipt",
    "quiet": "quiet_room",
    "courtyard": "courtyard_windows",
    "bank": "bank_settlement_document",
}
SENT = {"alternative_offered", "customer_replied"}
RECEIVED = {"alternative_accepted", "customer_withdrawal"}
WAGE = 18


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def source_context(case, arm):
    """Use only the initial and actually retrieved texts for the selective draft."""
    selected = {s["id"] for s in case["initial_sources"]}
    if arm == "selective":
        selected.update(step["source"] for step in pilot.route(case) if step["source"])
    else:
        selected.update(pilot.sources(case))
    catalog, visible = [], []
    for sid, source in pilot.sources(case).items():
        ref = SourceReference(
            case_id=case["id"], source_id=sid, kind=source["kind"], locator=source["locator"]
        )
        catalog.append(ref)
        if sid in selected:
            visible.append(SourceSnapshot.from_text(ref, version_id="pilot", text=source["text"]))
    return ValidationContext(
        case_id=case["id"],
        requested_fact_keys=tuple(case["questions"]),
        sources=tuple(visible),
        catalog=tuple(catalog),
    )


def adapt(case, card):
    """Translate the old form, without merging, retyping or replacing any quotes."""

    def evidence(item):
        return [{"source_id": q["source_id"], "fragments": [q["quote"]]} for q in item["evidence"]]

    events = []
    for e in card["timeline"]:
        kind = e["event_type"]
        role = "sent" if kind in SENT else "received" if kind in RECEIVED else "occurred"
        events.append(
            {"event_type": kind, "time": {"value": e["at"], "role": role}, "evidence": evidence(e)}
        )
    action = pilot.next_step(card)
    return AssemblyOutput.model_validate(
        {
            "case_id": case["id"],
            "facts": [{**f, "evidence": evidence(f)} for f in card["facts"]],
            "timeline": events,
            "readiness": "request_evidence" if action == "ask_user" else "ready_for_rules",
            "follow_up": {
                "action": action,
                "locator": None,
                "requirements": [REQUIREMENTS[k] for k in card["requests"] if k != "either"],
            },
        }
    )


def audit(case, reference, card, arm="form"):
    scores = +pilot.score(case, reference, card)
    output = adapt(case, card)
    checked = validate_assembly(output, source_context(case, arm))
    issues = [{"code": e.code, "path": list(e.path)} for e in checked.issues]
    # The form had an OR choice. The application cannot express it as two mandatory
    # documents. Do not silently turn it into AND or claim an extra validator finding.
    adapter = []
    if "either" in card["requests"]:
        adapter.append("either_not_representable")
        issues = [e for e in issues if e["code"] != "empty_requirements"]
    return {
        "pilot": dict(scores),
        "application": issues,
        "adapter": adapter,
        "clean": not (scores or issues or adapter),
        "facts": len(output.facts),
        "events": len(output.timeline),
        "quotes": sum(len(e["evidence"]) for e in card["facts"] + card["timeline"]),
    }


def plan(case, row):
    """Changes to the old scripts are confined to proof in V01 and V03."""
    steps = row["actions"]
    require(steps[-1]["text"] == "Сохранить решение", "Missing final save")
    edits = copy.deepcopy(steps[:-1])
    extras = []
    arm = row["arm"]
    draft = pilot.draft(case, arm)
    quotes = [q for item in draft["facts"] + draft["timeline"] for q in item["evidence"]]

    def replace(i, text):
        require(text in pilot.sources(case)[quotes[i]["source_id"]]["text"], "Unbound repair")
        extras.append(
            {
                "action": "input",
                "tag": "TEXTAREA",
                "quote": i,
                "was": quotes[i]["quote"],
                "text": text,
            }
        )

    if case["id"] == "V01" and arm != "form":
        # Quote the complete message once, remove the redundant second sentence.
        replace(0, quotes[0]["quote"] + " " + quotes[1]["quote"])
        extras.append({"action": "click", "tag": "BUTTON", "quote": 1, "text": "Убрать цитату"})
    if case["id"] == "V03":
        sources = pilot.sources(case).values()
        (submit,) = [
            line for s in sources for line in s["text"].splitlines() if "| return.submit |" in line
        ]
        (statement,) = [s["text"] for s in sources if s["text"].startswith("Выписка банка")]
        trace, date, credit = statement.splitlines()[2:5]
        posting = "\n".join((trace, date, credit))
        if arm == "form":
            # Use the longer excerpt on first entry. No second edit for a blank field.
            (entry,) = [
                a for a in edits if a["tag"] == "TEXTAREA" and a["text"] == date + "\n" + credit
            ]
            entry["text"] = posting
        else:
            if arm == "full":
                replace(0, submit)
                replace(1, posting)
            replace(len(quotes) - 1, posting)
    return {
        "case_id": case["id"],
        "arm": arm,
        "group": row["group"],
        "previous": steps[:-1],
        "current": edits,
        "extras": extras,
        "save": steps[-1],
    }


def plans(cases):
    traces = pilot.read(HERE / "simulations.json")
    require(digest(traces) == SIMULATION_HASH, "Changed simulation input")
    expected = [
        (c["id"], g, pilot.assignment(i, g)) for i, c in enumerate(cases) for g in pilot.GROUPS
    ]
    require([(r["case_id"], r["group"], r["arm"]) for r in traces] == expected, "Study rotation")
    by_id = {c["id"]: c for c in cases}
    for r in traces:
        require(r["simulation"] is True and "active_ms" not in r, "Human record is not a script")
    return traces, [plan(by_id[r["case_id"]], r) for r in traces]


def playback(cases, scripts):
    with tempfile.TemporaryDirectory(prefix="proofline-simulation-") as tmp:
        folder = Path(tmp)
        pilot.prepare(cases, folder)
        (folder / "plans.json").write_text(
            json.dumps(scripts, ensure_ascii=False), encoding="utf-8"
        )
        subprocess.run(["node", str(HERE / "playback.cjs"), str(folder)], check=True)
        return pilot.read(folder / "observed.json")


def results(cases, traces, scripts, observed):
    refs = {r["case_id"]: r for r in pilot.read(pilot.REC / "reference.json")["cases"]}
    by_id = {c["id"]: c for c in cases}
    observed_by_version = {}
    for version in ("previous", "current"):
        rows = observed[version]
        observed_by_version[version] = {(r["case_id"], r["arm"]): r for r in rows}
        require(len(rows) == len(observed_by_version[version]) == 18, "Missing or duplicate run")
    report = []
    for src, script in zip(traces, scripts, strict=True):
        cid, arm = src["case_id"], src["arm"]
        case, reference = by_id[cid], refs[cid]
        prev = observed_by_version["previous"][cid, arm]
        now = observed_by_version["current"][cid, arm]
        require(digest(prev["card"]) == src["card_sha256"], f"Different old card {cid}/{arm}")
        require(prev["opened"] == now["opened"] == src["opened"], "Source history differs")
        primary = {s["id"] for s in pilot.sources(case).values() if s["trust"] == "primary"}
        require(
            set(now["opened"]) == primary and len(now["opened"]) == len(primary), "Review scope"
        )
        require(prev["actions"] == len(src["actions"]), "Different action count")
        usage = pilot.usage(case, arm)
        raw = None
        if arm != "form":
            raw = audit(case, reference, pilot.draft(case, arm), arm)
        old = audit(case, reference, prev["card"])
        final = audit(case, reference, now["card"])
        require(not old["pilot"], f"Old script failed pilot {cid}/{arm}")
        require(final["clean"], f"Correction failed {cid}/{arm}: {final}")
        actions = script["current"] + script["extras"] + [script["save"]]
        counts = Counter(a["tag"] for a in actions)
        edits = now["actions"] - counts["SUMMARY"] - 1
        report.append(
            {
                "case": cid,
                "arm": arm,
                "group": src["group"],
                "raw": raw,
                "previous_card": old,
                "current_card": final,
                "current_sha256": digest(now["card"]),
                "previous_actions": prev["actions"],
                "actions": now["actions"],
                "entry_or_edit": edits,
                "source_opens": len(now["opened"]),
                "path_opens": counts["SUMMARY"] - len(now["opened"]),
                "saves": 1,
                "quote_inputs": counts["TEXTAREA"],
                "other_inputs": counts["INPUT"] + counts["SELECT"],
                "edit_buttons": counts["BUTTON"] - 1,
                "model_sources": 0 if arm == "form" else len(source_context(case, arm).sources),
                "model_reads": sum(bool(a["source"]) for a in pilot.route(case))
                if arm == "selective"
                else 0,
                "extra_model_reads": pilot.extra_model_checks(case, reference)
                if arm == "selective"
                else 0,
                "calls": usage["calls"],
                "archived_cli_s": round(usage["wait_s"], 3),
                "scenario_usd": round(usage["usd_scenario"], 6),
                "break_even_s": round(usage["usd_scenario"] * 3600 / WAGE, 5),
            }
        )
    return sorted(report, key=lambda r: (r["case"], pilot.ARMS.index(r["arm"])))


def summarize(rows):
    totals = {}
    for arm in pilot.ARMS:
        subset = [r for r in rows if r["arm"] == arm]
        summed = {
            key: round(sum(r[key] for r in subset), 6)
            for key in (
                "previous_actions",
                "actions",
                "entry_or_edit",
                "source_opens",
                "path_opens",
                "saves",
                "quote_inputs",
                "other_inputs",
                "edit_buttons",
                "model_sources",
                "model_reads",
                "extra_model_reads",
                "calls",
                "archived_cli_s",
                "scenario_usd",
            )
        }
        summed["mean_break_even_s"] = round(summed["scenario_usd"] * 3600 / WAGE / len(subset), 4)
        summed["old_clean_drafts"] = (
            None if arm == "form" else sum(not r["raw"]["pilot"] for r in subset)
        )
        summed["clean_drafts"] = None if arm == "form" else sum(r["raw"]["clean"] for r in subset)
        summed["previous_clean_now"] = sum(r["previous_card"]["clean"] for r in subset)
        summed["final_clean"] = sum(r["current_card"]["clean"] for r in subset)
        summed["final_quotes"] = sum(r["current_card"]["quotes"] for r in subset)
        totals[arm] = summed
    return totals


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out", type=Path, help="New JSON report (never overwrites an existing file)"
    )
    args = parser.parse_args()
    cases = pilot.corpus()
    traces, scripts = plans(cases)
    rows = results(cases, traces, scripts, playback(cases, scripts))
    report = {
        "profile": PROFILE,
        "simulation": True,
        "human_sessions": 0,
        "new_calls": 0,
        "wage_usd_hour": WAGE,
        "totals": summarize(rows),
        "rows": rows,
    }
    print(json.dumps(report["totals"], ensure_ascii=False, indent=2))
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
    else:
        require(report == pilot.read(HERE / "results.json"), "Recorded report differs")
        print("Matched the complete recorded report.")


if __name__ == "__main__":
    run()
