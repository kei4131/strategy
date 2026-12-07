import csv
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

from .audit import drawdown, fact_audit, notify
from .cash import allocate, draw, income_event, ledger_replay
from .gates import clock, partial, stage, trade, wait
from .run import SCENARIOS, evaluate

CASES = json.loads(SCENARIOS.read_text(encoding="utf-8"))
PRECHECKPOINT = "16a79f781feea12bf0b74c0343f0d2f19768b43d"
ROOT = Path(__file__).resolve().parents[3]


class JointVerification(unittest.TestCase):
    def test_checkpoint_bytes_and_case_counts(self):
        args = ["git", "-c", f"safe.directory={ROOT.as_posix()}", "show",
                f"{PRECHECKPOINT}:project/stage6/institution_joint/scenarios.json"]
        registered = subprocess.check_output(args, cwd=ROOT)
        self.assertEqual(hashlib.sha256(registered).digest(), hashlib.sha256(SCENARIOS.read_bytes()).digest())
        self.assertEqual(len({case["id"] for case in CASES}), 46)

    def test_registered_case_results_and_unmodified_failure(self):
        mismatches = {}
        for case in CASES:
            result = evaluate(case)
            if result["differences"]:
                mismatches[case["id"]] = result["differences"]
        self.assertEqual(mismatches, {
            "C2-01": {"investment_hold": {"expected": False, "actual": True, "present": True}}
        })

    def test_budget_priority_oracle_on_small_integer_receipts(self):
        for receipts in range(80):
            gaps = [4, 7, 11, 14, 2]
            expected = []
            previous = 0
            for gap in gaps:
                expected.append(min(receipts, previous + gap) - min(receipts, previous))
                previous += gap
            expected.append(max(receipts - previous, 0))
            self.assertEqual(allocate(receipts, 3, [7, 0, 0], [0, 1, 0], [7, 12, 14], 2),
                             {"allocation": expected, "unallocated": 0, "executed": 0})

    def test_ledger_budget_does_not_move_cash(self):
        a = ledger_replay({"A": 10}, [["A", "living", 10]],
                          [["c", "budget_create", 4, "A", "living"],
                           ["x", "budget_cancel", 0, "A", "living"]])
        self.assertEqual((a["account_total"], a["released"], a["protection_living"]), (10, 4, 10))
        self.assertTrue(all(step["after"] == step["before"] for step in a["event_audit"]))

    def test_received_early_does_not_cure_preexisting_shortfall(self):
        self.assertTrue(income_event("early", 15, True, 40, 70)["investment_hold"])
        self.assertFalse(income_event("early", 15, True, 70, 70)["investment_hold"])

    def test_separated_funding_release_and_withdrawable(self):
        held = [{"id": "a", "amount": 10, "state": "settled_not_withdrawable", "purpose": "m"}]
        result = draw(10, 0, 0, True, held, emergency=True, maintenance="m",
                      termination_authorized=True, release=["a"])
        self.assertEqual((result["available"], result["remaining"]), (0, 10))
        self.assertTrue(result["terminated"])

    def test_unknown_evidence_and_zero_target(self):
        facts = dict(h=500, nav=500, node=500, living=50, living_goal=50, reserve=0,
                     reserve_goal=0, budget_gap=False, product=True, approval=True, days=40)
        self.assertEqual(stage(**facts)["qualification"], "pending_policy_zero_target")
        facts["reserve_goal"] = 1
        facts["reserve"] = None
        self.assertEqual(stage(**facts)["qualification"], "unknown")

    def test_stage_amount_equality_and_downgrade_duration(self):
        facts = dict(h=500, nav=500, node=500, living=50, living_goal=50, reserve=10,
                     reserve_goal=10, budget_gap=False, product=True, approval=True, days=30)
        self.assertTrue(stage(**facts)["enabled"])
        self.assertEqual(stage(**(facts | {"days": 29}))["qualification"], "waiting")
        self.assertFalse(stage(**(facts | {"nav": 400, "below_days": 30}))["downgrade_review"])
        self.assertTrue(stage(**(facts | {"nav": 399, "below_days": 30}))["downgrade_review"])

    def test_fee_exception_edges(self):
        base = dict(kind="maintenance", authorized=True, tool_ok=True, available=True,
                    ticket_notional=1000, spent=0, future=10, approved_notional=1000,
                    reestimated_notional=1000)
        self.assertEqual(trade(**base, ticket_cost=5)["decision"], "precheck_pass")
        self.assertEqual(trade(**base, ticket_cost=10)["decision"], "pending_fee_exception")
        self.assertEqual(trade(**base, ticket_cost=10, exception=True, risk_ok=True,
                               improvement_bp=50)["decision"], "precheck_pass")

    def test_actual_exposure_does_not_replace_target_check(self):
        x = dict(kind="reduce", authorized=True, tool_ok=True, available=True,
                 actual_before_bp=5700, actual_after_bp=5500, equity_target_bp=5000)
        self.assertEqual(trade(**x)["risk_change_bp"], -200)
        self.assertEqual(trade(**(x | {"equity_target_bp": 5001}))["decision"], "blocked_target_equity")
        self.assertEqual(trade(**(x | {"available": False}))["decision"], "blocked_prerequisites")
        self.assertEqual(trade(**(x | {"available": None}))["decision"], "indeterminate_prerequisites")

    def test_severe_wait_exit_does_not_grant_order(self):
        for label, count, decision in (("severe", 2, "immediate_review"),
                                       ("cancel", 2, "exit_wait"), ("nothing", 10, "exit_wait")):
            result = wait(True, True, count, label, True)
            self.assertEqual(result["state"], decision)
            self.assertFalse(result["new_order"])
        self.assertFalse(partial(70, True, True, True, True)["success"])

    def test_observation_window_and_missing_evidence(self):
        x = ("2026-01-01", "2026-01-30")
        self.assertTrue(clock(*x, [], [], [])["qualified"])
        self.assertEqual(clock(*x, [4], [], [])["state"], "indeterminate")
        self.assertEqual(clock(*x, [], [4], [7])["days"], 23)

    def test_cash_flow_does_not_move_nav_without_market_returns(self):
        actual = drawdown(100, [[76, -24], [86, 10], [43, -43]])
        self.assertEqual(actual["loss_bp"], [0, 0, 0])
        simple = Fraction(90 - 10, 100)
        observed = drawdown(100, [[90, 10]])
        self.assertEqual(observed["loss_bp"], [10000 * (1 - simple)])

    def test_facts_kept_and_unknown_not_counted_as_pass(self):
        fact = {"id": "bad", "kind": "fill", "authorized": None, "demand": "m1", "amount": 8}
        report = fact_audit([fact])
        self.assertEqual(report["facts"], [fact])
        self.assertEqual(report["findings"], ["indeterminate_authority"])
        with self.assertRaises(ValueError):
            fact_audit([fact, fact])

    def test_normal_transition_rearms_repeat_notice(self):
        events = [["m", "risk", "severe", "F23"], ["m", "risk", "severe", "F23"],
                  ["m", "normal", "", "UX-05"], ["m", "risk", "severe", "F23"]]
        result = notify(events)
        self.assertEqual((result["emitted"], result["dedup_count"]), (["risk", "risk"], 1))
        self.assertFalse(result["real_trade"])

    def test_b_rules_have_unique_namespace_and_approved_source(self):
        path = ROOT / "06-第六阶段/6.3.7-B/54项正式条款及批准映射.csv"
        with path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len({r["namespace_id"] for r in rows}), 54)
        for r in rows:
            archive = (ROOT / r["archive_path"]).read_text(encoding="utf-8").splitlines()
            self.assertEqual(archive[int(r["source_line"])-1], f"- {r['original_id']}：{r['approved_text']}")
