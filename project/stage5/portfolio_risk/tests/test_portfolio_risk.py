from dataclasses import replace
import unittest

import numpy as np
import pandas as pd

from portfolio_risk.phases import (active_phase_samples, by_clock, drawdown_attribution, phase_labels,
                                   style_diagnostic, without_phase)
from portfolio_risk.pnl import (PARTS, SOURCE, asset_returns, load, module_returns, reconcile,
                                stock_pnl, validate_source)
from portfolio_risk.run import matching_etf_theory
from portfolio_risk.stats import (actual_covariance, causal_scale, condition_labels, correlations,
                                  equirisk, merged_bond, rolling_covariance, static_covariance)

D=pd.date_range("2025-01-01",periods=6)
def s(x):
    return pd.Series(x,index=D)
def toy():
    old=pd.DataFrame(0.,index=D,columns=PARTS)
    new=old.copy()
    old["growth"]=[0,5,10,-3,6,3]
    new["dividend"]=[0,5,-5,1,-2,10]
    new["cost"]=[0,0,-1,0,0,-1]
    dollars=old.sum(axis=1)+new.sum(axis=1)
    nav=100_000+dollars.cumsum()
    lag=nav.shift(1,fill_value=100_000)
    r=dollars/lag
    return dict(old=old,new=new,nav=nav,prior=lag,r=r,bottom=(old+new).div(lag,axis=0))

class Core(unittest.TestCase):
    def test_static_sums_and_annual_risk(self):
        a=pd.DataFrame({"stock":[.03,-.025,.04,-.03],"bond":[-.004,.002,-.002,.003]})
        t=static_covariance(a,pd.Series({"stock":.5,"bond":.5}))
        self.assertAlmostEqual(t.absolute.sum(),t.volatility.iloc[0])
        self.assertAlmostEqual(t.relative.sum(),1.)
        self.assertLess(t.loc[t.component.eq("bond"),"relative"].iloc[0],0.)

    def test_zero_static_and_dynamic_variance(self):
        a=pd.DataFrame({"stock":[0.,0.,0.],"cash":[0.,0.,0.]})
        t=static_covariance(a,pd.Series({"stock":.5,"cash":.5}))
        self.assertTrue(t.relative.isna().all())
        self.assertEqual(t.absolute.sum(),0)
        d=actual_covariance(a,a.stock)
        self.assertTrue(d.relative.isna().all())
        self.assertEqual(d.variance_contribution.sum(),0)

    def test_dynamic_sums_and_negative(self):
        contributions=pd.DataFrame({"stock":[-.03,.04,.05,-.04],"bond":[.003,-.004,-.005,.004]})
        r=contributions.sum(axis=1)
        t=actual_covariance(contributions,r)
        self.assertAlmostEqual(t.variance_contribution.sum(),r.var())
        self.assertLess(t.loc[t.component.eq("bond"),"relative"].iloc[0],0)
        self.assertAlmostEqual(t.relative.sum(),1.)
        with self.assertRaises(AssertionError):
            actual_covariance(contributions,r+.002)

    def test_rolling_contribution_and_correlation_dont_see_future(self):
        idx=pd.date_range("2019-01-01",periods=100)
        a=pd.DataFrame({"growth":np.sin(np.arange(len(idx))),"bond":np.cos(np.arange(len(idx)))},index=idx)
        mutated=a.copy()
        mutated.loc[idx[80]:,"bond"]*=9
        got=[rolling_covariance(x,x.sum(axis=1),[60]) for x in (a,mutated)]
        pd.testing.assert_frame_equal(got[0].query("date < @idx[80]"),got[1].query("date < @idx[80]"))
        t=[correlations(x,[("growth","bond")],meta={})[1][0] for x in (a,mutated)]
        pd.testing.assert_frame_equal(t[0].loc[t[0].date<idx[80]],t[1].loc[t[1].date<idx[80]])

    def test_causal_scaler_is_lagged_bounded_and_cash_zero(self):
        idx=pd.date_range("2020-01-01",periods=140)
        a=pd.DataFrame({"A":np.sin(np.arange(len(idx)))*.01,"B":np.cos(np.arange(len(idx)))*.02,
                        "cash":0.},index=idx)
        b=a.copy()
        b.loc[idx[125]:,"B"]*=200
        m=causal_scale(a)
        n=causal_scale(b)
        self.assertTrue(m.iloc[:120].isna().all().all())
        self.assertTrue(m.iloc[120:].ge(0).all().all() and m.iloc[120:].le(1).all().all())
        pd.testing.assert_frame_equal(m.iloc[:126],n.iloc[:126])
        self.assertTrue(m.cash.iloc[120:].eq(1).all())

    def test_equal_risk_expost_matches_target(self):
        a=pd.DataFrame({"A":[-.01,.01,-.02,.01],"B":[-.02,.02,-.04,.02]})
        t,_=equirisk(a)
        row=t.query("group=='B' and diagnostic=='expost_A'").iloc[0]
        self.assertAlmostEqual(row.multiplier_mean,.5)
        self.assertAlmostEqual(row.volatility,a.A.std()*np.sqrt(252))

    def test_conditions_and_tail_ties(self):
        asset=pd.DataFrame(dict(growth=s([-.2,.03,-.015,-.05,.02,.02]),
                                dividend=s([-.1,-.06,.02,-.04,.02,.01]),
                                bond=s([.01,.02,.03,.04,.05,np.nan])))
        eq,dd,_,c=condition_labels(asset)
        self.assertTrue(c["both_down"].equals(D[[0,3]]))
        self.assertTrue(c["equal_worst_10pct"].equals(D[[0]]))
        self.assertIn(D[0],c["equal_drawdown_10pct"])
        self.assertNotIn(D[-1],c["all"])

    def test_etf_old_and_new_shares_are_separated(self):
        o=s([10,12,15,21,21,22])
        c=s([10,13,16,20,21,23])
        hold=s([2,0,3,0,0,0])
        tab=stock_pnl(o,c,s([1]*6),hold,close_execution=False)
        self.assertEqual(tab.old.iloc[2],2*(15-13))
        self.assertEqual(tab.new.iloc[2],5*(16-15))
        self.assertEqual(tab.marked.iloc[2],5*16)

    def test_theory_old_holding_earns_execution_day(self):
        o=s([10,12,15,21,21,22])
        hold=s([2,0,3,0,0,0])
        tab=stock_pnl(o,o,s([1]*6),hold,close_execution=True)
        self.assertEqual(tab.old.iloc[2],2*(15-12))
        self.assertEqual(tab.new.iloc[2],0)
        self.assertEqual(tab.marked.iloc[2],5*15)

    def test_split_and_stale_mark_do_not_create_pnl(self):
        close=s([100,100,50,50,51,52])
        p=stock_pnl(close,close,s([1,1,2,1,1,1]),s([1,0,0,0,0,0]),close_execution=False)
        self.assertEqual(p.old.iloc[2],0.)
        self.assertEqual(p.marked.iloc[2],100.)

    def test_phase_piecewise_math_and_exclusion(self):
        r=toy()
        old,new=phase_labels(D,pd.DataFrame({"reason":["growth","dividend"]},index=D[[1,4]]))
        focus=new.iloc[1]
        a,b,_=by_clock(r)
        phase=active_phase_samples(r,old.eq(focus),new.eq(focus))
        self.assertAlmostEqual(phase.sum(axis=1).loc[D[1]],b.loc[D[1]])
        self.assertAlmostEqual(phase.sum(axis=1).loc[D[4]],a.loc[D[4]])
        clean=without_phase(r,(old,new),focus,close_only=False)
        self.assertEqual(clean.index.tolist(),D[[0,1,4,5]].tolist())
        self.assertAlmostEqual(clean.loc[D[1]],a.loc[D[1]])
        self.assertAlmostEqual(clean.loc[D[4]],b.loc[D[4]])

    def test_identifies_pnl_at_initial_peak(self):
        r=toy()
        r["old"].loc[D[0],"growth"]=-10.
        r["nav"]=100_000+(r["old"]+r["new"]).sum(axis=1).cumsum()
        t=pd.DataFrame(drawdown_attribution(r,"x","E"))
        self.assertEqual(t.peak.iloc[0],"pre_start")
        self.assertAlmostEqual(t.pnl.sum(),-10.)

    def test_match_requires_both_interval_boundaries(self):
        a=pd.DataFrame({"growth":1.,"dividend":1.,"bond":1.},index=D)
        b=a.drop(D[2])
        q=matching_etf_theory(a,b)
        self.assertFalse(q.analysis_included.loc[D[3]])
        self.assertTrue(q.analysis_included.loc[D[4]])

class Frozen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive=load()

    def test_existing_stage_hashes_and_certified_outputs(self):
        self.assertEqual(len(validate_source()),20)

    def test_exact_halts_and_post_halt_intervals(self):
        p=asset_returns(self.archive,"etf_main")
        for asset,day,next_date in (("growth","2021-02-08","2021-02-09"),
                                     ("dividend","2021-10-22","2021-10-25")):
            self.assertTrue(pd.isna(p["strict"].loc[day,asset]))
            self.assertTrue(pd.isna(p["strict"].loc[next_date,asset]))
            self.assertEqual(p["endpoint_sessions"].loc[next_date],2)
            self.assertAlmostEqual(p["carry"].loc[day,asset],0.)
        self.assertEqual(len(p["strict"].dropna()),1905)
        self.assertEqual(len(asset_returns(self.archive,"same_period_511520")["strict"].dropna()),998)

    def test_actual_pnl_and_cross_sleeve_red_etf(self):
        q=reconcile(self.archive,"etf_main","C")
        self.assertLess(q["engine_residual"],2e-7)
        old=q["legs"].loc["old"].groupby("date").dividend.sum()
        new=q["legs"].loc["new"].groupby("date").dividend.sum()
        np.testing.assert_allclose(old+new,q["bottom"].dividend*q["prior"],atol=1e-8)
        np.testing.assert_allclose(q["module"].sum(axis=1),q["r"],atol=1e-12)
        np.testing.assert_allclose(style_diagnostic(self.archive,"etf_main",q).sum(axis=1),q["r"],atol=1e-12)

    def test_same_period_bond_keeps_same_dynamic_path(self):
        a=module_returns(self.archive,"same_period_511010").rotation
        b=module_returns(self.archive,"same_period_511520").rotation
        pd.testing.assert_series_equal(a,b)
        self.assertEqual(len(a),999)

if __name__=="__main__":
    unittest.main()
