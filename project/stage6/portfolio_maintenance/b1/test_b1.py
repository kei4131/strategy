"""Financial accounting, discrete-domain and failed-closed plan tests."""
from dataclasses import replace
import json
import unittest

from ..run_a import digest, freeze_check
from ..state import Q
from . import contract as c, oracle, run, scenarios as s
from .planner import make_plan


class DiscreteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases={x.id:x for x in s.registered()}

    def plan(self,id_,method):
        return run.injected(self.cases[id_],method)

    def test_exact_integer_fee_boundary(self):
        self.assertEqual(self.plan("G-below","R5").projection.tickets,())
        p=self.plan("G-exact","R5").projection
        t=p.tickets[0]
        self.assertEqual((t.shares,t.value,t.fee,t.price_loss),(100,Q("124.5"),5,Q(".0249")))
        self.assertEqual((p.paid,p.residual),(Q("129.5249"),0))
        self.assertEqual(c.economics(s.etf("red","toy",1),Q(10),20).fee,6)

    def test_zero_trade_no_cost_minimum_not_deducted(self):
        for method in ("R0","R4","R5"):
            p=self.plan("G-fee",method).projection
            self.assertEqual((p.fees,p.price_loss,p.paid,p.residual),(0,0,0,0))
            self.assertEqual(p.free,self.plan("G-fee","R0").context.basis.free)

    def test_purchase_paid_and_value_have_different_meaning(self):
        p=self.plan("S03","R5")
        q=p.projection
        self.assertEqual(q.paid,100)
        self.assertEqual(q.tickets[0].value,Q(100)/Q("1.004"))
        self.assertEqual(q.total,p.context.basis.total-q.fees-q.price_loss)
        self.assertEqual(q.metrics[0],sum(abs(v/q.total-w) for v,w in
                 zip((*q.holdings,q.strategic),p.context.basis.weights,strict=True))+
                 (q.free+p.context.basis.restricted)/q.total)
        self.assertNotEqual(q.metrics[0],q.proxy)

    def test_unknown_channel_and_authorization(self):
        self.assertEqual(self.plan("E-auth","R1").status,"missing_budget")
        self.assertEqual(self.plan("E-auth","R1").projection.free,50)
        self.assertEqual(self.plan("E-conditional","R5").projection.tickets,())
        self.assertEqual(self.plan("E-unknown","R5").projection.tickets,())
        x=self.cases["E-auth"]
        out=make_plan(x.state,x.target,x.tools,c.Authority(51,True),"R1")
        self.assertEqual(out.status,"invalid_budget")
        self.assertEqual(out.projection.free,50)

    def test_unavailable_cash_not_in_budget_and_duplicates_rejected(self):
        l=self.plan("E-locked","R5")
        self.assertEqual((l.context.basis.budget,l.context.basis.restricted),(15,47))
        self.assertLessEqual(l.projection.paid,15)
        p=self.plan("E-pending","R5")
        self.assertEqual((p.context.basis.pending,p.context.basis.free,p.projection.paid),(70,0,0))
        duplicate=self.plan("E-duplicate","R5")
        self.assertEqual(duplicate.status,"invalid_input")
        self.assertIsNone(duplicate.projection)
        self.assertIs(duplicate.original,self.cases["E-duplicate"].state)

    def test_fund_payment_minimum_and_exact_amount_quantum(self):
        fund=s.fund("short","007364",s.source_tools()[0],10,step=".01")
        self.assertEqual(c.maximum_buy(fund,Q(1),Q("9.999")),0)
        self.assertEqual(c.maximum_buy(fund,Q(1),Q("10.009")),1000)
        t=c.economics(fund,Q(1),1000)
        self.assertEqual((t.cash,t.value),(10,Q(10)/Q("1.004")))
        with self.assertRaises(c.InvalidPlan):
            c.economics(fund,Q(1),1000.5)

    def test_missing_or_fractional_etf_holdings_and_embedded_fee_guard(self):
        x=self.cases["G-exact"]
        holdings=tuple(replace(p,units=Q("1.5")) if p.asset=="red" else p for p in x.state.positions)
        p=make_plan(replace(x.state,positions=holdings),x.target,x.tools,x.authority,"R5")
        self.assertEqual(p.status,"invalid_input")
        with self.assertRaises(ValueError):
            replace(x.tools[0],pricing="execution_already_embedded")
        u=replace(x.tools[0],price_deviation=0,pricing="execution_already_embedded")
        self.assertEqual(c.economics(u,Q(1),1).price_loss,0)

    def test_r1_and_r3_isolate_budgets_and_r2_skips_blocked(self):
        for method in ("R1","R3"):
            self.assertFalse(self.plan("G-exact",method).projection.tickets)
        self.assertEqual(self.plan("G-exact","R4").projection.tickets[0].steps,1)
        p=self.plan("E-blocked","R2")
        self.assertEqual([t.asset for t in p.projection.tickets],["growth"])
        self.assertGreater(p.projection.free,0)

    def test_equal_L1_and_different_order_counts_under_zero_cost(self):
        a0=self.plan("E04-Z","R2").projection
        b=self.plan("E04-Z","R3").projection
        self.assertEqual(a0.metrics[0],b.metrics[0])
        self.assertEqual((len(a0.tickets),len(b.tickets)),(1,2))
        self.assertLess(self.plan("E04-C","R4").projection.metrics[1],
                        self.plan("E04-C","R2").projection.metrics[1])

    def test_buy_sell_settlement_gate_and_no_over_sell(self):
        self.assertEqual(self.plan("E-settle","R6").status,"sales_gate_closed")
        p=self.plan("E-r6","R6")
        self.assertGreater(p.projection.proceeds,0)
        self.assertLessEqual(p.projection.paid,p.context.basis.budget+p.projection.proceeds)
        self.assertEqual(p.projection.residual,0)
        with self.assertRaises(c.InvalidPlan):
            c.evaluate(p.context,(-999,0,0),allow_sales=True)

    def test_mixed_plans_account_exactly_without_mutating_input(self):
        for id_ in ("S01","S03","S07","E04-F","E-r6"):
            scenario=self.cases[id_]
            raw=scenario.state
            for method in ("R1","R2","R3","R4","R5","R6"):
                plan=self.plan(id_,method)
                p,b=plan.projection,plan.context.basis
                self.assertIs(plan.original,raw)
                self.assertEqual(p.residual,0)
                self.assertEqual(sum(p.holdings)+p.strategic+p.free+b.restricted,p.total)
                self.assertEqual(p.total,b.total-p.fees-p.price_loss)

    def test_complete_oracle_proxy_and_actual(self):
        for name in ("G-below","G-exact","E04-F","V-dual","V-three","V-proxy-gap"):
            plan=self.plan(name,"R5")
            status,_,_=run.verify_enum(self.cases[name],plan)
            self.assertEqual(status["status"],"passed")
        p=self.plan("V-proxy-gap","R5")
        _, alternatives=oracle.enumerate_alternatives(p.context)
        self.assertLess(min(x.l1 for x in alternatives),p.projection.metrics[0])

    def test_failure_status_and_budget_validation(self):
        for label,status in run.EXPECTED_FAULT.items():
            p=self.plan("X-"+label,"R5")
            self.assertEqual(p.status,status)
            self.assertEqual(p.projection.residual,0)
            if label!="timeout_valid":
                self.assertEqual(p.projection.free,90)
                self.assertEqual(p.projection.tickets,())
        p=self.plan("X-overspend","R5")
        self.assertIn("Exact fees",p.reason)
        q=self.plan("X-unexpected","R5")
        self.assertTrue(q.audit["requires_investigation"])
        self.assertEqual(q.audit["error_type"],"KeyError")

    def test_determinism_and_repeat_valid_incumbent_status(self):
        a0=self.plan("E04-F","R5")
        b=self.plan("E04-F","R5")
        self.assertEqual((a0.status,a0.projection),(b.status,b.projection))
        self.assertEqual(self.plan("X-timeout_valid","R5").status,"time_limit_incumbent")

    def test_exact_configuration_and_frontier_includes_hold(self):
        p=self.plan("E-exact","R5")
        self.assertEqual(p.projection.metrics,(0,0,0))
        _, choices=oracle.enumerate_alternatives(self.plan("E04-F","R5").context)
        efficient=oracle.frontier(choices)
        self.assertTrue(any(not a.paid for a in efficient))
        self.assertTrue(any(a.paid and a.orders for a in efficient))

    def test_release_digests_and_frozen_inputs(self):
        f=s.ROOT/"project/results_stage6/portfolio_maintenance/B1"
        m=json.loads((f/"manifest.json").read_text(encoding="utf-8"))
        for name,expected in m["files"].items():
            self.assertEqual(digest(f/name),expected)
        self.assertEqual(len(freeze_check()),27)
