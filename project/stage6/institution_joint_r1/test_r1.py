import json
import unittest
from datetime import date

from ..admission_validation.policy import Clock
from .audit import audit
from .cash import budgets, cycle, income, proceeds
from .gates import clock, stage, trade
from .run import CASES, evaluate

DATA = json.loads(CASES.read_text(encoding="utf-8"))
BY_ID = {case["id"]: case["input"] for case in DATA}


class ReviewCases(unittest.TestCase):
    def test_all_locked_cases_match(self):
        self.assertEqual(len({case["id"] for case in DATA}), 41)
        for case in DATA:
            with self.subTest(case=case["id"]):
                self.assertEqual(evaluate(case)["differences"], {})

    def test_time_boundary_agrees_with_existing_approved_elapsed_model(self):
        predecessor = Clock()
        for identifier in ("R1-01-01", "R1-01-02", "R1-01-03", "R1-01-04"):
            fixture = BY_ID[identifier]
            expected = predecessor.observe(date.fromisoformat(fixture["as_of"]), True)
            actual = clock(**fixture)
            self.assertEqual((actual["qualified"], actual["elapsed"]), expected)

    def test_restart_observation_must_be_valid(self):
        fixture = BY_ID["R1-01-06"]
        self.assertTrue(clock(**fixture)["qualified"])
        self.assertFalse(clock(**(fixture | {"stale_offsets": [7]}))["qualified"])
        without_restart = clock(**(fixture | {"restart_offsets": []}))
        self.assertEqual((without_restart["origin"], without_restart["elapsed"]), (None, None))

    def test_claim_without_evidence_cannot_enable_stage(self):
        fixture = BY_ID["R1-01-07"]
        self.assertFalse(stage(**(fixture | {"claimed_days": 999}))["enabled"])
        self.assertFalse(stage(**BY_ID["R1-01-09"])["enabled"])
        self.assertTrue(stage(**BY_ID["R1-01-12"])["enabled"])

    def test_trade_requires_evidence_correct_scope_and_existing_gates(self):
        fixture = BY_ID["R1-02-02"]
        self.assertEqual(trade(**fixture)["decision"], "blocked_execution")
        self.assertEqual(trade(**fixture, permission_verified=True)["decision"], "precheck_pass")
        self.assertEqual(trade(**fixture, permission_verified=True, permission_matches=False)["decision"],
                         "blocked_execution")
        self.assertEqual(trade(**BY_ID["R1-02-06"])["decision"], "blocked_increased_risk")
        self.assertEqual(trade(**BY_ID["R1-02-09"], permission_verified=True)["decision"], "indeterminate_prerequisites")

    def test_trade_target_and_actual_are_distinct(self):
        fixture = BY_ID["R1-02-07"]
        self.assertEqual(trade(**fixture, permission_verified=True)["remaining_checks"], ["fees_and_execution_evidence"])
        other_target = fixture["exposure"] | {"equity_target_bp": 5100}
        self.assertEqual(trade(**(fixture | {"exposure": other_target}), permission_verified=True)["decision"], "blocked_target_equity")

    def test_restricted_cash_is_neither_created_nor_used_by_scope_check(self):
        fixture = BY_ID["R1-03-04"]
        result = proceeds(**fixture)
        self.assertEqual((result["amount"], result["routine_available"], result["scoped_available"]), (9, 0, 9))
        self.assertTrue(result["restricted"])
        self.assertFalse(result["executed"])

    def test_preclearing_release_cannot_create_available_cash(self):
        fixture = BY_ID["R1-03-05"]
        release = fixture["events"][1]
        result = proceeds(**(fixture | {"events": [release, ["check", "routine", None]]}))
        self.assertEqual(result["checks"], ["blocked_unsettled"])
        self.assertEqual(result["routine_available"], 0)

    def test_living_and_reserve_and_source_all_need_real_attribution(self):
        fixture = BY_ID["R1-04-03"]
        self.assertTrue(income(**BY_ID["R1-04-05"])["investment_hold"])
        self.assertFalse(income(**fixture)["investment_hold"])
        self.assertEqual(income(**(fixture | {"applied": None}))["candidate"], 0)
        bad = fixture["applied"] | {"allocation": [29, 0, 5, 0, 0, 8]}
        self.assertEqual(income(**(fixture | {"applied": bad}))["distribution_state"], "inconsistent_allocation")

    def test_floating_expense_is_not_a_forecast_delta(self):
        fixture = BY_ID["R1-05-01"]
        actual = cycle(**fixture)
        self.assertEqual((actual["balance"], actual["target"]), (61, 64))
        updated = cycle(**(fixture | {"remaining_floating_estimate": 23}))
        self.assertEqual((updated["balance"], updated["target"], updated["forecast_change"]), (61, 73, 3))

    def test_missing_audit_evidence_keeps_original_immutable_fact(self):
        fact = {"id": "x", "kind": "late_fee", "amount": 6}
        actual = audit([fact])
        self.assertEqual(actual["facts"], [fact])
        self.assertEqual(actual["paused"], ["unattributed_pending_reconciliation"])
        self.assertEqual(actual["findings"], ["indeterminate_fee_limit"])
        self.assertEqual(audit([fact | {"cap": 0}])["findings"], ["excess_confirmed_fee"])

    def test_budget_quota_survives_other_budget_cancellation(self):
        result = budgets(30, [("fund", "a", 10), ("fund", "b", 15), ("cancel", "a", 0)])
        self.assertEqual(result["budgets"], {"b": 15})
        self.assertEqual(result["available"] + result["tagged"], 30)
