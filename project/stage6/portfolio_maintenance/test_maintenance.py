"""Direct accounting, analytical, and archived behavior tests for A."""
from dataclasses import replace
import json
from unittest import TestCase

from .audit import legacy_probe, properties, verify_objective
from .engine import M4, METHODS, exact_buy_only, make_plan, minimum_new
from .run_a import ROOT, digest, fault, freeze_check
from .scenarios import A, case, definitions, synthetic
from .state import Cash, Position, Q, State, Target


class Maintenance(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {c.id:c for c in definitions()}

    def plan(self, id_, method, **kwargs):
        c = self.cases[id_]
        return make_plan(c.state,c.target,method,c.budget,**kwargs)

    def test_fixed_proportions_preserve_existing_exact_reference(self):
        p = self.plan("S01","M1")
        self.assertEqual(p.projection.after,(275,275,0))
        self.assertEqual(p.metrics,(0,0,0))

    def test_exact_critical_amount_and_ideal_gap(self):
        for key,reachable,extra in (("E01",False,1),("E02",True,0),("E03",True,0)):
            p = self.plan(key,"M2")
            self.assertEqual(exact_buy_only(p.basis),reachable)
            self.assertEqual(minimum_new(p.basis),extra)
            self.assertEqual(not any(p.metrics),reachable)
        self.assertEqual(self.plan("E01","M5").projection.sell,Q("1/2"))
        self.assertEqual(self.plan("E02","M1").projection.after,(900,500,0))

    def test_three_objectives_give_different_allocations(self):
        expected = {"M2":(0,0,100,0), "M4_L1":(20,0,80,0),
                    "M4_L2":(5,0,95,0),"M4_Linf":(Q("45/4"),0,Q("355/4"),0)}
        for m,trades in expected.items():
            p = self.plan("E04",m)
            self.assertEqual(p.projection.deltas,trades)
            if m in M4:
                self.assertEqual(verify_objective(p)["status"],"passed")
        a,b,c = [self.plan("E04",m).metrics for m in M4]
        self.assertEqual(a[0],b[0])
        self.assertEqual(c[2],b[2])
        self.assertLess(b[1],min(a[1],c[1]))

    def test_budget_and_cash_sources_and_non_mutation(self):
        c = self.cases["E13"]
        p = self.plan("E13","M2")
        self.assertIs(p.original,c.state)
        self.assertEqual(p.projection.used_old,0)
        self.assertEqual(p.projection.used_received,45)
        self.assertEqual(p.projection.free,105)
        self.assertEqual(p.projection.residual,0)
        self.assertEqual(c.state.cash,(Cash("old","old",50),Cash("received","received",100)))
        p = self.plan("E06","M2")
        self.assertEqual((p.projection.used_old,p.projection.used_received),(150,0))

    def test_cash_event_types_never_add_to_budget_twice(self):
        p = self.plan("E12","M4_L2")
        self.assertEqual(p.basis.total,1050)
        self.assertEqual((p.basis.free,p.basis.restricted,p.basis.pending),(100,50,120))
        self.assertEqual(p.basis.budget,100)
        self.assertEqual((p.projection.used_received,p.projection.used_old),(70,30))
        self.assertEqual(p.projection.free,0)
        self.assertEqual(sum(p.projection.after)+p.basis.restricted,1050)
        self.assertFalse(exact_buy_only(p.basis))
        self.assertIsNone(minimum_new(p.basis))

    def test_symmetric_ties_and_input_order_determinism(self):
        c = self.cases["E05"]
        changed = replace(c.state,positions=c.state.positions[::-1],cash=c.state.cash[::-1])
        for method in ("M2","M3",*M4):
            p = make_plan(changed,c.target,method)
            self.assertEqual(p.projection,self.plan("E05",method).projection)
            self.assertEqual(sorted(p.projection.deltas),[0,0,*[Q("100/3")]*3])

    def test_initialization_and_zero_funds(self):
        for method in METHODS:
            p = self.plan("E08",method)
            self.assertIsNone(p.metrics)
            self.assertEqual(p.projection.free,0)
        p = self.plan("E09","M1")
        self.assertEqual(p.projection.after,(150,150,0))
        self.assertEqual(p.metrics,(0,0,0))

    def test_zero_target_position_blocks_buy_only_precision(self):
        p = self.plan("E10","M4_L2")
        self.assertFalse(exact_buy_only(p.basis))
        self.assertIsNone(minimum_new(p.basis))
        self.assertNotEqual(p.metrics,(0,0,0))
        rebalance = self.plan("E10","M5")
        self.assertEqual(rebalance.projection.sell,100)
        self.assertEqual(rebalance.metrics,(0,0,0))

    def test_strategic_cash_transfer_is_not_security_order(self):
        p = self.plan("E11","M3")
        self.assertEqual(p.basis.strategic,80)
        self.assertEqual(p.projection.transfer,80)
        self.assertEqual(p.projection.after[-1],160)
        self.assertEqual(p.projection.free,0)
        self.assertEqual((p.projection.buy,p.projection.sell,p.projection.orders),(0,0,0))
        self.assertEqual(minimum_new(p.basis),100)

    def test_failure_and_malformed_solver_plan_retain_confirmed_cash(self):
        c = self.cases["E14"]
        for injected in (fault, lambda *_: (910,0,0), lambda *_: (-1,0,0),lambda *_: (float("nan"),0,0)):
            p = make_plan(c.state,c.target,"M4_L1",optimizer=injected)
            self.assertEqual(p.status,"failed_retained")
            self.assertEqual((p.projection.free,p.projection.used_received,p.projection.residual),(90,0,0))
            self.assertEqual(p.projection.after,p.basis.targetable)
            self.assertIs(p.original,c.state)

    def test_zero_budget_and_funded_sales_are_distinct(self):
        p = self.plan("E15","M4_L2")
        self.assertEqual((p.status,p.projection.free),("no_budget",200))
        rebalance = self.plan("E15","M5")
        self.assertEqual((rebalance.projection.sell,rebalance.projection.buy),(150,150))
        self.assertEqual(rebalance.projection.free,200)

    def test_all_invalid_inputs_return_raw_state_and_no_balance(self):
        for i in range(1,8):
            c = self.cases[f"F{i:02d}"]
            p = self.plan(c.id,"M2")
            self.assertEqual(p.status,"invalid_input")
            self.assertIs(p.original,c.state)
            self.assertIsNone(p.basis)
            self.assertIsNone(p.projection)
        self.assertEqual(make_plan(State((Position("red",-1,2),)),Target((("red",1),)),"M2").status,"invalid_input")

    def test_pending_and_locked_amount_effect(self):
        base = case("Z","counterexample",A,(50,50))
        before = make_plan(base.state,base.target,"M4_L1")
        locked = replace(base.state,cash=(Cash("l","locked",100),Cash("p","pending",200)))
        after = make_plan(locked,base.target,"M4_L1")
        self.assertEqual(before.metrics,(0,0,0))
        self.assertEqual(after.basis.total,200)
        self.assertEqual(after.metrics[0],1)
        self.assertEqual(after.status,"no_budget")

    def test_random_properties_and_prior_frozen_files(self):
        self.assertTrue(all(p["cash_conserved"] and p["scale_exact"] and p["extra_cash_dominance"]
                            for c in synthetic() for p in properties(c)))
        self.assertEqual(len(freeze_check()),27)

    def test_exact_cash_reconciliation_for_all_registered_valid_plans(self):
        for c in definitions():
            for method in METHODS:
                p = make_plan(c.state,c.target,method,c.budget,optimizer=fault) if c.fault else make_plan(c.state,c.target,method,c.budget)
                if p.basis is not None:
                    b,z = p.basis,p.projection
                    self.assertEqual(z.residual,0)
                    self.assertEqual(sum(z.after)+z.free+b.restricted,b.total)
                    self.assertGreaterEqual(z.free,0)
                    self.assertGreaterEqual(min(z.after),0)

    def test_legacy_no_incumbent_reproducer_is_isolated(self):
        p = legacy_probe()
        self.assertEqual((p["status"],p["returned"],p["expected"],p["solver_calls"]),
                         ("time_limit_no_solution",20,90,1))
        self.assertEqual(p["holdings"],p["original_holdings"])

    def test_public_result_integrity(self):
        out = ROOT/"project/results_stage6/portfolio_maintenance/A"
        manifest = json.loads((out/"manifest.json").read_text(encoding="utf-8"))
        for name,expected in manifest["result_sha256"].items():
            self.assertEqual(digest(out/name),expected)
