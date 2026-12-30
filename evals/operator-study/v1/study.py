"""Paired replay and offline operator sessions. Python standard library only."""

import argparse
import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
REC = HERE / "recorded"
CASES = HERE.parents[2] / "fixtures/cases/travel-cases.json"
ARMS = ("form", "full", "selective")
GROUPS = "ABC"
VERSION = "operator-study-v1"
VALUES = {
    "alternative_acceptance": ["confirmed", "conditional", "not_accepted", "unconfirmed"],
    "withdrawal_timing": ["before_supplier_cancel", "after_supplier_cancel", "unconfirmed"],
    "cancellation_status": ["confirmed", "unconfirmed"],
    "payment_outcome": ["refund_settled", "refund_pending", "authorization_release", "unconfirmed"],
}
EVENTS = [
    "alternative_offered",
    "customer_replied",
    "alternative_accepted",
    "payment_captured",
    "refund_initiated",
    "refund_settled",
    "authorization_released",
    "customer_withdrawal",
    "supplier_cancelled",
]
REQUESTS = {
    "original": "Оригинал раннего отказа клиента",
    "receipt": "Подтверждение времени получения отказа поставщиком или сервисом",
    "either": "Достаточно одного из двух — оригинала отказа или подтверждения получения",
    "quiet": "Подтверждение отеля, что предложенный номер тихий",
    "courtyard": "Подтверждение отеля, что окна предложенного номера выходят во двор",
    "bank": "Подтверждение банка по операции",
}
# A transparent coding of the four nonempty archived questions, before timing.
QUESTION_CODES = {
    ("V02", "full"): ["either"],
    ("V02", "selective"): ["original", "receipt"],
    ("V04", "full"): ["quiet", "courtyard"],
    ("V04", "selective"): ["courtyard"],
}
REQUIRED = {"V02": {"original", "receipt"}, "V04": {"quiet", "courtyard"}}
NEEDS_EVIDENCE = ["", "unconfirmed", "conditional", "refund_pending"]
REVIEW_FIELDS = ("missing", "wrong", "unsupported", "unnecessary")


@dataclass
class Observation:
    seconds: float
    marks: Counter
    extra_opens: int
    repeats: int
    card: dict
    review_id: str


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def corpus():
    for name, expected in read(HERE / "sha256.json").items():
        if digest(REC / name) != expected:
            raise ValueError(f"Recorded file changed: {name}")
    inputs = read(REC / "runs/initial/manifest.json")["inputs_sha256"]
    for path in [CASES, REC / "policy.json", REC / "reference.json"]:
        key = "cases.json" if path == CASES else path.name
        if digest(path) != inputs["scenario-fit-v2\\" + key]:
            raise ValueError(f"Measured input changed: {path}")
    return read(CASES)


def sources(case):
    return {s["id"]: s for s in case["initial_sources"] + case["sources"]}


def folder(case):
    return REC / "runs/initial" / case["id"]


def route(case):
    visible = list(case["initial_sources"])
    actions = []
    for step in read(folder(case) / "trace.json"):
        plan, result = step["plan"], step["observation"]
        action, locator = plan["action"], plan["locator"]
        source = result["source"]
        if not result["allowed"] or (action, locator) != (result["action"], result["locator"]):
            raise ValueError(f"Invalid route in {case['id']}")
        if source is not None:
            allowed_kind = {
                "read_source": "document",
                "query_provider": "provider_log",
                "query_payment": "payment_ledger",
            }[action]
            if (
                source not in case["sources"]
                or source["locator"] != locator
                or source["kind"] != allowed_kind
                or not any(locator in s["text"] for s in visible)
            ):
                raise ValueError(f"Unresolved source in {case['id']}")
            visible.append(source)
        elif action not in ("ask_user", "stop") or locator is not None:
            raise ValueError("Invalid terminal step")
        actions.append(
            {
                "action": action,
                "source": source["id"] if source else None,
                "reason": plan["reason"],
                "question": plan["question"],
            }
        )
    return actions


def draft(case, arm):
    if arm == "form":
        return {
            "facts": [{"key": k, "value": "", "evidence": []} for k in case["questions"]],
            "timeline": [],
            "requests": [],
        }
    stage = "full" if arm == "full" else "final"
    (pack,) = read(folder(case) / stage / "answer.json")["results"]
    if pack["case_id"] != case["id"]:
        raise ValueError("Recording belongs to another case")
    return {
        "facts": pack["facts"],
        "timeline": [
            {
                "event_type": e["event_type"],
                "at": e["at"],
                "evidence": [{"source_id": e["source_id"], "quote": e["quote"]}],
            }
            for e in pack["timeline"]
        ],
        "requests": QUESTION_CODES.get((case["id"], arm), []),
    }


def next_step(card):
    incomplete = any(f["value"] in NEEDS_EVIDENCE for f in card["facts"])
    return "ask_user" if incomplete or card["requests"] else "none"


def usage(case, arm):
    stages = {"form": [], "full": ["full"], "selective": ["step-1", "step-2", "final"]}[arm]
    total = Counter()
    for stage in stages:
        meta = read(folder(case) / stage / "meta.json")
        if meta["exit_code"] or meta["own_tool_events"]:
            raise ValueError(f"Invalid call: {case['id']}/{stage}")
        total.update(meta["usage"])
        total["wait_s"] += meta["elapsed_seconds"]
    total["calls"] = len(stages)
    total["usd_scenario"] = (
        total["input_tokens"] - 0.75 * total["cached_input_tokens"] + 4 * total["output_tokens"]
    ) / 1_000_000
    return total


def score(case, ref, card):
    """Mechanical pilot rubric. Semantic sufficiency still needs independent review."""
    m = Counter()
    texts = {k: s["text"] for k, s in sources(case).items()}
    facts = {f["key"]: f for f in card["facts"]}
    if set(facts) != set(case["questions"]) or len(facts) != len(card["facts"]):
        raise ValueError("Unexpected fact fields")
    for key, expected in ref["facts"].items():
        fact = facts[key]
        value = fact["value"]
        if value and value not in VALUES[key]:
            raise ValueError(f"Unknown fact value: {value}")
        m["omissions"] += not value
        m["wrong"] += bool(value and value != expected["value"])
        # Primary sources required for a confirmed value. Content is reviewed separately.
        options = expected.get("evidence_sets") or [[o] for o in expected["evidence_options"]]
        cited = {e["source_id"] for e in fact["evidence"]}
        if options and not any(all(e["source_id"] in cited for e in group) for group in options):
            m["missing_support"] += 1
    required = {(e["event_type"], e["at"]): e for e in ref["timeline"]}
    allowed = {
        **required,
        **{(e["event_type"], e["at"]): e for e in ref.get("optional_timeline", [])},
    }
    if case["id"] == "V05":
        allowed["customer_replied", "2026-10-04T09:26:00+03:00"] = {"source_id": "b493b77f4c5e4dde"}
    seen = set()
    for event in card["timeline"]:
        identity = event["event_type"], event["at"]
        if identity not in allowed or identity in seen:
            m["wrong"] += 1
        else:
            expected = allowed[identity]
            ids = {o["source_id"] for o in expected.get("evidence_options", [expected])}
            m["missing_support"] += not any(q["source_id"] in ids for q in event["evidence"])
        seen.add(identity)
    for claim in [*card["facts"], *card["timeline"]]:
        for fragment in claim["evidence"]:
            quote, sid = fragment["quote"], fragment["source_id"]
            m["bad_quotes"] += not (quote.strip() and sid in texts and quote in texts[sid])
    m["omissions"] += len(required.keys() - seen)
    expected = REQUIRED.get(case["id"], set())
    requests = set(card["requests"])
    if requests - REQUESTS.keys() or len(requests) != len(card["requests"]):
        raise ValueError("Invalid confirmation fields")
    # "Either document" weakens one mandatory conjunction. It adds no source check.
    either = case["id"] == "V02" and "either" in requests
    m["missing_requests"] = 1 if either else len(expected - requests)
    m["extra_requests"] = len(requests - expected - ({"either"} if either else set()))
    m["wrong_route"] = int(next_step(card) != ref["next_step"])
    return m


def extra_model_checks(case, ref):
    expected = ref["acceptable_traces"]
    actions = [s["action"] for s in route(case)]
    # The measured routes match an entire admissible path, including terminal decisions.
    if actions not in expected:
        raise ValueError(f"Unreviewed route in {case['id']}: {actions}")
    primary = {s["id"] for s in case["sources"] if s["trust"] == "primary"}
    reads = [s["source"] for s in route(case) if s["source"]]
    return sum(s not in primary or s in reads[:i] for i, s in enumerate(reads))


def assignment(index, group):
    return ARMS[(index + GROUPS.index(group)) % 3]


def prepare(cases, out):
    out.mkdir(exist_ok=True, parents=True)
    template = (HERE / "form.html").read_text(encoding="utf-8")
    for group in GROUPS:
        trials = []
        for index, case in enumerate(cases):
            arm = assignment(index, group)
            trials.append(
                {
                    "case": case,
                    "arm": arm,
                    "card": draft(case, arm),
                    "path": route(case) if arm == "selective" else [],
                }
            )
        data = {
            "version": VERSION,
            "group": group,
            "trials": trials,
            "values": VALUES,
            "events": EVENTS,
            "requests": REQUESTS,
            "incomplete": NEEDS_EVIDENCE,
            "policy": read(REC / "policy.json")["text"],
        }
        payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
        output = out / f"operator-{group}.html"
        with output.open("x", encoding="utf-8") as f:
            f.write(template.replace("__STUDY_DATA__", payload))
        print(output.resolve())


def observations(cases, refs, files):
    rows = {}
    groups = set()
    for path in files:
        session = read(path)
        group = session["group"]
        if (
            session["version"] != VERSION
            or session["interrupted"] is not False
            or group not in tuple(GROUPS)
            or group in groups
            or len(session["rows"]) != len(cases)
        ):
            raise ValueError(f"Invalid or duplicate session: {path}")
        groups.add(group)
        for i, (case, row) in enumerate(zip(cases, session["rows"], strict=True)):
            arm = assignment(i, group)
            if type(row["active_ms"]) is not int:
                raise ValueError(f"Invalid timer in {path}")
            seconds = row["active_ms"] / 1000
            opened = row["opened"]
            if (
                row["case_id"] != case["id"]
                or row["arm"] != arm
                or not math.isfinite(seconds)
                or seconds <= 0
                or any(s not in sources(case) for s in opened)
            ):
                raise ValueError(f"Invalid observation in {path}")
            marks = score(case, refs[case["id"]], row["card"])
            extra = sum(sources(case)[s]["trust"] == "context" for s in opened)
            binding = json.dumps([VERSION, group, row], ensure_ascii=False, sort_keys=True)
            review_id = hashlib.sha256(binding.encode()).hexdigest()[:20]
            rows[case["id"], arm] = Observation(
                seconds, marks, extra, len(opened) - len(set(opened)), row["card"], review_id
            )
    return rows


def review_packet(cases, refs, human, out):
    dossiers = {c["id"]: {"materials": c, "reference": refs[c["id"]]} for c in cases}
    items = [
        {
            "id": obs.review_id,
            "case_id": cid,
            "card": obs.card,
            "rule": next_step(obs.card),
            "counts": dict.fromkeys(REVIEW_FIELDS),
            "note": "",
        }
        for (cid, _), obs in human.items()
    ]
    packet = {
        "version": VERSION,
        "dossiers": dossiers,
        "request_labels": REQUESTS,
        "items": sorted(items, key=lambda item: item["id"]),
    }
    with out.open("x", encoding="utf-8") as f:
        json.dump(packet, f, ensure_ascii=False, indent=2)


def review_scores(path, human):
    if path is None:
        return {}
    packet = read(path)
    expected = {obs.review_id: (cid, obs.card) for (cid, _), obs in human.items()}
    results = {}
    for item in packet["items"]:
        uid = item["id"]
        counts = item["counts"]
        if (
            uid in results
            or expected.get(uid) != (item["case_id"], item["card"])
            or item["rule"] != next_step(item["card"])
            or set(counts) != set(REVIEW_FIELDS)
            or any(type(n) is not int or n < 0 for n in counts.values())
            or not item["note"].strip()
        ):
            raise ValueError("Invalid, unfinished or stale independent review")
        results[uid] = counts
    if packet["version"] != VERSION or set(results) != set(expected):
        raise ValueError("Independent review does not match the sessions")
    return results


def report(cases, files, review=None, packet_out=None):
    refs = {r["case_id"]: r for r in read(REC / "reference.json")["cases"]}
    human = observations(cases, refs, files)
    if packet_out:
        review_packet(cases, refs, human, packet_out)
        return
    reviewed = review_scores(review, human)
    print(
        "arm  calls  CLI_s  input(incl.cache)  cached  output  scenario_USD  "
        "human_n  median_active_s  labor_USD"
    )
    for arm in ARMS:
        total = sum((usage(c, arm) for c in cases), Counter())
        times = [obs.seconds for (_, a), obs in human.items() if a == arm]
        timing = f"{median(times):.2f}  {sum(times) * 0.005:.4f}" if times else "—  —"
        print(
            arm,
            total["calls"],
            round(total["wait_s"], 3),
            total["input_tokens"],
            total["cached_input_tokens"],
            total["output_tokens"],
            f"{total['usd_scenario']:.6f}",
            len(times),
            timing,
            sep="  ",
        )
    print(
        "\ncase arm  calls  CLI_s  scenario_USD  omissions wrong missing_support bad_quotes "
        "missing_requests extra_requests wrong_route model_reads extra_model_checks"
    )
    metrics = (
        "omissions",
        "wrong",
        "missing_support",
        "bad_quotes",
        "missing_requests",
        "extra_requests",
        "wrong_route",
    )
    for case in cases:
        cid = case["id"]
        for arm in ARMS[1:]:
            ref = refs[cid]
            m = score(case, ref, draft(case, arm))
            u = usage(case, arm)
            selective = arm == "selective"
            print(
                cid,
                arm,
                u["calls"],
                f"{u['wait_s']:.3f}",
                f"{u['usd_scenario']:.6f}",
                *(m[k] for k in metrics),
                sum(bool(s["source"]) for s in route(case)) if selective else 0,
                extra_model_checks(case, ref) if selective else 0,
            )
    full_inputs = [s for c in cases for s in sources(c).values()]
    selected_inputs = [
        s
        for c in cases
        for s in (
            list(c["initial_sources"])
            + [sources(c)[step["source"]] for step in route(c) if step["source"]]
        )
    ]
    print(
        "\nsource texts available to model per case, counted once across steps: arm total context"
    )
    for arm, inputs in [("form", []), ("full", full_inputs), ("selective", selected_inputs)]:
        print(arm, len(inputs), sum(s["trust"] == "context" for s in inputs))
    if human:
        print(
            "\ncase arm active_s labor_USD seconds_saved_vs_form omissions wrong missing_support "
            "bad_quotes missing_requests extra_requests wrong_route extra_source_opens repeat_opens"
        )
        for (cid, arm), obs in sorted(human.items()):
            form = human.get((cid, "form"))
            diff = f"{form.seconds - obs.seconds:.2f}" if form else "—"
            print(
                cid,
                arm,
                f"{obs.seconds:.2f}",
                f"{obs.seconds * 0.005:.4f}",
                diff,
                *(obs.marks[k] for k in metrics),
                obs.extra_opens,
                obs.repeats,
            )
        if not reviewed:
            print("Time deltas are descriptive until independent semantic review of final cards.")
            return
        print("\narm  cards  accepted  missing wrong unsupported unnecessary")
        for arm in ARMS:
            counts = [reviewed[obs.review_id] for (_, a), obs in human.items() if a == arm]
            print(
                arm,
                len(counts),
                sum(not any(r.values()) for r in counts),
                *(sum(r[k] for r in counts) for k in REVIEW_FIELDS),
            )
        if len(human) == len(cases) * len(ARMS):
            print(
                "\nquality-matched pairs only: case arm active_s_saved "
                "labor_USD_saved model_USD_scenario"
            )
            for (cid, arm), obs in sorted(human.items()):
                form = human[cid, "form"]
                if (
                    arm != "form"
                    and not any(reviewed[form.review_id].values())
                    and not any(reviewed[obs.review_id].values())
                ):
                    delta = form.seconds - obs.seconds
                    u = usage(next(c for c in cases if c["id"] == cid), arm)
                    print(
                        cid, arm, f"{delta:.2f}", f"{delta * 0.005:.4f}", f"{u['usd_scenario']:.6f}"
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    table = sub.add_parser("report")
    table.add_argument("sessions", nargs="*", type=Path)
    table.add_argument("--review", type=Path)
    audit = sub.add_parser("review-packet")
    audit.add_argument("output", type=Path)
    audit.add_argument("sessions", nargs="+", type=Path)
    sub.add_parser("prepare").add_argument("directory", type=Path)
    args = parser.parse_args()
    cases = corpus()
    if args.command == "report":
        report(cases, args.sessions, args.review)
    elif args.command == "review-packet":
        report(cases, args.sessions, packet_out=args.output)
    else:
        prepare(cases, args.directory)
