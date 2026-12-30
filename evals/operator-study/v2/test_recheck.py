"""Regression checks for the pilot bridge. These tests never open a provider."""

import copy
import unittest

import recheck as study


class StudyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case["id"]: case for case in study.pilot.corpus()}
        cls.refs = {
            r["case_id"]: r for r in study.pilot.read(study.pilot.REC / "reference.json")["cases"]
        }
        cls.report = study.pilot.read(study.HERE / "results.json")
        cls.rows = {(r["case"], r["arm"]): r for r in cls.report["rows"]}

    def test_complete_replay_is_not_a_human_sample(self):
        traces, plans = study.plans(list(self.cases.values()))
        self.assertEqual(len(traces), 18)
        self.assertEqual(len(self.rows), 18)
        self.assertEqual(self.report["human_sessions"], 0)
        self.assertTrue(self.report["simulation"])
        self.assertEqual(self.report["new_calls"], 0)
        self.assertEqual(self.report["profile"], study.PROFILE)
        for trace, plan in zip(traces, plans, strict=True):
            r = self.rows[trace["case_id"], trace["arm"]]
            self.assertEqual(r["group"], trace["group"])
            self.assertEqual(r["actions"], len(plan["current"]) + len(plan["extras"]) + 1)
            self.assertEqual(
                r["entry_or_edit"], r["other_inputs"] + r["quote_inputs"] + r["edit_buttons"]
            )
            self.assertEqual(
                r["actions"], r["entry_or_edit"] + r["source_opens"] + r["path_opens"] + r["saves"]
            )
            self.assertTrue(r["current_card"]["clean"])
            self.assertFalse(r["previous_card"]["pilot"])
            self.assertNotIn("active_ms", r)
        self.assertEqual(self.report["totals"], study.summarize(self.report["rows"]))

    def test_no_silent_fixes_or_source_leakage(self):
        for (cid, arm), r in self.rows.items():
            if arm == "form":
                self.assertIsNone(r["raw"])
                continue
            case = self.cases[cid]
            draft = study.pilot.draft(case, arm)
            before = copy.deepcopy(draft)
            self.assertEqual(study.audit(case, self.refs[cid], draft, arm), r["raw"])
            self.assertEqual(before, draft)
            visible = {s.source_id for s in study.source_context(case, arm).sources}
            cited = {
                q["source_id"]
                for item in draft["facts"] + draft["timeline"]
                for q in item["evidence"]
            }
            self.assertTrue(cited <= visible)
            self.assertEqual(r["model_sources"], len(visible))
            self.assertEqual(r["extra_model_reads"], 0)
            self.assertEqual(r["raw"]["facts"], len(self.refs[cid]["facts"]))

    def test_application_checks_are_separate_from_pilot_errors(self):
        self.assertEqual(self.rows["V02", "full"]["raw"]["adapter"], ["either_not_representable"])
        self.assertEqual(self.rows["V02", "selective"]["raw"]["pilot"], {"wrong": 1})
        self.assertEqual(self.rows["V02", "selective"]["raw"]["application"], [])
        for arm in ("full", "selective"):
            previous = self.rows["V01", arm]["previous_card"]
            self.assertEqual(
                [issue["code"] for issue in previous["application"]], ["departure_consent_missing"]
            )
            self.assertFalse(self.rows["V03", arm]["raw"]["pilot"])
        for arm in study.pilot.ARMS:
            self.assertIn(
                "refund_event_evidence_missing",
                [issue["code"] for issue in self.rows["V03", arm]["previous_card"]["application"]],
            )

    def test_negative_controls_are_not_added_to_the_six_cases(self):
        # Original V05 / V06 drafts give the right outcome. Test an unsupported
        # substitution separately, without treating it as a new model response.
        for cid, code in [
            ("V05", "notification_time_used_as_cancellation"),
            ("V06", "release_not_refund"),
        ]:
            case = self.cases[cid]
            card = study.pilot.draft(case, "selective")
            if cid == "V05":
                notice = next(
                    s
                    for s in study.pilot.sources(case).values()
                    if "Уведомление отправлено клиенту:" in s["text"]
                )
                line = next(
                    t
                    for t in notice["text"].splitlines()
                    if t.startswith("Уведомление отправлено клиенту:")
                )
                event = next(e for e in card["timeline"] if e["event_type"] == "supplier_cancelled")
                event.update(
                    at=line.split(": ", 1)[1], evidence=[{"source_id": notice["id"], "quote": line}]
                )
            else:
                next(f for f in card["facts"] if f["key"] == "payment_outcome")["value"] = (
                    "refund_settled"
                )
            checks = study.audit(case, self.refs[cid], card)["application"]
            self.assertIn(code, [issue["code"] for issue in checks])


if __name__ == "__main__":
    unittest.main()
