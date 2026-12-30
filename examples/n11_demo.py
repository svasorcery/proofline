"""Opt-in local demonstration of authored cards, never a provider call."""

import argparse
import copy
import json
from pathlib import Path

import uvicorn

from proofline.api.app import create_app
from proofline.application.seed import seed_demo
from proofline.config import Settings
from proofline.domain.assembly import AssemblyOutput
from proofline.domain.inputs import AnalysisInput, canonical_json, compatibility_digest, json_digest
from proofline.domain.sources import SourceReference, SourceSnapshot
from proofline.persistence.database import open_database
from proofline.persistence.migrate import upgrade_database
from proofline.providers.replay import (
    PreparedReplay,
    ReplayCatalog,
    ReplayOption,
    ReplayRecording,
    SeedCase,
)


def example(study: Path, name: str, case_id: str) -> dict:
    rows = json.loads((study / f"{name}.json").read_bytes())
    return next(row for row in rows if row["case_id"] == case_id)


def snapshot(case: dict) -> AnalysisInput:
    sources = []
    for position, entry in enumerate(case["sources"]):
        ref = SourceReference(
            case_id=case["case_id"],
            source_id=entry["source_id"],
            locator="offline/" + entry["source_id"],
            kind=entry["kind"],
        )
        snapshot = SourceSnapshot.from_text(ref, version_id="authored", text=entry["text"])
        sources.append(
            {
                **snapshot.model_dump(),
                "position": position,
                "included": True,
                "title": entry["title"],
                "trust": entry["trust"],
            }
        )
    return AnalysisInput.model_validate_json(
        canonical_json(
            {
                "user_text": case["user_text"],
                "case_id": case["case_id"],
                "requested_fact_keys": case["requested_fact_keys"],
                "catalog": sources,
                "context": {},
                "money": None,
            }
        )
    )


def time_control(case: dict, body: dict) -> tuple[dict, dict]:
    """Same instants and evidence, with the corrected direction for comparison."""
    case, body = copy.deepcopy((case, body))
    case.update(case_id="N02B", title="Те же отметки · порядок по UTC")
    body["case_id"] = case["case_id"]
    fact = next(f for f in body["facts"] if f["key"] == "withdrawal_timing")
    fact["value"] = "after_supplier_cancel"
    return case, body


def receipt_control(case: dict, body: dict) -> tuple[dict, dict]:
    """Keep the original refusal and supply its own receipt for the comparison."""
    case, body = copy.deepcopy((case, body))
    case.update(case_id="N10B", title="Та же заявка · квитанция к отказу")
    body["case_id"] = case["case_id"]
    sources = {s["source_id"]: s for s in case["sources"]}
    sources["s2"]["text"] = (
        "Message-ID: <G206-B>\nПолучено поставщиком: 2026-04-14T08:28:00+03:00\n"
        "Тема: Г-206\nКвитанция сформирована на письмо об отказе от поездки."
    )
    sources["s3"]["text"] = (
        sources["s3"]["text"].splitlines()[0] + "\nДоставка письма G206-B подтверждена."
    )
    for item in body["facts"] + body["timeline"]:
        for ref in item["evidence"]:
            if ref["source_id"] == "s2":
                ref["fragments"] = [s.replace("<G206-A>", "<G206-B>") for s in ref["fragments"]]
    return case, body


def control(case: dict, body: dict) -> tuple[dict, dict]:
    """The same proof CAN support a claim about the second booking."""
    case, body = copy.deepcopy((case, body))
    case.update(
        case_id="N11B",
        title="Те же документы · вторая бронь",
        user_text=(
            "Были две брони по 95 долларов на одну карту. "
            "Меня интересует только бронь К-414. Зачислен ли возврат?"
        ),
        requested_fact_keys=["payment_outcome"],
    )
    body["case_id"] = case["case_id"]
    body["facts"] = [f for f in body["facts"] if f["key"] == "payment_outcome"]
    ledger = next(s for s in case["sources"] if s["source_id"] == "s3")
    lines = ledger["text"].splitlines()
    body["timeline"] = [
        {
            "event_type": kind,
            "time": {"role": "occurred", "value": line.split(" | ")[0]},
            "evidence": [{"source_id": ledger["source_id"], "fragments": [lines[0], line]}],
        }
        for kind, line in zip(["payment_captured", "refund_initiated"], lines[1:], strict=True)
    ] + [e for e in body["timeline"] if e["event_type"] == "refund_settled"]
    return case, body


def release_cards(study: Path) -> list[tuple[dict, dict]]:
    """Keep the original forecast, with a separate, later synthetic bank operation."""
    case = example(study, "cases", "N14")
    probe = example(study, "probes", "N14")["body"]
    review = example(study, "reference", "N14")["body"]
    review["case_id"] = "N14B"
    completed, body = copy.deepcopy((case, probe))
    completed.update(case_id="N14C", title="Банк подтвердил снятие резерва")
    body["case_id"] = "N14C"
    at = "2026-08-25T10:42:11+03:00"
    record = f"{at} | auth.reverse | резерв 300 USD снят полностью"
    ledger = next(s for s in completed["sources"] if s["kind"] == "payment_ledger")
    ledger["text"] += "\n" + record
    notice = next(s for s in completed["sources"] if s["source_id"] == "s3")
    notice["text"] = "25 августа. Доступный лимит восстановлен. Списания по залогу не было."
    fact = next(f for f in body["facts"] if f["key"] == "payment_outcome")
    fact["evidence"] = [
        {"source_id": ledger["source_id"], "fragments": [ledger["text"].splitlines()[0], record]},
        {"source_id": notice["source_id"], "fragments": [notice["text"]]},
    ]
    event = next(e for e in body["timeline"] if e["event_type"] == "authorization_released")
    event["time"]["value"] = at
    event["evidence"] = [{"source_id": ledger["source_id"], "fragments": [record]}]
    return [
        (case, probe),
        ({**case, "case_id": "N14B", "title": "Резерв требует сверки с банком"}, review),
        (completed, body),
    ]


def demo_cards(study: Path, case_id: str) -> list[tuple[dict, dict]]:
    if case_id in {"event-pairs", "H03-H10"}:
        cards = []
        filename = "event_pairs.json" if case_id == "event-pairs" else "receipt_and_chat.json"
        for row in json.loads(Path(__file__).with_name(filename).read_bytes()):
            case, correct = row["case"], row["reference"]
            cards.append((case, row["probe"]))
            correct["case_id"] = case["case_id"] + "B"
            cards.append(
                (
                    {**case, "case_id": correct["case_id"], "title": case["title"] + " · сверено"},
                    correct,
                )
            )
        return cards
    if case_id == "N14":
        return release_cards(study)
    if case_id in {"hotel", "N15-N16"}:
        pairs = []
        controls = (
            [
                ("N04", "Оба условия для одного номера"),
                ("N09", "Отказ гостя от предложенного номера"),
                ("N13", "Осталось подтвердить тишину"),
            ]
            if case_id == "hotel"
            else [
                ("N15", "Отправка и приём мобильной формы"),
                ("N16", "Отмена по журналу причала"),
            ]
        )
        for cid, title in controls:
            case = example(study, "cases", cid)
            pairs.append((case, example(study, "probes", cid)["body"]))
            correct = example(study, "reference", cid)["body"]
            correct["case_id"] = cid + "B"
            pairs.append(({**case, "case_id": correct["case_id"], "title": title}, correct))
        return pairs
    if case_id == "N07-N08":
        cards = []
        for cid, title in [
            ("N07", "Проверка даты в справке банка"),
            ("N08", "Проверка повторного запроса пассажирке"),
        ]:
            case = example(study, "cases", cid)
            cards.append((case, example(study, "reference", cid)["body"]))
            probe = example(study, "probes", cid)["body"]
            probe["case_id"] = cid + "B"
            cards.append(({**case, "case_id": probe["case_id"], "title": title}, probe))
        return cards
    case = example(study, "cases", case_id)
    body = example(study, "probes", case_id)["body"]
    comparison = {"N02": time_control, "N10": receipt_control, "N11": control}[case_id]
    return [(case, body), comparison(case, body)]


class Examples(ReplayCatalog):
    def __init__(self, study: Path, case_id: str = "N11") -> None:
        recordings = []
        seeds = []
        for item, card in demo_cards(study, case_id):
            data = snapshot(item)
            seeds.append(SeedCase(item["title"], data))
            option = ReplayOption(
                replay_id="offline-" + data.case_id,
                case_id=data.case_id,
                condition="Учебный пример",
                recorded_on="2026-12-28",
                model="без вызова модели",
                input_digest=compatibility_digest(data),
                prompt_sha256="not-applicable",
                output_sha256=json_digest(card),
            )
            parsed = AssemblyOutput.model_validate(card)
            prepared = PreparedReplay(
                option,
                parsed.model_dump_json(),
                {
                    "mode": "replay",
                    "model": option.model,
                    "authored_test": True,
                    "new_model_call": False,
                    "replay_id": option.replay_id,
                },
                None,
            )
            recordings.append(ReplayRecording(option, data, prepared))
        self.cases = tuple(seeds)
        self.recordings = tuple(recordings)
        self._by_id = {r.option.replay_id: r for r in recordings}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, default=Path("evals/generalization/v1"))
    parser.add_argument(
        "--case",
        choices=(
            "N02",
            "N07-N08",
            "N10",
            "N11",
            "N14",
            "hotel",
            "N15-N16",
            "event-pairs",
            "H03-H10",
        ),
        default="N11",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8073, type=int)
    args = parser.parse_args()
    settings = Settings(live_enabled=False, guest_mode=False, auto_prepare_replay=True)
    catalog = Examples(args.study, args.case)
    database = open_database(settings.database_url)
    try:
        upgrade_database(database.engine)
        seed_demo(database, catalog)
    finally:
        database.dispose()
    uvicorn.run(create_app(settings, provider=catalog), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
