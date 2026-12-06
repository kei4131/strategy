import unittest
from pathlib import Path
import tempfile

import pandas as pd

from run import CUTOFF, fund_fee, fund_returns, max_dd_recovery, metrics, one_lot, require_dates


class CashBondTests(unittest.TestCase):
    def test_cash_dividend_is_counted_once(self):
        dates = pd.date_range("2020-01-01", periods=3)
        nav = pd.Series([1.0, .95, .96], index=dates)
        r = fund_returns(nav, {"2020-01-02": .05})
        self.assertAlmostEqual(r.iloc[0], 0)
        self.assertAlmostEqual(r.iloc[1], .96 / .95 - 1)

    def test_dividend_requires_actual_nav_date(self):
        nav = pd.Series([1., 1.], index=pd.to_datetime(["2020-01-01", "2020-01-02"]))
        with self.assertRaises(ValueError):
            fund_returns(nav, {"2020-01-03": .1})

    def test_one_lot_budget_and_zero_trade(self):
        self.assertEqual(one_lot(1500, 141.595)["shares"], 0)
        result = one_lot(30000, 141.595)
        self.assertEqual(result["shares"], 200)
        self.assertGreaterEqual(result["idle_cash"], 0)
        self.assertAlmostEqual(result["amount"] + result["total_explicit_cost"] + result["idle_cash"], 30000)
        self.assertAlmostEqual(result["cost_pct_of_actual_notional"], .0005)

    def test_etf_fee_minimum_boundary(self):
        result = one_lot(15000, 100.)
        self.assertEqual(result["shares"], 100)
        self.assertEqual(result["commission"], 5)
        self.assertEqual(result["slippage"], 2)

    def test_fund_fee_holding_boundaries(self):
        self.assertAlmostEqual(fund_fee(1000, 6)["redemption_rate"], .015)
        self.assertAlmostEqual(fund_fee(1000, 7)["redemption_rate"], .001)
        self.assertAlmostEqual(fund_fee(1000, 30)["redemption_rate"], 0)

    def test_dates_duplicates_and_future(self):
        frame = pd.DataFrame({"date": ["2026-12-04", "2026-12-04"], "unit_nav": [1, 1]})
        with self.assertRaises(ValueError):
            require_dates(frame, "unit_nav", "test")
        frame.loc[1, "date"] = (CUTOFF + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        with self.assertRaises(ValueError):
            require_dates(frame, "unit_nav", "test")

    def test_recovery_and_right_censor(self):
        idx = pd.date_range("2020-01-01", periods=3)
        recovered = pd.Series([-.1, .12, 0], index=idx)
        mdd, endpoint, age, status = max_dd_recovery(recovered)
        self.assertAlmostEqual(mdd, -.1)
        self.assertEqual(status, "recovered")
        self.assertEqual(age, 2)
        never = pd.Series([-.1, 0, 0], index=idx)
        self.assertEqual(max_dd_recovery(never)[-1], "right_censored")
        self.assertEqual(max_dd_recovery(pd.Series([.01, .01, .01], index=idx))[-1], "no_drawdown")

    def test_forward_data_cannot_change_past_metrics(self):
        idx = pd.date_range("2020-01-01", periods=60)
        old = pd.Series([.001] * 60, index=idx)
        extended = pd.concat([old, pd.Series([-.9], index=[idx[-1] + pd.Timedelta(days=1)])])
        a = metrics(old, "X", "old")
        b = metrics(extended.loc[:idx[-1]], "X", "old")
        self.assertEqual(a["cagr"], b["cagr"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
