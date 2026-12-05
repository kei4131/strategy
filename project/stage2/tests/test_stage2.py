from dataclasses import replace
import unittest

import numpy as np
import pandas as pd

from src.config import EXECUTION
from stage2.analysis import metrics, stage_contributions
from stage2.audit import apply_raw_action
from stage2.engine import ORDER_COLUMNS, build_signal_schedule, initial_order, rebalance, rotation_orders, simulate


class StageTwoTests(unittest.TestCase):
    def setUp(self):
        self.dates = pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-01"])
        self.market = pd.DataFrame({
            "date": self.dates, "tradable": True,
            "growth_open": [10, 11, 15], "growth_close": [10, 12, 18],
            "dividend_open": [10, 10, 10], "dividend_close": [10, 10, 11],
        })

    def test_equal_hold_drifts_without_rebalancing(self):
        day, trades = simulate(self.market, initial_order(self.market, .5))
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(day["growth_weight"].iloc[0], .5)
        self.assertAlmostEqual(day["growth_weight"].iloc[1], 1.2 / (1.2 + 1))
        self.assertGreater(day["growth_weight"].iloc[-1], day["growth_weight"].iloc[1])
        self.assertAlmostEqual(trades["cost"].iloc[0], 100000 / 1.0005 * .0005)
        self.assertEqual(metrics(day)["rebalances"], 0)

    def test_net_trade_and_commission_match_target(self):
        initial = np.array([75000., 25000.])
        targets = np.array([.25, .75])
        values, signed, cash, fee = rebalance(initial, 0.0, targets, .0005)
        np.testing.assert_allclose(values / values.sum(), targets)
        assert signed[0] < 0 < signed[1]
        self.assertAlmostEqual(cash, 0)
        self.assertAlmostEqual(values.sum() + fee, initial.sum())
        self.assertAlmostEqual(fee, .0005 * np.abs(signed).sum())

    def test_halt_and_both_month_limits(self):
        dates = pd.to_datetime([
            "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-06", "2024-02-29", "2024-03-01",
        ])
        market = pd.DataFrame({
            "date": dates, "tradable": [True, False, True, True, True, True],
            "growth_open": 10, "growth_close": 10, "dividend_open": 10, "dividend_close": 10,
        })
        candidates = pd.DataFrame({
            "date": dates, "candidate": ["growth"] + ["dividend"] * 5, "confirmed": True,
        })
        schedule = build_signal_schedule(candidates, market)
        orders = rotation_orders(schedule, .75)
        self.assertEqual(list(orders["signal_date"]), [dates[0], dates[4]])
        self.assertEqual(list(orders["date"]), [dates[2], dates[5]])
        daily, fills = simulate(market, orders)
        self.assertEqual(daily["cash_weight"].tolist(), [1, 1, 0, 0, 0, 0])
        self.assertEqual(fills["target_growth"].tolist(), [.75, .25])

    def test_reject_invalid_same_day_or_halt_fill(self):
        orders = pd.DataFrame([(self.dates[1], self.dates[1], "growth", .75, .25)], columns=ORDER_COLUMNS)
        with self.assertRaises(ValueError):
            simulate(self.market, orders)
        orders.loc[0, "signal_date"] = self.dates[0]
        self.market.loc[1, "tradable"] = False
        with self.assertRaises(ValueError):
            simulate(self.market, orders)

    def test_raw_shares_for_split_and_dividend(self):
        self.assertEqual(apply_raw_action(8, 12.5, 2, 0), 16)
        shares = apply_raw_action(8, 12, 2, 1)
        self.assertAlmostEqual(shares * 12, 200)

    def test_stage_attribution_keeps_overnight_with_old_holdings(self):
        orders = pd.DataFrame([
            (self.dates[0], pd.NaT, "growth", 1, 0),
            (self.dates[1], self.dates[0], "dividend", 0, 1),
        ], columns=ORDER_COLUMNS)
        daily, fills = simulate(
            self.market, orders, replace(EXECUTION, commission_bps=0, slippage_bps=0),
        )
        stages = stage_contributions({"rotation_100": (daily, fills), "rotation_75": (daily, fills)})
        first = stages.loc[stages["strategy"].eq("rotation_100")].iloc[0]
        self.assertAlmostEqual(first["profit_cny"], 10000)
        self.assertAlmostEqual(daily["overnight_pnl"].iloc[1], first["profit_cny"])

    def test_drawdown_peak_and_underwater_duration(self):
        nav = np.array([100., 90., 80., 100., 101., 90.])
        prior = np.r_[100, nav[:-1]]
        daily = pd.DataFrame({
            "date": pd.bdate_range("2024-01-02", periods=len(nav)),
            "nav": nav, "prior_close_nav": prior, "daily_return": nav / prior - 1,
            "executed": False, "initial_entry": False, "turnover": 0, "cost": 0,
        })
        stats = metrics(daily)
        self.assertAlmostEqual(stats["max_drawdown"], -.20)
        self.assertEqual(stats["max_drawdown_duration_sessions"], 2)
        self.assertAlmostEqual(stats["total_return"], -.10)


if __name__ == "__main__":
    unittest.main()
