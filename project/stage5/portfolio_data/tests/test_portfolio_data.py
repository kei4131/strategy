import os
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from portfolio_data.audit import measure, source_difference
from portfolio_data.contract import adjacent_return, common_sessions, next_open, valid_observations, validate_sessions
from portfolio_data.sources import Payloads, daily_local_date


class PortfolioDataTest(unittest.TestCase):
    def setUp(self):
        self.dates=pd.date_range("2026-11-09",periods=7,freq="B")
        self.empty=pd.DataFrame({"shares_per_old_share":[],"dividend_per_old_share":[]},index=pd.DatetimeIndex([]))

    def test_later_actual_open_is_required(self):
        eligible=np.array([True,False,False,True,True,True,True])
        self.assertEqual(next_open(self.dates,eligible,self.dates[0],self.dates[3]),self.dates[3])
        self.assertTrue(pd.isna(next_open(self.dates,eligible,self.dates[0],self.dates[2])))

    def test_validation_rejects_timezone_duplicates_and_instant(self):
        for dates in (self.dates.tz_localize("Asia/Shanghai"),self.dates.insert(1,self.dates[0]),
                      self.dates+pd.Timedelta(hours=1)):
            with self.assertRaises(ValueError):
                validate_sessions(pd.Series(1,index=dates))

    def test_ohlc_and_zero_volume_never_enter_trade_set(self):
        frame=pd.DataFrame(dict(open=[2.,2.,2.],high=[3.,3.,1.],low=[1.,1.,1.],
                                close=[2.,2.,2.],volume_lots=[1,0,1]),index=self.dates[:3])
        self.assertEqual(valid_observations(frame,True).tolist(),[True,False,False])

    def test_coverage_keeps_duplicate_and_gap_audit(self):
        d=self.dates
        frame=pd.DataFrame({"close":[2.,2.,2.,2.,2.]},index=d[[1,3,3,5,6]])
        summary,valid,issues=measure("test",frame,d,str(d[0].date()),"index")
        self.assertEqual(summary["duplicate_rows"],2)
        self.assertEqual(summary["pre_coverage_missing"],1)
        self.assertEqual(summary["max_consecutive_missing"],3)
        self.assertEqual(valid.tolist(),d[[1,5,6]].tolist())
        self.assertTrue(any(x["issue"]=="duplicate_date" for x in issues))

    def test_joint_calendar_uses_intersection(self):
        d=self.dates
        actual,gaps=common_sessions([d,d.drop(d[2]),d.drop(d[5])],d,d[1],d[-1])
        self.assertEqual(gaps.tolist(),[d[2],d[5]])
        self.assertEqual(len(actual),4)

    def test_raw_quote_gap_not_made_into_a_daily_return(self):
        d=self.dates[:4]
        close=pd.Series([1.,2.,3.],index=d[[0,2,3]])
        r=adjacent_return(close,self.empty,d)
        self.assertTrue(r.iloc[:3].isna().all())
        self.assertAlmostEqual(r.iloc[-1],.5)

    def test_dividend_and_split_per_old_share(self):
        d=self.dates[:3]
        close=pd.Series([10.,4.8,5.],index=d)
        events=pd.DataFrame(dict(shares_per_old_share=[2.],dividend_per_old_share=[.4]),index=d[1:2])
        self.assertAlmostEqual(adjacent_return(close,events,d).iloc[1],0.)

    def test_events_without_ex_date_quote_are_rejected(self):
        d=self.dates[:3]
        close=pd.Series([10.,5.],index=d[[0,2]])
        events=pd.DataFrame(dict(shares_per_old_share=[1.],dividend_per_old_share=[.4]),index=d[1:2])
        with self.assertRaises(ValueError):
            adjacent_return(close,events,d)

    def test_future_prices_and_cash_actions_do_not_change_past_returns(self):
        d=self.dates
        prices=pd.Series(10.,index=d)
        altered=prices.copy()
        altered.loc[d[-1]]=100.
        event=pd.DataFrame(dict(shares_per_old_share=[1.],dividend_per_old_share=[.4]),index=d[-1:])
        a=adjacent_return(prices,self.empty,d)
        b=adjacent_return(altered,event,d)
        pd.testing.assert_series_equal(a.iloc[:-1],b.iloc[:-1])

    def test_exchange_vendor_check_keeps_close_differences(self):
        d=self.dates[:1]
        a=pd.DataFrame(dict(open=1.,high=3.,low=1.,close=2.,volume_lots=5),index=d)
        b=a.assign(close=2.002)
        rows,notes=source_difference(a,b,"test")
        self.assertEqual(sum(r["violations"] for r in rows),1)
        self.assertEqual(notes[0]["issue"],"source_difference_close")

    def test_vendor_timestamps_use_shanghai_dates(self):
        timestamps=pd.Series([pd.Timestamp("2026-12-03T16:00:00Z").timestamp()*1000])
        self.assertEqual(daily_local_date(timestamps)[0],pd.Timestamp("2026-12-04"))

    def test_frozen_input_bundle_real_observations(self):
        repo=Path(__file__).resolve().parents[3]
        path=Path(os.environ.get("PORTFOLIO_DATA_EVIDENCE",
             str(repo/"results_stage5/portfolio_data/inputs")))
        db=Payloads(path)
        p=db.quote("em_511010_raw","511010","raw")
        t=db.quote("tx_511010_raw_2025","511010","raw")
        self.assertEqual(p.index[0],pd.Timestamp("2013-03-25"))
        self.assertEqual(p.index[-1],pd.Timestamp("2026-12-04"))
        self.assertAlmostEqual(p.loc["2026-12-04","open"],t.loc["2026-12-04","open"],places=3)
        self.assertEqual(len(db.actions("511010")),7)
        self.assertEqual(db.bond("cb_gov_3_5").index[-1],pd.Timestamp("2026-12-04"))
