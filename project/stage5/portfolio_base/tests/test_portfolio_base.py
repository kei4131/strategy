import json
from dataclasses import replace
from datetime import date
import unittest

import numpy as np
import pandas as pd

from portfolio_base.audit import reserve_rotation
from portfolio_base.engine import (ActionAccount, ALLOCATIONS, CAPITAL, COSTED, FREE, VALUES,
           check_weight_reconciliation, instant, mix, rotation, static_shares, theory_static)
from portfolio_base.inputs import (A, B, load, recent_target_entry, share_prices, theory_inputs)
from portfolio_base.metrics import compare, module_attribution, performance, rolling
from portfolio_base.run import selected_open
from src.config import ROOT
from stage5.capital.market import verify_manifest
from stage5.portfolio_contract.ledger import Dividend, amount

FIRST=pd.Timestamp("2025-01-02")
DATES=pd.DatetimeIndex(["2025-01-02","2025-01-03","2025-01-06","2025-01-07","2025-01-08","2025-01-09"])
EVENT=Dividend("D1","511010",date(2025,1,2),date(2025,1,3),date(2025,1,6),date(2025,1,7),amount(10))

def markets():
    return pd.DataFrame(dict(date=DATES,tradable=True,growth_open=[1,2,3,4,5,6],
                  growth_close=[1,2,3,4,5,6],dividend_open=[1,.9,.8,1.1,1.2,1.1],
                  dividend_close=[1,.9,.8,1.1,1.2,1.1]))

def orders():
    return pd.DataFrame(dict(date=[DATES[1],DATES[4]],signal_date=[DATES[0],DATES[3]],
                   reason=["growth","dividend"],target_growth=[.75,.25],target_dividend=[.25,.75]))

def asset(values,missing=()):
    df=pd.DataFrame({"open":values,"close":values},index=DATES).drop(pd.to_datetime(list(missing)))
    return share_prices(df,DATES,missing)

def setup():
    m=markets()
    r=rotation(m,orders(),fees=COSTED)
    d=static_shares(asset([100]*6),"512890",(),{},start=FIRST)
    b=static_shares(asset([100,100,90,90,90,90]),"511010",((EVENT,"test","test"),),{},start=FIRST)
    return r,d,b

class PortfolioTests(unittest.TestCase):
    def test_allocations(self):
        for i,w in enumerate(ALLOCATIONS.values()):
            self.assertEqual(sum(w),1.)
            self.assertEqual(w[2],.50)
            self.assertEqual(w[0],i/8)

    def test_zero_rotating_capital(self):
        r=rotation(markets(),orders(),capital=0)
        self.assertTrue(r.trades.empty)
        d,_,t,_=mix(setup(),ALLOCATIONS["A"],scenario="case",plan="A")
        self.assertFalse(t.module.eq("rotation").any())
        self.assertEqual(d.waiting.max(),0.)

    def test_initial_allocations_no_free_gain(self):
        z=pd.Series(1.,index=DATES)
        sleeves=tuple(theory_static(z,code,key) for code,key in
                      (("g","growth"),("d","dividend"),("b","bond")))
        for name,w in ALLOCATIONS.items():
            f,_,_,_=mix(sleeves,w,scenario="synthetic",plan=name)
            np.testing.assert_allclose(f.nav,CAPITAL)

    def test_module_nav_and_securities(self):
        p,m,_,_=mix(setup(),ALLOCATIONS["C"],scenario="case",plan="C")
        np.testing.assert_allclose(m.groupby(level=0).nav.sum(),p.nav)
        np.testing.assert_allclose(p[list(VALUES[:-1])].sum(axis=1)-p.liabilities,p.nav)

    def test_same_security_consolidates(self):
        p,m,_,_=mix(setup(),ALLOCATIONS["C"],scenario="case",plan="C")
        date=DATES[-1]
        self.assertGreater(m.loc[date].query("module=='rotation'").dividend.iloc[0],0)
        self.assertGreater(m.loc[date].query("module=='static_red'").dividend.iloc[0],0)
        self.assertAlmostEqual(p.at[date,"dividend"],m.loc[date].dividend.sum())

    def test_rotation_does_not_rebalance_outer_modules(self):
        p,m,t,_=mix(setup(),ALLOCATIONS["C"],scenario="case",plan="C")
        self.assertEqual(pd.DatetimeIndex(t.loc[t.module.ne("rotation"),"date"].unique()).tolist(),[FIRST])
        self.assertNotAlmostEqual(m.loc[DATES[-1]].query("module=='bond'").actual_weight.iloc[0],.5)

    def test_dynamic_ideal_scale(self):
        r=rotation(markets(),orders())
        direct=rotation(markets(),orders(),capital=12500)
        np.testing.assert_allclose(r.daily*.125,direct.daily,atol=1e-8)
        np.testing.assert_allclose(r.trades.commission*.125,direct.trades.commission)

    def test_initial_fee_counted_once(self):
        f=static_shares(asset([100]*6),"512890",(),{},start=FIRST)
        self.assertAlmostEqual(f.daily.nav.iloc[0]+f.trades.commission.sum()+f.trades.slippage.sum(),CAPITAL)
        g,_,trade,_=mix(setup(),ALLOCATIONS["C"],scenario="case",plan="C")
        self.assertAlmostEqual(g.commission.sum()+g.slippage.sum(),trade.commission.sum()+trade.slippage.sum())

    def test_single_dividend_and_credit_no_increase(self):
        b=static_shares(asset([100,100,90,90,90,90]),"511010",((EVENT,"test","test"),),{},start=FIRST,fees=FREE)
        np.testing.assert_allclose(b.daily.nav,CAPITAL)
        self.assertEqual(b.daily.at[DATES[2],"receivable"],10000)
        self.assertEqual(b.daily.at[DATES[3],"locked"],10000)
        self.assertEqual(b.daily.at[DATES[4],"ordinary"],10000)
        self.assertEqual(b.events.stage.tolist(),["record_close","receivable","credited_locked","available"])

    def test_unsettled_and_receivable_cannot_buy(self):
        b=ActionAccount("B",positions={"511010":100})
        snap=b.snapshot_entitlement(EVENT,instant(DATES[1],15))
        b.accrue_dividend(EVENT,snap,instant(DATES[2],9,30))
        with self.assertRaises(ValueError):
            b.buy("511010",1,90)
        with self.assertRaises(ValueError):
            b.accrue_dividend(EVENT,snap,instant(DATES[2],9,30))
        b.settle_dividend(EVENT,instant(DATES[3],23,59),[instant(d,9,30) for d in DATES])
        with self.assertRaises(ValueError):
            b.buy("511010",1,90)
        b.release_spendable(instant(DATES[4],9,30))
        b.buy("511010",1,90)
        self.assertEqual(b.positions["511010"],101)

    def test_joint_reconciliation_allows_debt_and_rejects_double_cash(self):
        w=dict.fromkeys(VALUES,0.)
        w.update(growth=.55,dividend=.35,ordinary=.20,liabilities=.10)
        check_weight_reconciliation(1,**w)
        with self.assertRaises(ValueError):
            check_weight_reconciliation(1,**(w|{"waiting":.2}))

    def test_entitlement_bound_even_when_account_names_match(self):
        b=ActionAccount("same",positions={"511010":100})
        c=ActionAccount("same",positions={"511010":70})
        s=b.snapshot_entitlement(EVENT,instant(DATES[1],15))
        for account,event in ((c,EVENT),(b,replace(EVENT,asset="511520")),(b,replace(EVENT,event_id="other"))):
            with self.assertRaises(ValueError):
                account.accrue_dividend(event,s,instant(DATES[2],9,30))

    def test_halt_mark_stays_without_execution(self):
        stopped=asset([1,2,3,4,5,6],missing=[DATES[0]])
        normal=asset([1,2,3,4,5,6])
        self.assertTrue(pd.isna(stopped.iloc[0].raw_open))
        self.assertEqual(selected_open({"one":stopped,"two":normal},DATES,("one","two")),DATES[1])
        after=asset([1,2,3,4,5,6],missing=[DATES[2]])
        self.assertEqual(after.iloc[2].valuation,2.)
        self.assertFalse(after.iloc[2].tradable)
        self.assertEqual(len(after),len(DATES))

    def test_split_keeps_value_in_base_shares(self):
        p=asset([100,100,50,50,50,50])
        s=static_shares(p,"512890",(),{DATES[2]:2},start=FIRST,fees=FREE)
        np.testing.assert_allclose(s.daily.nav,CAPITAL)
        self.assertEqual(s.daily.shares.iloc[2],2*s.daily.shares.iloc[1])

    def test_theory_executes_at_later_close_and_takes_only_later_exposure(self):
        o=orders().iloc[:1]
        r=rotation(markets(),o,fees=FREE,close_only=True)
        self.assertAlmostEqual(r.daily.nav.iloc[1],CAPITAL)
        self.assertAlmostEqual(r.daily.nav.iloc[2],CAPITAL*(.75*3/2+.25*.8/.9))
        with self.assertRaises(ValueError):
            rotation(markets(),o.assign(signal_date=DATES[1]),fees=FREE,close_only=True)

    def test_future_prices_do_not_change_prior_execution_or_pnl(self):
        a=rotation(markets(),orders())
        p=markets()
        p.loc[p.date.ge(DATES[-1]),["growth_open","growth_close"]]*=50
        b=rotation(p,orders())
        pd.testing.assert_frame_equal(a.daily.iloc[:-1],b.daily.iloc[:-1])
        pd.testing.assert_frame_equal(a.trades,b.trades)

    def test_recent_target_is_strictly_prior_and_shared(self):
        o=orders()
        p,last=recent_target_entry(o,DATES[3])
        self.assertEqual(last,DATES[1])
        self.assertEqual(p.iloc[0].signal_date,DATES[1])
        self.assertEqual(p.iloc[0].date,DATES[3])
        self.assertEqual(p.iloc[0].reason,"copy_previous_executed_target")
        self.assertTrue(recent_target_entry(o,DATES[0])[0].equals(o))
        self.assertEqual(recent_target_entry(o,DATES[4])[0].iloc[0].reason,"dividend")

    def test_drawdown_relative_and_recovery(self):
        f=pd.Series([90.,110.,77.,110.,99.,115.],index=DATES)
        s=performance(f,100.)
        self.assertAlmostEqual(s["mdd"],-.30)
        self.assertEqual(s["peak"],DATES[1])
        self.assertEqual(s["trough"],DATES[2])
        self.assertEqual(s["recovered"],DATES[3])
        x=compare(pd.DataFrame({"nav":f}),pd.DataFrame({"nav":100.},index=DATES),s,s)
        self.assertAlmostEqual(x["worst_relative_loss"],-.23)
        self.assertAlmostEqual(x["relative_mdd"],-.30)
        self.assertEqual(x["time_behind"],3)

    def test_attribution(self):
        f,m,_,_=mix(setup(),ALLOCATIONS["C"],scenario="c",plan="C")
        base,mb,_,_=mix(setup(),ALLOCATIONS["A"],scenario="c",plan="A")
        parts=module_attribution(m,mb,f.nav)
        self.assertAlmostEqual(sum(x["net_pnl"] for x in parts),f.nav.iloc[-1]-CAPITAL)
        self.assertAlmostEqual(sum(x["incremental_pnl"] for x in parts),f.nav.iloc[-1]-base.nav.iloc[-1])

    def test_rolling_censors_incomplete_and_keeps_prior_nav(self):
        dates=pd.date_range("2020-01-01",periods=270,freq="B")
        base=pd.Series(CAPITAL,index=dates)
        curve=pd.Series(CAPITAL*1.001**np.arange(1,271),index=dates)
        r=rolling(curve,base)
        good=r[r.complete]
        self.assertEqual(len(good),2)
        np.testing.assert_allclose(good.relative_return,1.001**252-1)
        self.assertTrue(r.loc[~r.complete,"relative_return"].isna().all())

    def test_decimal_independent_matches_engine(self):
        f=reserve_rotation(markets(),orders(),CAPITAL,.0005)
        g=rotation(markets(),orders())
        np.testing.assert_allclose(f.nav,g.daily.nav,atol=1e-8)
        np.testing.assert_allclose(f.cost,g.daily.commission+g.daily.slippage,atol=1e-8)

    def test_frozen_unmodified(self):
        self.assertEqual(verify_manifest()["strategy_version"],"rotation-75-stage3-frozen-v1")
        from hashlib import sha256
        current=json.loads((B/"manifest.json").read_text("utf-8"))
        for name,expected in current["module_sha256"].items():
            self.assertEqual(sha256((ROOT/"stage5/portfolio_contract"/name).read_bytes()).hexdigest(),expected)
        a=json.loads((A/"data_audit_manifest.json").read_text("utf-8"))
        for name,expected in a["derived_sha256"].items():
            self.assertEqual(sha256((A/name).read_bytes()).hexdigest(),expected)

class HistoricalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=load()

    def test_main_and_short_counts_and_execution_start(self):
        d=self.data
        m=d.raw["159915"].tradable&d.raw["512890"].tradable&d.raw["511010"].tradable
        s=(m&d.raw["511520"].tradable).loc["2022-10-25":]
        self.assertEqual((len(m),int(m.sum()),len(s),int(s.sum())),(1910,1908,999,999))
        self.assertEqual(d.orders.date.min(),pd.Timestamp("2019-05-13"))

    def test_future_index_change_does_not_move_signals_or_orders_of_past(self):
        from src.market_data import load_dated_csv
        p=load_dated_csv(ROOT/"results_stage5/mechanism/index_series.csv")
        debt=load_dated_csv(A/"market/cb_gov_3_5.csv").close
        perturb=pd.Timestamp("2024-01-02")
        p.loc[perturb:,["growth_price","dividend_total"]]*=5
        _,_,orders_i=theory_inputs(p,debt)
        original=self.data.theory_orders
        pd.testing.assert_frame_equal(orders_i[orders_i.date.lt(perturb)],original[original.date.lt(perturb)])

if __name__=="__main__":
    unittest.main()
