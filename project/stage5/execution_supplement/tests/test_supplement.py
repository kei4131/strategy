from hashlib import sha256
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.capital.allocation import allocate, charges, legal_delta
from stage5.capital.config import Fees
from stage5.capital.ledger import Tape
from stage5.capital.market import load_research_market, orders_for
from stage5.execution.engine import Target, configured_orders, run
from stage5.execution_supplement.audit import decomposed_pnl
from stage5.execution_supplement.entries import Setup, entry_targets, horizon_rows
from stage5.execution_supplement.execution import event_pair, execute_delays, relative_metrics
from stage5.execution_supplement.ledger import shares_for, simulate, weight_error


def market(n=10, opens=None, closes=None, halted=(), splits=None, dividends=None):
    o = np.tile([2.,3.], (n,1)) if opens is None else np.asarray(opens)
    c = o.copy() if closes is None else np.asarray(closes)
    sp = np.ones((n,2)) if splits is None else np.asarray(splits)
    div = np.zeros((n,2)) if dividends is None else np.asarray(dividends)
    return Tape(pd.bdate_range("2020-01-27",periods=n),o,c,sp,div,
                ~np.isin(np.arange(n),halted),np.flatnonzero(((sp!=1)|(div!=0)).any(axis=1)))


class SupplementTests(unittest.TestCase):
    def test_integer_position_and_fee_cash_balance(self):
        tape=market()
        v=simulate(tape,{0:Target(.75,.25)},capital=1000,lot=100,fees=Fees(5,3,2))
        self.assertTrue((v.shares % 100 == 0).all())
        self.assertTrue((v.cash>=0).all())
        self.assertAlmostEqual(v.nav[0],1000-v.commission[0]-v.slippage[0])
        self.assertAlmostEqual(v.steps[0]["error"],weight_error(v.asset_weights(tape)[0],np.array([.75,.25])))

    def test_not_enough_for_lot_then_next_target_can_fill(self):
        p=np.tile([4.,5.],(10,1))
        p[4:]=[2.,3.]
        v=simulate(market(opens=p),{0:Target(1,0),4:Target(1,0,3)},
                   capital=250,lot=100,fees=Fees(5,3,2))
        self.assertEqual(v.steps[0]["legs"],0)
        self.assertEqual(v.steps[0]["blocked_legs"],1)
        self.assertEqual(v.steps[1]["growth_shares"],100)

    def test_actual_weight_and_previous_target_distinct_and_no_future(self):
        tape=market()
        previous=np.tile([.62,.38],(10,1))
        commands={1:Target(.75,.25,0),7:Target(.25,.75,6)}
        known=entry_targets(tape,commands,previous,4)
        self.assertAlmostEqual(known["B"][4].growth,.62)
        self.assertAlmostEqual(known["C"][4].growth,.75)
        self.assertNotIn(4,known["A"])
        previous[4:]=[1,0]
        self.assertEqual(known,entry_targets(tape,commands,previous,4))
        self.assertTrue(all(x=={7:commands[7]} for x in entry_targets(tape,commands,previous,7).values()))

    def test_nested_horizons_right_censor_and_wait_reason(self):
        p=np.tile([4.,5.],(75,1))
        tape=market(n=75,opens=p)
        v=simulate(tape,{5:Target(1,0,4)},capital=250,lot=100)
        z=list(horizon_rows(tape,Setup(250,0,"down"),0,v,np.ones(75),v,False))
        self.assertEqual((z[0]["observed"],z[0]["waiting_for_target_sessions"],z[0]["waiting_with_target_sessions"]),(60,5,55))
        self.assertTrue(z[0]["complete"])
        self.assertFalse(z[1]["complete"])
        self.assertTrue(np.isnan(z[1]["return_total"]))
        self.assertEqual(z[1]["observed"],75)

    def test_cash_interest_order_is_causal_and_does_not_double_count(self):
        prices=np.array([[2.,3.],[2.,3.],[4.,3.]])
        tape=market(3,opens=prices)
        v=simulate(tape,{1:Target(1,0,0)},capital=1000,annual_cash=.03,fees=Fees(0,0,0))
        r=(1.03**(1/252)-1)
        np.testing.assert_allclose(v.interest,[0,1000*r,0],atol=1e-9)
        self.assertAlmostEqual(v.nav[-1],2000*(1+r))

    def test_raw_cash_dividend_begins_earning_next_session(self):
        dividend=np.zeros((4,2))
        dividend[1,0]=.10
        v=simulate(market(4,dividends=dividend),{0:Target(1,0)},lot=100,capital=200,
                   fees=Fees(0,0,0),annual_cash=.02)
        self.assertEqual(v.interest[1],0.)
        self.assertAlmostEqual(v.cash[1],10.)
        self.assertAlmostEqual(v.interest[2],10*(1.02**(1/252)-1))

    def test_zero_cash_replicates_original_both_frozen_paths(self):
        _,adjusted,marks,manifest=load_research_market()
        tape=Tape.read(adjusted.assign(growth_split=1,dividend_split=1,growth_dividend=0,dividend_dividend=0))
        for name,table in orders_for(adjusted,marks,manifest).items():
            if name in ("rotation_75","rotation_100"):
                queue=configured_orders(adjusted,table)
                a=run(tape,queue)[0]
                b=simulate(tape,queue)
                np.testing.assert_allclose(a.nav,b.nav,rtol=1e-10,atol=1e-7)
                np.testing.assert_allclose(b.interest,0.)

    def test_full_target_reuses_both_allocators(self):
        held=np.array([100,200])
        p=np.array([4.,3.])
        w=np.array([.75,.25])
        for name in ("down","min_error"):
            np.testing.assert_array_equal(shares_for(held,p,550,w,Fees(5,3,2),100,name),
                                          allocate(held,p,550,w,Fees(5,3,2),100,name))

    def test_cash_target_minimization_matches_full_feasible_grid(self):
        rng=np.random.default_rng(53)
        for _ in range(40):
            held=rng.integers(0,5,2)*100+np.array([0,13])
            p=rng.uniform(1,6,2)
            cash=float(rng.uniform(50,2500))
            fee=Fees(5,3,2)
            w=rng.dirichlet([2,2,2])[:2]
            wealth=cash+held@p
            optimal=shares_for(held,p,cash,w,fee,100,"min_error")

            def after(q):
                delta=(q-held)*p
                left=cash-delta.sum()-sum(charges(abs(delta),fee)).sum()
                if left < -1e-8:
                    return np.inf
                return weight_error(q*p/(q@p+left),w)

            brute=min(after(np.array([i,j])) for i in range(int(wealth/p[0])+1)
                if legal_delta(held[0],i,100) for j in range(int(wealth/p[1])+1)
                if legal_delta(held[1],j,100))
            self.assertAlmostEqual(after(optimal),brute,places=11)

    def test_delay_one_event_and_skip_halts_across_month(self):
        tape=market(halted=(3,4))
        original={2:Target(.75,.25,1),8:Target(.25,.75,7)}
        s,details=execute_delays(tape,original,{2:1})
        self.assertEqual(list(s),[5,8])
        self.assertEqual(s[8],original[8])
        self.assertEqual(tape.dates[details[2][1]].month,2)

    def test_delay_cancel_only_after_new_confirmed_and_sample_end(self):
        tape=market()
        s,d=execute_delays(tape,{1:Target(.75,.25,0),5:Target(.25,.75,4)},{1:4})
        self.assertEqual(list(s),[5])
        self.assertEqual(d[1][0],"superseded")
        s,d=execute_delays(tape,{1:Target(.75,.25,0),5:Target(.25,.75,4)},{1:3,5:9})
        self.assertEqual(list(s),[4])
        self.assertEqual(d[5][0],"past_sample_end")

    def test_pair_clone_from_same_shares_and_cash(self):
        tape=market()
        plans={1:Target(.75,.25,0),4:Target(.25,.75,3)}
        whole=simulate(tape,plans)
        clone=(whole.shares[3],whole.cash[3])
        ref=simulate(tape,plans,start=4,opening_state=clone)
        trial=simulate(tape,plans,start=4,opening_state=clone,duration=3)
        np.testing.assert_allclose(ref.nav,whole.nav[4:])
        rows,trace=event_pair(tape,plans[4],4,3,ref,trial)
        self.assertEqual(rows[0]["observed"],3)
        self.assertAlmostEqual(trace.target_exposure_difference.iloc[2],0.)
        self.assertAlmostEqual(sum(clone[0]*tape.closes[3])+clone[1],whole.nav[3])

    def test_q_floor_differs_from_peak_drawdown(self):
        x=relative_metrics(np.array([1.2,1.05,.9,.8,1.1]))
        self.assertAlmostEqual(x["worst_relative_loss"],-.2)
        self.assertAlmostEqual(x["relative_mdd"],.8/1.2-1)
        self.assertEqual(x["longest_behind"],2)

    def test_old_holdings_overnight_and_new_intraday_reconcile(self):
        op=np.array([[2.,3.],[4.,3.],[2.,6.]])
        cl=np.array([[2.,3.],[4.,4.],[3.,9.]])
        tape=market(3,opens=op,closes=cl)
        v=simulate(tape,{0:Target(1,0),2:Target(0,1,1)},fees=Fees(0,0,0))
        night,day,fee,pnl,_=decomposed_pnl(tape,v)
        self.assertAlmostEqual(night[2],-100000)
        self.assertAlmostEqual(day[2],50000)
        self.assertAlmostEqual(night[2]+day[2]-fee[2],pnl[2])

    def test_future_perturbation_leaves_prior_ledger_stable(self):
        old=market()
        new=old.opens.copy()
        new[6:]*=[3,4]
        plan={2:Target(.75,.25,1),6:Target(.25,.75,5)}
        a=simulate(old,plan,duration=3,policy="replace")
        b=simulate(market(opens=new),plan,duration=3,policy="replace")
        np.testing.assert_allclose(a.nav[:6],b.nav[:6])
        self.assertEqual([s for s in a.steps if s["session"]<6],[s for s in b.steps if s["session"]<6])

    def test_constructed_target_conflict_both_policy_paths(self):
        tape=market()
        commands={1:Target(.75,.25,0),2:Target(.25,.75,1)}
        lock=simulate(tape,commands,duration=3,policy="lock")
        update=simulate(tape,commands,duration=3,policy="replace")
        self.assertEqual([s["requested"] for s in lock.steps],[1,1,1,2,2,2])
        self.assertEqual([s["requested"] for s in update.steps],[1,2,2,2])

    def test_protected_original_5_3_and_prior_artifacts(self):
        p=Path(__file__).with_name("protected_prior_sha256.json")
        snapshot=json.loads(p.read_text("utf-8"))
        self.assertGreaterEqual(len(snapshot["files"]),355)
        self.assertEqual([key for key,h in snapshot["files"].items()
                          if sha256((ROOT.parent/key).read_bytes()).hexdigest()!=h],[])
