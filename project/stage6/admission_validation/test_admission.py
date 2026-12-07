from datetime import date, timedelta
from decimal import Decimal as D
from itertools import product
import unittest

import run
import budget
import cases
import market
from policy import (Clock, Contributions, MILESTONES, below_stage, capital_level, check_action,
                    fee_reason, product_assessment, stage_amount, stage_candidate,
                    strategy_budget, strategy_transition, safety_audit)


class ProductTests(unittest.TestCase):
    def test_public_candidate_does_not_grant_account_permission(self):
        x=cases.BASELINE
        self.assertEqual(check_action(x|dict(action="ordinary",account=None,permission="ordinary")),"account_unknown_or_denied")
        self.assertEqual(product_assessment("511010",{}),"conditional")

    def test_distinct_age_buy_and_sell(self):
        rows=budget.alternatives()
        x=next(x for x in rows if x["plan"]=="active_replace" and x["source_code"]=="007466"
               and x["pool"]==1500 and x["broker_floor"]==5 and x["entry_discount"]==1)
        self.assertEqual(x["max_held_lot_redemption_rate"],D(".015"))
        self.assertEqual(x["sale_cost"],D("3.375"))
        self.assertEqual(x["new_budget"],D("746.625"))
        self.assertEqual([D(part.split(":")[1]) for part in x["lot_costs"].split(" | ")],[D("1.125")]*3)
        self.assertIsNotNone(x["years_at_assumed_20bp"])

    def test_active_migration_cannot_use_non_equivalent_bond_automatically(self):
        closed=[x for x in budget.alternatives() if x["source_code"]=="511010" and x["plan"]=="active_replace"]
        self.assertFalse(any(x["preflight"]=="cash_schedule_and_authority_required" for x in closed))
        self.assertTrue(all(x["execution"]=="research_preflight_only" for x in closed))

    def test_pointwise_fee_boundaries_and_denominator(self):
        def test_one(x,cum=D("9")):
            return fee_reason(D(x),D(1000),cum,D(1000),D(2000))
        self.assertEqual(test_one(5),"within_synthetic_fee_contract")
        self.assertEqual(test_one("5.01"),"ticket_exception_required")
        self.assertEqual(test_one(10),"ticket_exception_required")
        self.assertEqual(test_one("10.01"),"ticket_hard_stop")
        self.assertEqual(test_one(5,D("10")),"within_synthetic_fee_contract")
        self.assertEqual(test_one(5,D("10.01")),"aggregate_hard_stop")
        self.assertEqual(fee_reason(D(6),D(1000),D(9),D(1000),D(1000),exception=True,improve=D(".005"),risk_ok=True),
                         "within_synthetic_fee_contract")
        self.assertEqual(fee_reason(None,D(1000),D(9),D(1000),D(1000)),"fee_unknown")

    def test_archived_and_additional_dividends(self):
        out=run.early_actions()
        self.assertTrue(all(r["match"] for r in out))
        self.assertEqual(sum(r["additional_to_prior_issuer_table"] for r in out),4)
        self.assertTrue(all(r["actual_time_of_day"]=="unknown" for r in out))

    def test_seven_scoped_product_pairs_and_anchors(self):
        comparisons, anchors, serialization=market.product_nav()
        self.assertEqual(len(comparisons),7)
        self.assertTrue(all(not x["live_substitution_ready"] for x in comparisons))
        self.assertTrue(all(x["paired_1session"]>=252 for x in comparisons if x["correlation"] is not None))
        self.assertTrue(any(x["within"] for x in anchors))
        self.assertEqual(len(serialization),5)
        self.assertTrue(all(r["at_display_precision"]=="match" for r in serialization))


class BudgetTests(unittest.TestCase):
    def test_independent_enumeration_s6_and_s7(self):
        marks=(D("2.37"),D("1.245"))
        for money,minimum,target in product((D(1000),D(7500)),(D(0),D(1),D(5)),(budget.SIDES[0][1],budget.SIDES[1][1])):
            quantities,values,costs,cash,_=budget.opening(marks,money,target,minimum,budget.SOFT)
            expected=[]
            for quote,weight in zip(marks,target,strict=True):
                q=100
                accepted=0
                while q*quote<=money*weight:
                    notional=q*quote
                    fee=max(minimum,notional*D(".0003"))+notional*D(".0002")
                    if notional+fee<=money*weight and fee*200<=notional:
                        accepted=q
                    q+=100
                expected.append(accepted)
            self.assertEqual(quantities,expected)
            self.assertEqual(sum(values)+sum(costs)+cash,money)

    def test_sell_then_buy_cannot_use_locked_proceeds(self):
        m=(D("2.37"),D("1.245"))
        before,after=budget.SIDES[0][1],budget.SIDES[1][1]
        base=budget.opening(m,D(7500),before,D(5),budget.SOFT)
        complete=budget.opposite(m,D(7500),base,after,D(5),"settled_in_scope")
        locked=budget.opposite(m,D(7500),base,after,D(5),"locked")
        unknown=budget.opposite(m,D(7500),base,after,D(5),"unknown")
        self.assertEqual(complete[0],"two_leg_direction_changed")
        self.assertEqual(locked[:3],("settlement_wait",0,0))
        self.assertEqual(unknown[:3],("settlement_or_permission_unknown",0,0))
        self.assertGreater(locked[-1],0)

    def test_strategy_aggregate_and_upper_equity_are_separate(self):
        self.assertEqual(strategy_budget(7,[(3,D(".05")),(4,D(".10"))],equity_after=D(".5")),"budget_scope_pass")
        self.assertEqual(strategy_budget(7,[(3,D(".06")),(4,D(".01"))],equity_after=D(".5")),"aggregate_budget_excess")
        self.assertEqual(strategy_budget(7,[(4,D(".15"))],equity_after=D(".51")),"equity_budget_excess")
        self.assertEqual(strategy_budget(5,[(3,D(".04"))],equity_after=D(".5")),"stage_ineligible")

    def test_migration_requires_funding_scope_and_cannot_generate_sale(self):
        rows=budget.stage_migrations()
        self.assertEqual(len(rows),72)
        self.assertTrue(all(r["sales"]==0 for r in rows))
        self.assertTrue(all(r["n_tickets"]==0 and r["authorized_budget"]==0 for r in rows if r["funding"]!="settled_in_scope"))
        self.assertTrue(any(r["n_tickets"] and r["l1_after"]<r["l1_before"] for r in rows))
        self.assertTrue(any(r["excluded_tickets"] for r in rows))

    def test_risk_proxy_independent_two_book_composition(self):
        paths=market.archived_paths()
        daily,summaries=market.risk_overlay(paths)
        day=next(iter(paths["A"]))
        sample=next(r for r in daily if r["date"]==day and r["dynamic_target"]==.15)
        expect=.7*float(paths["A"][day]["nav"])+.3*float(paths["E"][day]["nav"])
        self.assertAlmostEqual(sample["nav"],expect,places=8)
        self.assertTrue(all(x["base_equity_target"]==.5 for x in daily))
        self.assertTrue(all(x["n"]==len(paths["A"]) for x in summaries))
        self.assertTrue(any(x["excess_vs_sleeve"]>0 for x in daily if x["dynamic_target"]==.15))


class PolicyTests(unittest.TestCase):
    def test_exact_thresholds_and_dual_milestone(self):
        self.assertEqual([capital_level(n) for n in MILESTONES],list(range(1,9)))
        self.assertIsNone(stage_amount(None,50000))
        self.assertEqual(stage_amount(50000,49999),6)
        self.assertFalse(below_stage(D("40000"),7))
        self.assertTrue(below_stage(D("39999.99"),7))

    def test_authorization_and_amount_do_not_bypass_pools(self):
        self.assertEqual(stage_candidate(50000,50000,7,livelihood=1,reserve=1,planned_clear=False,
                                         maintainable=True,budget_ok=True),"higher_pool_priority")
        self.assertEqual(stage_candidate(50000,50000,7,livelihood=1,reserve=None,planned_clear=True,
                                         maintainable=True,budget_ok=True),"unknown_prerequisite")
        state=cases.BASELINE|dict(action="activate_stage",permission="activate_stage",stage_eligible=True,stable=False)
        self.assertEqual(check_action(state),"stage_requirements_unmet")

    def test_known_holiday_and_missing_are_different(self):
        c=Clock()
        start=date(2025,1,1)
        self.assertEqual(c.observe(start,True),(False,0))
        self.assertEqual(c.observe(start+timedelta(days=29),True,"closure"),(False,29))
        self.assertEqual(c.observe(start+timedelta(days=30),True),(True,30))
        c.observe(start+timedelta(days=31),True,"missing")
        self.assertEqual(c.observe(start+timedelta(days=32),True),(False,0))
        with self.assertRaises(ValueError):
            c.observe(start,True)

    def test_emergency_and_ordinary_wait_priority(self):
        rows={r["id"]:r for r in cases.joint()}
        self.assertEqual(rows["J15"]["observed"],"immediate_safety_review")
        self.assertEqual(rows["J18a"]["observed"],"synthetic_only")
        self.assertEqual(rows["J23"]["observed"],"cash_not_available_for_this_request")
        self.assertEqual(rows["J25"]["observed"],"replacement_net_improvement_unverified")
        self.assertTrue(all(x["observed"]==x["expected"] for x in rows.values()))
        self.assertTrue(all(not x["real_order"] for x in rows.values()))

    def test_scoped_strategy_activation_and_recovery(self):
        not_qualified=cases.BASELINE|dict(action="activate_strategy",permission="activate_strategy",strategy="budget_scope_pass")
        self.assertEqual(check_action(not_qualified),"strategy_ineligible")
        self.assertEqual(check_action(not_qualified|{"level_qualified":True}),"synthetic_only")
        recovery=cases.BASELINE|dict(action="resume",permission="resume",stage_eligible=True,from_downgrade=True,stable=False)
        self.assertEqual(check_action(recovery),"stage_requirements_unmet")
        with self.assertRaises(ValueError):
            check_action(cases.BASELINE | {"action":"unsupported_action"})

    def test_version_and_source_of_events_are_part_of_qualification(self):
        rows={r["id"]:r for r in cases.strategy_cases()}
        self.assertEqual(rows["C-08"]["observed"],"event_evidence_insufficient")
        self.assertEqual(rows["C-09"]["observed"],"event_evidence_insufficient")
        self.assertEqual(rows["C-10"]["observed"],"synthetic_upgrade")
        self.assertTrue(all(x["observed"]==x["expected"] for x in rows.values()))

    def test_future_event_does_not_enter_review(self):
        start,end=date(2023,1,1),date(2024,1,1)
        events=[("a","shadow","v1",end),("b","shadow","v1",end+timedelta(days=1))]
        self.assertEqual(strategy_transition(2,3,frozen=True,months_since=start,today=end,
                                             events=events,version="v1",approved=True),"event_evidence_insufficient")

    def test_duplicate_funding_and_exit_retain_H(self):
        b=Contributions()
        self.assertEqual(b.record("in","enter_investment",D(500)), "recorded")
        self.assertEqual(b.record("in","enter_investment",D(500)), "duplicate_rejected")
        b.record("out","leave_investment",D(50))
        b.record("gain","investment_pnl",D(200))
        self.assertEqual((b.high,b.net,b.savings),(500,450,0))
        self.assertEqual(b.record("pending","enter_investment",D(100),confirmed=False),"source_unknown_pending")
        self.assertTrue(b.unknown)

    def test_audit_detects_known_violations_and_preserves_unknown(self):
        observed=cases.injections()
        statuses={r["id"]:r["status"] for r in observed}
        self.assertEqual(sum(v=="violation" for v in statuses.values()),11)
        self.assertEqual(statuses["V07"],"external_anomaly_isolated")
        self.assertEqual(statuses["V08"],"unknown")
        self.assertEqual(statuses["V15"],"unknown")
        self.assertEqual(safety_audit([{"id":"new","event":"observed_fill","overrun":True,"retained":True}])[0]["reason"],
                         "overrun_not_isolated")

    def test_all_clauses_are_present_and_approve_nothing(self):
        rows=cases.evidence(run.TASK)
        self.assertEqual(len(rows),107)
        self.assertEqual([sum(r["clause"].startswith(x) for r in rows) for x in "BCD"],[39,32,36])
        self.assertTrue(all(r["evidence_anchor"] and r["final_user_approval"]=="pending" for r in rows))

    def test_frozen_baseline_and_A_protected(self):
        old=run.protected()
        self.assertEqual(len(old),66)
        self.assertTrue(all(x["match"] for x in old))


if __name__=="__main__":
    unittest.main()
