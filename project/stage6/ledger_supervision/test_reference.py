"""Registered replay and focused checks for evidence and replay boundaries."""
from fractions import Fraction
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .nav import nav
from .policy import coverage, observation, cooling
from .run import RESULTS, dispatch, replay
from .verify import verify


CASE_PATH = Path(os.environ.get("LEDGER_SUPERVISION_CASES",RESULTS/"preregistered_cases.json"))


class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {r["id"]:r for r in json.loads(CASE_PATH.read_bytes())["cases"]}

    def data(self, key):
        return json.loads(json.dumps(self.cases[key]["input"]))

    def test_lock_and_independent_verifier_reject_an_altered_result(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)/"results.json"
            generated = replay(CASE_PATH)
            output.write_text(json.dumps(generated),encoding="utf-8")
            self.assertEqual(sum(verify(CASE_PATH,output).values()),43)
            generated["results"][0]["actual"]["decision"] = "safeguards_met"
            output.write_text(json.dumps(generated),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"R01-01"):
                verify(CASE_PATH,output)

    def test_no_need_confirmation_cannot_be_inferred_from_zero(self):
        data = self.data("R01-06")
        data["items"]["special"]["no_need_proof"]["reconciliation"] = "pending"
        self.assertEqual(coverage(**data)["decision"],"undetermined")

    def test_unknown_receipt_preserves_last_known_value_but_not_spendable_amount(self):
        result = dispatch("operation",self.data("R02-06"))
        self.assertEqual(result["ledger"]["free"],120)
        self.assertEqual(result["ledger"]["balance_status"],"last_confirmed_pending")
        self.assertIsNone(result["ledger"]["operable_free"])
        self.assertFalse(result["precheck"]["executed"])

    def test_confirmed_overdraft_fee_is_retained_and_isolated(self):
        data = self.data("R02-03")
        data["raw"][-1]["amount"] = "50"
        result = dispatch("operation",data)
        self.assertIn("F",result["ledger"]["recorded"])
        self.assertEqual(result["ledger"]["raw_records"][-1]["amount"],"50")
        self.assertIsNone(result["ledger"]["free"])
        self.assertEqual(result["ledger"]["isolation"],["F"])
        self.assertIn("ordinary_fee_cap",result["audit"]["by_id"]["F"])

    def test_dedup_and_late_correction_preserve_both_views(self):
        result = dispatch("operation",self.data("R02-07"))
        self.assertIsNone(result["historical"]["free"])
        self.assertEqual(result["ledger"]["free"],20)
        self.assertEqual(result["ledger"]["duplicates"],1)
        self.assertEqual(result["ledger"]["raw_records"][0]["amount"],"130")
        self.assertEqual(result["ledger"]["effective_records"][0]["amount"],"100")

    def test_actual_audit_uses_event_time_version(self):
        data = self.data("R02-01")
        original = self.data("A03")
        data["authorizations"] = self.data("R02-05")["authorizations"]
        data["request"]["rule"] = "V2"
        data["rules"] = original["rules"]
        data["raw"][0]["at"] = "2026-11-12T09:00:00Z"
        result = dispatch("operation",data)
        self.assertEqual(result["precheck"]["state"],"blocked")
        self.assertEqual(result["audit"]["by_id"]["T"],[])

    def test_new_interval_can_be_accounted_for_without_clearing_old_risk(self):
        state = nav(self.data("N01-01")["events"])
        self.assertEqual(state["full_return"],None)
        self.assertEqual(state["normal_add_status"],"paused")
        self.assertEqual(state["completed"][0]["DD"],Fraction(1,5))
        op = self.data("A04")
        op["request"]["risk_review"] = "pending" if state["review_pending"] else "clear"
        self.assertEqual(dispatch("operation",op)["precheck"]["reason"],"risk_review")

    def test_unverified_observation_claim_does_not_satisfy_the_clock(self):
        result = observation(kind="upgrade",start="2026-10-01",end="2026-10-31",
                             scope="S2",rule="upgrade-30d",unit="calendar_day",
                             observations=[],claim_days=30)
        self.assertEqual(result["state"],"evidence_missing")
        self.assertEqual(len(result["gaps"]),31)

    def test_no_lookahead_in_observation_cutoff(self):
        data = self.data("E03-02")
        data["cutoff"] = "2026-10-31T11:59:59Z"
        result = dispatch("observe",data)
        self.assertEqual(result["gaps"],["2026-10-31"])
        self.assertEqual(result["state"],"evidence_missing")

    def test_cooling_treats_timezones_as_instants(self):
        result = cooling("major_change",
                         [{"kind":"register","at":"2026-11-10T20:00:00+08:00","ref":"intent"}],
                         "2026-11-11T11:59:59Z")
        self.assertEqual(result["state"],"waiting")
        self.assertFalse(result["operation_authorized"])

    def test_rule_rewrite_is_not_a_valuation_correction(self):
        data = self.data("N03-01")
        data["corrections"][0]["patch"]["rule"] = "retroactive-rule"
        result = dispatch("rebuild",data)
        self.assertEqual(result["before"]["Q"],result["after"]["Q"])
        self.assertIsNone(result["first_affected"])
        self.assertNotIn("rule",result["after"]["recorded_events"][1])

    def test_sell_proceeds_not_available_before_actual_settlement(self):
        data = self.data("A04")
        data["opening"].update(free="0",units="2")
        data["raw"][0].update(side="sell",units="2")
        data["request"].update(side="sell",units="2")
        data["authorizations"][0]["side"] = "sell"
        without = dict(data,raw=[data["raw"][0]])
        self.assertEqual(dispatch("operation",without)["ledger"]["free"],0)
        after = dispatch("operation",data)
        self.assertEqual(after["ledger"]["free"],100)
        self.assertEqual(after["audit"]["funds"]["free"],100)
        self.assertIsNone(after["ledger"]["withdrawable"])


if __name__=="__main__":
    unittest.main()
