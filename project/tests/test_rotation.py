from dataclasses import replace
import unittest

import numpy as np
import pandas as pd

from src.backtest import performance, run_backtest
from src.config import STRATEGY, ExecutionConfig
from src.indicator import calculate_percentiles
from src.market_data import PRICE_COLUMNS, adjust_etf
from src.signal import generate_signals


class RotationTests(unittest.TestCase):
    def test_exact_window_excludes_today_and_skips_invalid_ratios(self):
        prices = pd.DataFrame({
            "date": pd.bdate_range("2024-01-02", periods=7),
            "ratio": [1, 3, np.nan, 2, 2, 4, 1],
        })
        result = calculate_percentiles(prices, 3)
        self.assertTrue(result["percentile_5y"].iloc[:4].isna().all())
        np.testing.assert_allclose(result["percentile_5y"].iloc[4:], [2/3, 1, 0])
        self.assertAlmostEqual(result["percentile_all"].iloc[-1], 1/5)
        included = calculate_percentiles(prices, 3, include_today=True)
        self.assertTrue(included["percentile_5y"].iloc[:3].isna().all())
        self.assertAlmostEqual(included["percentile_5y"].iloc[3], 2/3)
        pd.testing.assert_frame_equal(calculate_percentiles(prices.iloc[:5], 3), result.iloc[:5])
        pd.testing.assert_frame_equal(
            calculate_percentiles(prices[["ratio"]], 3), result.drop(columns="date")
        )

    def test_signal_confirmation_month_cap_and_no_repeated_targets(self):
        data = pd.DataFrame({
            "date": pd.to_datetime([
                "2024-01-29", "2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02",
                "2024-02-05", "2024-02-06", "2024-02-07", "2024-02-08", "2024-02-09",
                "2024-03-01", "2024-03-04",
            ]),
            "percentile_all": [0, 0.5, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0],
            "percentile_5y": [0, 0.5, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0],
        })
        signals = generate_signals(data, replace(STRATEGY, confirmation_days=2))
        actual = signals.loc[signals["signal"].ne("none"), ["date", "signal"]]
        self.assertEqual(actual["date"].dt.strftime("%Y-%m-%d").tolist(), ["2024-02-01"])
        self.assertEqual(actual["signal"].tolist(), ["growth"])
        self.assertEqual(signals["confirmed"].iloc[:4].tolist(), [False, False, False, True])

    def test_etf_execution_next_open_and_cost_on_both_legs(self):
        dates = pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02"])
        market = pd.DataFrame({
            "date": dates, "growth_open": [9, 10, 15, 20], "growth_close": [9, 11, 18, 30],
            "dividend_open": [4, 4, 4, 5], "dividend_close": [4, 4, 4, 6], "tradable": True,
        })
        candidates = pd.DataFrame({
            "date": dates, "candidate": ["growth", "growth", "dividend", "dividend"], "confirmed": True,
        })
        config = ExecutionConfig(initial_capital=100, commission_bps=100, slippage_bps=0)
        daily, trades = run_backtest(candidates, market, config)
        shares = (100 / 1.01) / 10
        sale = shares * 20
        buy = sale * 0.99 / 1.01
        np.testing.assert_allclose(daily["nav"], [100, shares * 11, shares * 18, buy / 5 * 6])
        np.testing.assert_allclose(trades["cost"], [(100 / 1.01) * 0.01, (sale + buy) * 0.01])
        self.assertEqual(trades["date"].tolist(), [dates[1], dates[3]])
        self.assertAlmostEqual(performance(daily.iloc[2:])["total_return"], (buy / 5 * 6) / (shares * 11) - 1)

    def test_suspension_and_actual_calendar_month_cap(self):
        dates = pd.to_datetime([
            "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-05", "2024-02-29", "2024-03-01",
        ])
        market = pd.DataFrame({
            "date": dates, "growth_open": 10, "growth_close": 10,
            "dividend_open": 10, "dividend_close": 10, "tradable": [True, False, True, True, True, True],
        })
        candidates = pd.DataFrame({
            "date": dates, "candidate": ["growth"] + ["dividend"] * 5, "confirmed": True,
        })
        daily, trades = run_backtest(candidates, market)
        self.assertEqual(trades["signal_date"].tolist(), [dates[0], dates[4]])
        self.assertEqual(trades["date"].tolist(), [dates[2], dates[5]])
        self.assertEqual(daily["position"].tolist(), ["cash", "cash", "growth", "growth", "growth", "dividend"])

    def test_split_and_ex_open_cash_reinvestment(self):
        dates = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
        raw = pd.DataFrame([[10] * 4, [5] * 4, [4.5] * 4], index=dates, columns=PRICE_COLUMNS)
        events = pd.DataFrame({
            "dividend_per_old_share": [0.0, 0.5], "shares_per_old_share": [2.0, 1.0],
        }, index=dates[1:])
        np.testing.assert_allclose(adjust_etf(raw, events)["open"], [10, 10, 10])


if __name__ == "__main__":
    unittest.main()
