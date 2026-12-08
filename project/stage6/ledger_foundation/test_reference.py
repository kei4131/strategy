"""Registration coverage and regression checks for independent accounting boundaries."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .budget import BudgetBook
from .investment import investment
from .ledger import CashJournal, coverage, reconcile
from .run import RESULTS, run
from .verify import validate


class ReferenceTests(unittest.TestCase):
    def test_all_preregistered_fields_and_independent_identities(self):
        cases = RESULTS / "preregistered_cases.json"
        with TemporaryDirectory() as directory:
            actual = Path(directory) / "actual.json"
            actual.write_text(json.dumps(run(cases)), encoding="utf-8")
            self.assertEqual(validate(cases, actual), {"contract": 25, "candidate": 3})
            mutated = json.loads(actual.read_bytes())
            mutated["results"][0]["actual"]["ordinary"] = "7"
            actual.write_text(json.dumps(mutated), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"L01\.ordinary"):
                validate(cases, actual)

    def test_unbalanced_and_controlled_overdraw_commit_no_partial_postings(self):
        book = CashJournal()
        a = {"account": "A", "pool": "life", "amount": "20"}
        boundary = {"outside": "income", "amount": "-20"}
        self.assertEqual(book.post({"id": "ok", "legs": [a, boundary]}), "posted")
        before = book.summary()
        self.assertEqual(book.post({"id": "bad", "legs": [a, a]}), "unbalanced")
        a_debit = {**a, "amount": "-21"}
        b_credit = {**a, "account": "B", "amount": "21"}
        self.assertEqual(book.post({"id": "overdraw", "kind": "controlled_move",
                                    "legs": [a_debit, b_credit]}), "insufficient_source")
        self.assertEqual(book.summary(), before)

    def test_correction_cannot_skip_reversal_or_be_reapplied(self):
        book = CashJournal()
        legs = [{"account": "A", "pool": "life", "amount": "20"},
                {"outside": "income", "amount": "-20"}]
        self.assertEqual(book.post({"id": "a", "legs": legs}), "posted")
        self.assertEqual(book.post({"id": "b", "legs": legs, "corrects": "a"}), "invalid_correction")
        self.assertEqual(book.post({"id": "r", "legs": [], "reverses": "a"}), "posted")
        self.assertEqual(book.post({"id": "r2", "legs": [], "reverses": "a"}), "invalid_reversal")
        self.assertEqual(book.summary()["cash"], 0)

    def test_confirmed_spend_survives_violation_and_is_not_assumed_authorized(self):
        book = CashJournal()
        event = {"id": "known", "compliance": "violation",
                 "legs": [{"account": "A", "pool": "life", "amount": "-5"},
                          {"outside": "consumption", "amount": "5"}]}
        self.assertEqual(book.post(event), "posted")
        self.assertEqual(book.summary()["cash"], -5)
        self.assertEqual(book.summary()["violations"], ["known"])

    def test_reversing_a_closed_budget_payment_does_not_reopen_it(self):
        book = BudgetBook({"A": "70"})
        book.create("x", "A", "50", "period")
        book.spend("x", "A", "35", "p")
        book.close("x", "cancelled")
        self.assertEqual(book.undo_spend("p"), "ok")
        self.assertEqual(book.undo_spend("p"), "invalid_payment_reversal")
        self.assertEqual(book.cash["A"], 70)
        self.assertEqual(book.reserved()["A"], 0)
        book.check(70)

    def test_zero_target_requires_confirmation_and_invalid_balance_cannot_resolve_gap(self):
        items = {"life": {"target": "0", "eligible": "0"},
                 "reserve": {"target": "4", "eligible": "5", "reconciliation": "pending"}}
        self.assertEqual(coverage(items)["joint"], "undetermined")
        items["life"] = {"target": "10", "eligible": "5"}
        self.assertEqual(coverage(items)["joint"], "pause")

    def test_reserve_overage_with_different_purpose_cannot_hide_a_shortfall(self):
        from fractions import Fraction

        result = coverage({"emergency": {"target": "30", "eligible": "50"},
                           "special": {"target": "20", "eligible": "15"}})
        self.assertEqual(result["necessary_reserve"], {
            "target": 50, "matched_funds": 45, "ratio": Fraction(9, 10), "status": "insufficient",
        })
        self.assertEqual(result["joint"], "pause")

    def test_estimated_or_off_time_valuation_cannot_back_a_flow(self):
        for evidence in ({"valuation_status": "estimated"}, {"at": "t2", "valuation_as_of": "t1"}):
            with self.subTest(evidence=evidence):
                result = investment([{"type": "open", "amount": "100"},
                                     {"type": "flow", "amount": "50", "prices": {}, **evidence},
                                     {"type": "mark", "prices": {}}])
                self.assertEqual(result["N"], 150)
                self.assertEqual(result["NAV"], 150)
                self.assertIsNone(result["U"])
                self.assertEqual(result["unit_status"], "missing_flow_valuation")

    def test_missing_mark_without_flow_does_not_break_share_history(self):
        result = investment([{"type": "open", "amount": "100"}, {"type": "mark"},
                             {"type": "flow", "amount": "50", "prices": {}}])
        self.assertEqual(result["Q_path"], [100, 100, 150])
        self.assertEqual(result["U_path"], [1, None, 1])

    def test_large_expense_input_cannot_appear_twice_in_one_summary(self):
        duplicate = {"id": "paid", "delta": "-40"}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            reconcile("200", "120", [duplicate, duplicate], "confirmed")

    def test_pre_flow_mark_tracks_market_return_before_contribution(self):
        result = investment([{"type": "open", "amount": "100"},
                             {"type": "trade", "amount": "50", "asset": "X", "units": "1",
                              "price": "50", "prices": {"X": "50"}},
                             {"type": "flow", "amount": "100", "prices": {"X": "150"}}])
        self.assertEqual(result["NAV"], 300)
        self.assertEqual(result["Q"], 150)
        self.assertEqual(result["U"], 2)
        self.assertEqual(result["high"], 2)


if __name__ == "__main__":
    unittest.main()
