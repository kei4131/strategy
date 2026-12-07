"""Numeric unit checks and optional integration assertions on a fresh run."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd

from stage5.portfolio_base.engine import Sleeve, empty_sleeve_frame
from . import protocol as pr
from .engine import (drawdown, eligible_intervals, fixed_covariance, ideal_book,
                     metrics, require_weights, returns_path, rebalance_points)
from .replay import combine
from .run import overseas

SUMMARY = os.getenv("B2_TEST_SUMMARY")


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.dates=pd.to_datetime(["2023-12-28","2023-12-29","2024-01-02","2024-01-03","2024-01-04"])
        self.levels=pd.DataFrame(dict(D=[100,120,120,100,150],G=[100,80,100,100,130],
                                      C=[1,1,1,1,1]),index=self.dates)

    def test_all_registered_weights(self):
        for t in pr.design()[0]:
            require_weights(t.weights)
        for w in pr.REPLAY_IDS.values():
            require_weights(w)
        for w in ([.7,.2],[-.1,1.1],[np.nan,1]):
            with self.assertRaises(ValueError):
                require_weights(w)

    def test_single_asset_and_cash(self):
        a=ideal_book(self.levels,[1,0,0],"M2")[0].nav
        c=ideal_book(self.levels,[0,0,1],"M2")[0].nav
        np.testing.assert_allclose(a,[100000,120000,120000,100000,150000])
        np.testing.assert_allclose(c,100000.)

    def test_drift_manual_three_assets(self):
        f,values,pnl=ideal_book(self.levels,[.3,.5,.2],"M1")
        np.testing.assert_allclose(values.iloc[1],[36000,40000,20000])
        np.testing.assert_allclose(f.nav,[100000,96000,106000,100000,130000])
        np.testing.assert_allclose(pnl.iloc[-1],[15000,15000,0])

    def test_rebalance_uses_next_close_and_conserves_cash(self):
        self.assertEqual(rebalance_points(self.dates,"M2"),{3})
        w=[.3,.5,.2]
        a,values,_=ideal_book(self.levels,w,"M2")
        self.assertAlmostEqual(a.nav.iloc[3],100000.)
        np.testing.assert_allclose(values.iloc[3],[30000,50000,20000])
        self.assertEqual(a.trade_count.iloc[2],0)
        # Second fixture has meaningful drift on the authorized execution day.
        b=self.levels.copy()
        b.loc[self.dates[3],"D"]=140
        f,values,pnl=ideal_book(b,w,"M2")
        self.assertAlmostEqual(f.nav.iloc[3],112000)
        self.assertAlmostEqual(values.iloc[3].D,33600)
        self.assertAlmostEqual(pnl.iloc[3].sum(),6000.)

    def test_missing_points_and_broken_intervals_fail(self):
        z=self.levels.copy()
        z.iloc[2,0]=np.nan
        with self.assertRaises(ValueError):
            ideal_book(z,[1,0,0],"M1")
        x=pd.DataFrame(dict(start=self.dates[[0,2]],end=self.dates[[1,3]],v=[.1,.2]))
        with self.assertRaisesRegex(ValueError,"discontinuous"):
            returns_path(x)

    def test_documented_bridge_carries_move_but_is_not_a_daily_return(self):
        dates=self.dates[[0,2,3]]
        level=pd.DataFrame({"D":[100,90,99]},index=dates)
        book,*_=ideal_book(level,[1.],"M1")
        np.testing.assert_allclose(book.nav,[100000,90000,99000])
        self.assertEqual(eligible_intervals(dates,self.dates,"daily").tolist(),[False,False,True])

    def test_weekly_gap_is_not_one_period(self):
        d=pd.to_datetime(["2024-01-05","2024-01-12","2024-01-26"])
        self.assertEqual(eligible_intervals(d,self.dates,"weekly").tolist(),[False,True,False])

    def test_drawdown_and_recovery(self):
        s=pd.Series([99,109,70,108,111],index=self.dates)
        x=drawdown(s,100)
        self.assertAlmostEqual(x["mdd"],70/109-1)
        self.assertEqual(x["peak"],s.index[1])
        self.assertEqual(x["trough"],s.index[2])
        self.assertEqual(x["recovered"],s.index[4])
        self.assertTrue(drawdown(s.iloc[:-1],100)["censored"])

    def test_covariance_shares_and_zero_cash(self):
        d=self.levels.pct_change().iloc[1:]
        variance,shares=fixed_covariance(d,[.4,.6,0])
        self.assertAlmostEqual(variance,(.4*d.D+.6*d.G).var())
        self.assertAlmostEqual(shares.sum(),1)
        b,v,p=ideal_book(self.levels,[0,0,1],"M1")
        s,_,_=metrics(b,v,p,np.array([False,True,True,True,True]),"daily",self.dates)
        self.assertEqual(s["vol"],0)
        self.assertTrue(np.isnan(s["sharpe"]))

    def test_realized_attribution_reconciles_after_weights_drift(self):
        b,v,p=ideal_book(self.levels,[.3,.5,.2],"M1")
        s,_,a=metrics(b,v,p,np.array([False,True,True,True,True]),"daily",self.dates)
        ret=b.nav.pct_change().iloc[1:]
        expected=(p.D/b.nav.shift()).iloc[1:].cov(ret)/ret.var()
        self.assertAlmostEqual(a[0]["risk_share"],expected)
        self.assertAlmostEqual(sum(row["pnl"] for row in a),30000.)

    def test_etf_fee_and_cash_action_assigned_once(self):
        dates=self.dates[:3]
        f=empty_sleeve_frame(dates)
        principal=100000/1.0005
        f["bond"]=[principal,principal-99,principal-90]
        f["receivable"]=[0,99,0]
        f["ordinary"]=[0,0,99]
        f["nav"]=f.bond+f.receivable+f.ordinary
        f.loc[dates[0],["commission","slippage"]]=[principal*.0003,principal*.0002]
        trade=pd.DataFrame([dict(date=dates[0],asset="511010",quantity=principal,
               unit_price=1,notional=principal,commission=principal*.0003,slippage=principal*.0002)])
        events=pd.DataFrame([dict(stage="receivable",date=dates[1],asset="511010",cash_value=99)])
        b,_,p,*_=combine([Sleeve(f,trade,events)],[1.])
        self.assertAlmostEqual(b.nav.iloc[1],principal)
        self.assertAlmostEqual(p.B.iloc[1],0)
        self.assertAlmostEqual(p.B.iloc[2],9)
        self.assertAlmostEqual(p.fees.iloc[0],-principal*.0005)

    def test_overseas_repeated_anchor_removed_before_calculation(self):
        dates=self.dates[:4]
        z=pd.DataFrame(dict(date=dates,us_date=dates[[0,0,1,3]],fx_date=dates[[0,0,1,3]],
            close_utc=dates,us_close_utc=dates[[0,0,1,3]],fx_noon_utc=dates[[0,0,1,3]],
            cn_level=[100,105,110,120],us_value=[100,100,120,130],fx=[7,7,7,np.nan]))
        with TemporaryDirectory() as temp:
            root=Path(temp)
            for k in ("date_label","lagged_prior_us_session","weekly_common_observation_clock"):
                z.to_csv(root/(k+".csv"),index=False)
            overseas(SimpleNamespace(private=root),root)
            out=pd.read_csv(root/"lagged_prior_us_session_intervals.csv.gz")
        self.assertEqual(len(out),3)
        self.assertAlmostEqual(out.loc[1,"cn_return"],.1)
        self.assertTrue(out.loc[1,"unequal_calendar_days"])
        self.assertTrue(np.isnan(out.loc[2,"cny_price_return"]))


@unittest.skipUnless(SUMMARY, "run B2 and set B2_TEST_SUMMARY")
class OutputChecks(unittest.TestCase):
    def setUp(self):
        self.path=Path(SUMMARY)

    def test_pair_clock_direction_and_both_data_layers(self):
        p=pd.read_csv(self.path/"performance.csv").set_index("id")
        pair=pd.read_csv(self.path/"paired_margins.csv")
        for q in pair.itertuples():
            a,b=p.loc[q.candidate],p.loc[q.baseline]
            self.assertEqual(tuple(a[["start","end","panel"]]),tuple(b[["start","end","panel"]]))
            self.assertAlmostEqual(q.delta_cagr,a.cagr-b.cagr)
            self.assertAlmostEqual(q.delta_mdd,a.mdd-b.mdd)
        self.assertTrue((p.loc[["R2","R3","R4"],"commission"]>0).all())
        self.assertEqual(p.loc["Q1_C50_M1","commission"],0)

    def test_all_five_frozen_groups_and_out_of_sample_exclusion(self):
        check=pd.read_csv(self.path/"independent_checks.csv")
        self.assertEqual(check.check.str.startswith("5.4.2:").sum(),5)
        m=json.loads((self.path/"manifest.json").read_text(encoding="utf8"))
        self.assertEqual(m["frozen_count"],27)
        self.assertEqual(m["planned"],pr.size())
        z=pd.read_csv(self.path/"overseas_description.csv")
        self.assertTrue(z.known_synchronized.eq(0).all())


if __name__=="__main__":
    unittest.main()
