"""Regressions for study design and accounting. No participant observations."""

import copy
import unittest
from collections import Counter

import study


class StudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {c["id"]: c for c in study.corpus()}
        cls.refs = {r["case_id"]: r for r in study.read(study.REC / "reference.json")["cases"]}

    def test_all_cells_and_no_repeated_case_for_one_participant(self):
        for i in range(6):
            self.assertEqual({study.assignment(i, g) for g in study.GROUPS}, set(study.ARMS))
        for g in study.GROUPS:
            self.assertEqual(
                Counter(study.assignment(i, g) for i in range(6)), {a: 2 for a in study.ARMS}
            )
        for c in self.cases.values():
            self.assertTrue(all(f["value"] == "" for f in study.draft(c, "form")["facts"]))

    def test_billing_and_sequential_wait_exclude_ablations(self):
        for arm, calls, elapsed, usd in [
            ("form", 0, 0, 0),
            ("full", 6, 159.172, 0.090471),
            ("selective", 18, 397.277, 0.246418),
        ]:
            u = sum((study.usage(c, arm) for c in self.cases.values()), Counter())
            self.assertEqual(u["calls"], calls)
            self.assertAlmostEqual(u["wait_s"], elapsed)
            self.assertAlmostEqual(u["usd_scenario"], usd)

    def test_mutations_are_scored_the_same_after_operator_edit(self):
        c, r = self.cases["V06"], self.refs["V06"]
        for arm in ("full", "selective"):
            card = study.draft(c, arm)
            self.assertFalse(any(study.score(c, r, card).values()))
            changed = copy.deepcopy(card)
            changed["facts"][0]["value"] = "refund_settled"
            changed["facts"][0]["evidence"][0]["quote"] = "invented"
            changed["timeline"].pop()
            changed["requests"] = ["bank"]
            m = study.score(c, r, changed)
            for key in ["wrong", "bad_quotes", "omissions", "extra_requests", "wrong_route"]:
                self.assertEqual(m[key], 1)

    def test_missing_guarantee_is_not_an_additional_check(self):
        for arm, missing, wrong in [("full", 1, 0), ("selective", 0, 1)]:
            c = self.cases["V02"]
            m = study.score(c, self.refs["V02"], study.draft(c, arm))
            self.assertEqual(
                (m["missing_requests"], m["extra_requests"], m["wrong"]), (missing, 0, wrong)
            )
        self.assertEqual(
            sum(study.extra_model_checks(c, self.refs[c["id"]]) for c in self.cases.values()), 0
        )


if __name__ == "__main__":
    unittest.main()
