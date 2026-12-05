from dataclasses import replace
from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd

from stage5.capital.config import Fees
from portfolio_rebalancing.allocator import LOT, candidates, fractional, integer_external, nominal_target, purchase
from portfolio_rebalancing.analysis import independent_replay, risk_result, summary, xirr
from portfolio_rebalancing.inputs import Tape, checked_inputs, STUDY_ROOT
from portfolio_rebalancing.ledger import Book, Case, deposit_allocation, execute, issue_units, play

def synthetic(prices=None,trade=True,halt=False,dividend=False,monthly_cash=False):
    dates=pd.to_datetime(["2024-01-31","2024-02-01","2024-02-02","2024-02-05","2024-02-06","2024-02-07"])
    price=np.array(prices if prices is not None else [[10.]*4]*len(dates),float)
    tradable=np.ones_like(price,dtype=bool)
    if halt:
        tradable[1,3]=False
    signals={1:SimpleNamespace(signal_date=dates[0],reason="growth",target_growth=.75,target_dividend=.25)} if trade else {}
    event=[("account_bound",.3,"test","test")]
    return Tape(dates,price.copy(),price,tradable,np.ones_like(price),signals,
          {"R1":{0},"R2":set(),"R3":set()},frozenset({1}) if monthly_cash else frozenset(),
          {0:event} if dividend else {},{1:event} if dividend else {},
          {2:event} if dividend else {},False,np.where(tradable,price,np.nan))

class Core(unittest.TestCase):
    def test_ideal_full_restores_target_and_does_not_create_nav(self):
        q=np.array([3000.,3000.,1000.,2000.])
        p=np.array([14.,10.,10.,10.])
        c=np.array([1000.,1000.,3000.])
        z=np.zeros(3)
        w=np.array([.25,.25,.5])
        book=Book(c.copy(),q.copy())
        prior=book.module_values(p).sum()
        plan=fractional(q,p,c,z,w,Fees(0,3,2))
        journal=[]
        fee,_,_=execute(book,plan,p,np.ones(4,dtype=bool),Case("i","C"),{},[],journal,pooled=True)
        np.testing.assert_allclose(book.module_values(p)/book.module_values(p).sum(),w)
        self.assertAlmostEqual(prior-fee,book.module_values(p).sum())
        self.assertAlmostEqual(sum(a["amount"] for a in journal),0.)

    def test_stock_bond_retains_relative_equity_sleeves(self):
        tgt=nominal_target(np.array([60.,15.,25.]),np.array([.25,.25,.50]),"stock_bond")
        np.testing.assert_allclose(tgt,[.4,.1,.5])

    def test_external_funding_does_not_reset_direction_or_clock(self):
        t=synthetic()
        r=play(t,Case("x","C",rule="R1",mode="full"))
        x=pd.DataFrame(r.targets)
        out=x[x.event.eq("external")].iloc[0]
        self.assertEqual(out.direction,"growth")
        self.assertEqual(out.last_internal,1)

    def test_collision_internal_first_and_same_mix(self):
        t=synthetic()
        result=play(t,Case("x","C",rule="R1",mode="full"))
        seq=[r["event"] for r in result.targets if r["i"]==1]
        self.assertEqual(seq,["internal","external"])
        z=result.daily.iloc[1]
        self.assertAlmostEqual(z.shares_rotation_growth/(z.shares_rotation_growth+z.shares_rotation_dividend),.75)

    def test_waiting_module_stays_cash_when_resized(self):
        t=synthetic(trade=False)
        r=play(t,Case("x","C",rule="R1",mode="full"))
        after=r.daily.iloc[1]
        self.assertGreater(after.c_rotation,0.)
        self.assertEqual(after.shares_rotation_growth,0.)
        self.assertEqual(after.shares_rotation_dividend,0.)

    def test_flow_units_continuous(self):
        u=issue_units(12.,24.,6.)
        self.assertEqual((24+6)/u,24/12)
        r=play(synthetic(trade=False,monthly_cash=True),Case("sim","A","theory",10000,
                    minimum=0,rounding="down",deposit=500,funding="D0"))
        self.assertAlmostEqual(r.daily.nav.iloc[-1],10500.)
        np.testing.assert_allclose(r.daily.unit_nav,1.,atol=1e-12)

    def test_roundtrip_commission_counted_once(self):
        r=play(synthetic(),Case("x","C",rule="R1",mode="full"))
        t=pd.DataFrame(r.trades)
        self.assertAlmostEqual((t.commission+t.slippage).sum(),r.daily.fees.sum())
        self.assertAlmostEqual(r.daily.nav.iloc[-1]+r.daily.fees.sum(),100000.)

    def test_threshold_prior_close_and_no_lookahead(self):
        levels=[[10]*4,[10,15,15,10],[10,15,15,10],[10,15,15,10],[10]*4,[10]*4]
        first=play(synthetic(levels,trade=False),Case("x","A",rule="R4",mode="full"))
        later=[x[:] for x in levels]
        later[-1][2]=99.
        second=play(synthetic(later,trade=False),Case("x","A",rule="R4",mode="full"))
        a=next(x for x in first.targets if x["event"]=="external")
        self.assertEqual(a["i"],2)
        self.assertLess(a["signal_date"],a["date"])
        pd.testing.assert_frame_equal(first.daily.iloc[:-1],second.daily.iloc[:-1])

    def test_halt_defers_external_and_excludes_orders(self):
        t=synthetic(halt=True)
        r=play(t,Case("x","C",rule="R1",mode="full"))
        event=next(x for x in r.targets if x["event"]=="external")
        self.assertEqual(event["i"],2)
        self.assertTrue(all(x["asset"]!="511010" for x in r.trades if x["i"]==1))

    def test_dividend_receivable_locked_then_released(self):
        r=play(synthetic(trade=False,dividend=True),Case("x","A",minimum=5,rounding="down"))
        f=r.daily
        self.assertGreater(f.receivable.iloc[1],0)
        self.assertGreater(f.locked.iloc[2],0)
        self.assertEqual(f.locked.iloc[3],0)
        self.assertAlmostEqual(f.c_bond.iloc[1],f.c_bond.iloc[2])
        self.assertGreater(f.c_bond.iloc[3],f.c_bond.iloc[2])

    def test_odd_lots_and_round_buys(self):
        self.assertIn(0,candidates(105,0,"min_error"))
        self.assertIn(5,candidates(105,12,"min_error"))
        self.assertNotIn(150,candidates(100,155,"min_error"))

    def test_same_day_equity_buy_cannot_be_resold(self):
        q=np.array([100.,100.,0.,0.])
        p=np.array([10.]*4)
        target=np.array([.15,.15,.70])
        zero=np.zeros(3)
        allowed=np.array([0.,100.,0.,0.])
        plan=integer_external(q,p,zero,zero,target,Fees(5,3,2),"min_error",sellable=allowed)
        self.assertEqual(plan.quantity[0],100.)
        self.assertLessEqual(plan.quantity[1],100.)

    def test_debt_threshold_blocks_too_small_account(self):
        p=[[10,10,10,116.667]]*6
        r=play(synthetic(p,trade=False),Case("small","A","raw",10000,minimum=5,rounding="min_error"))
        self.assertEqual(r.daily.shares_bond.max(),0)
        self.assertTrue(r.targets[0]["debt_blocked"])
        self.assertAlmostEqual(r.daily.c_bond.iloc[0],5000.)

    def test_minimum_fee_is_in_the_budget(self):
        q=np.zeros(4)
        p=np.array([10.]*4)
        c=np.array([0.,1002.,0.])
        a=purchase(q,p,c,np.zeros(3),[1],Fees(5,3,2),"min_error")
        b=purchase(q,p,c,np.zeros(3),[1],Fees(0,3,2),"min_error")
        self.assertEqual(a.quantity[2],0)
        self.assertEqual(b.quantity[2],100)
        self.assertEqual(a.min_fee_omitted,1)

    def test_netting_keeps_virtual_positions_and_shares_one_market_leg(self):
        q=np.array([0.,400.,0.,400.])
        p=np.array([10.]*4)
        c=np.zeros(3)
        w=np.array([.25,.25,.5])
        plan=fractional(q,p,c,c,w,Fees(0,3,2),net=True)
        book=Book(c.copy(),q.copy())
        tx=[]
        fee,gross,market=execute(book,plan,p,np.ones(4,dtype=bool),Case("net","C",net=True),
                                 {},tx,[],pooled=True)
        self.assertEqual(fee,0.)
        self.assertAlmostEqual(market,0.)
        self.assertGreater(gross,0.)
        self.assertAlmostEqual(book.shares[1]+book.shares[2],q[1]+q[2])
        self.assertEqual(len(tx),2)

    def test_weight_error_includes_retained_uninvested_cash(self):
        q=np.zeros(4)
        p=np.array([2.,3.,4.,116.667])
        c=np.array([500.,500.,1000.])
        w=c/c.sum()
        a=integer_external(q,p,c,np.zeros(3),w,Fees(5,3,2),"down")
        b=integer_external(q,p,c,np.zeros(3),w,Fees(5,3,2),"min_error")
        self.assertLessEqual(b.error,a.error+1e-9)
        self.assertEqual(b.quantity[3],0)
        self.assertGreater(b.cash[2],0)

    def test_funding_deficits_proportional_to_known_shortfall(self):
        dw=deposit_allocation(np.array([.25,.25,.5]),np.array([50.,10.,40.]),20.,"D1")
        np.testing.assert_allclose(dw,[0.,10.,10.])
        self.assertEqual(dw.sum(),20.)

    def test_twr_xirr_and_unit_drawdown_ignore_principal_transfer(self):
        t=synthetic(trade=False,monthly_cash=True)
        c=Case("sim","A","theory",10000,minimum=0,rounding="down",deposit=500,funding="D0")
        r=play(t,c)
        stats=summary(r,c)
        self.assertAlmostEqual(stats["twr"],0.)
        self.assertAlmostEqual(stats["xirr"],0.)
        self.assertAlmostEqual(stats["mdd"],0.)
        self.assertEqual(stats["net_contributions"],10500.)

    def test_no_funding_control_keeps_d2_decision_clock(self):
        t=synthetic(trade=False,monthly_cash=True)
        early=t.closes.copy()
        early[0,2]=16.
        t=replace(t,closes=early)
        c=Case("matched","A","raw",10000,mode="full",minimum=5,rounding="down",funding="D2")
        r=play(t,c)
        self.assertEqual(r.daily.flow.sum(),0.)
        x=next(a for a in r.targets if a["event"]=="external")
        self.assertEqual(x["i"],1)
        self.assertEqual(x["trigger"],"funding_threshold")
        self.assertEqual(x["signal_date"],t.dates[0])

    def test_risk_covariance_sums_after_fee_and_dividend(self):
        p=[[10,10,10,10],[15,9,9,10],[15,12,12,10],[15,10,10,10],[12,9,9,10],[15,11,11,10]]
        r=play(synthetic(p,dividend=True),Case("x","C",rule="R1",mode="full"))
        xr,_=risk_result(r.daily,100000,False)
        self.assertAlmostEqual(xr.relative.sum(),1.)
        self.assertAlmostEqual(xr.variance_contribution.sum(),r.daily["return"].var())

    def test_daily_balance_and_independent_replay(self):
        p=[[10,10,10,10],[15,9,9,10],[15,12,12,10],[15,10,10,10],[12,9,9,10],[15,11,11,10]]
        t=synthetic(p,dividend=True,monthly_cash=True)
        c=Case("sim","C","raw",10000,"R0","full",5,"min_error",False,500,"D2")
        r=play(t,c)
        self.assertLess(abs(r.daily.check_error).max(),1e-7)
        self.assertLess(independent_replay(t,c,r).max_abs_error.max(),1e-7)

class Frozen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tapes,cls.manifest,cls.pre_base,cls.pre_risk=checked_inputs()

    def test_frozen_protection(self):
        self.assertEqual(self.manifest["strategy_version"],"rotation-75-stage3-frozen-v1")
        self.assertEqual((len(self.pre_base),len(self.pre_risk)),(20,31))

    def test_natural_drift_reproduces_archived_values(self):
        for basis,scope,f in (("economic","etf_main","etf_daily.csv.gz"),("theory","theory_main","theory_daily.csv.gz")):
            expected=pd.read_csv(STUDY_ROOT/f).query("scenario==@scope and group=='C'")
            case=Case("approved","C",basis)
            got=play(self.tapes[basis],case).daily
            np.testing.assert_allclose(got.nav,expected.nav,atol=1e-7,rtol=0.)

if __name__=="__main__":
    unittest.main()
