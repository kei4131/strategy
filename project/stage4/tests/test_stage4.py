from dataclasses import replace
import unittest

import numpy as np
import pandas as pd

from src.config import EXECUTION
from src.market_data import load_calendar, load_etf_market, load_indices
from stage2.analysis import metrics
from stage2.engine import build_signal_schedule, rotation_orders, simulate
from stage4.config import CUTOFF, FROZEN_DATA
from stage4.experiments import draw_schedules
from stage4.simulation import date_metadata, events, indexed_orders, simulate_many, target_events
from stage4.sources import run_models
from stage4.stress import EVENT, delay_orders, halt_at_event, recovery, shock_market


class Stage4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cal = load_calendar(FROZEN_DATA)
        cls.market, _ = load_etf_market(cal, FROZEN_DATA, end_date=CUTOFF)
        cls.indices, _ = load_indices(FROZEN_DATA, cal, end_date=CUTOFF)
        cls.rank, cls.schedule, cls.baseline = run_models(cls.indices, cls.market)

    def test_vectorized_cost_and_nav_match_single_engine(self):
        market = self.market.iloc[:260].reset_index(drop=True)
        cases = [[], [(1, .75), (100, .25)], [(1, 1.), (100, 0.)],
                 [(1, .5), (150, .9), (200, .1)]]
        for bps in (0, 5, 50):
            config = replace(EXECUTION, commission_bps=bps, slippage_bps=0)
            result = simulate_many(market, cases, config, chunk_size=2)
            for i, orders in enumerate(cases):
                single, _ = simulate(market, indexed_orders(market, orders), config)
                reference = metrics(single)
                for field in ("ending_nav", "cagr", "max_drawdown", "sharpe", "transaction_cost", "executions"):
                    np.testing.assert_allclose(result.at[i, field], reference[field], rtol=1e-10, atol=1e-8)

    def test_event_scanner_matches_frozen_strategy(self):
        metadata = date_metadata(self.market)
        data = self.rank.set_index("date").loc[metadata[0]]
        direction = data.candidate.map({"growth": 1, "dividend": -1, "none": 0}).to_numpy()
        result = events(direction, np.where(data.confirmed, 5, 0), 5, metadata)
        frozen = rotation_orders(self.schedule, .75)
        self.assertEqual([metadata[0][x[0]] for x in result], frozen.signal_date.tolist())
        self.assertEqual([metadata[0][x[1]] for x in result], frozen.date.tolist())
        self.assertEqual([w for _, w in target_events(result, .75)], frozen.target_growth.tolist())

    def test_event_scanner_respects_cross_month_and_halt(self):
        dates = pd.to_datetime([
            "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-06", "2024-02-29", "2024-03-01",
        ])
        market = pd.DataFrame({"date": dates, "tradable": [True, False, True, True, True, True]})
        candidates = pd.DataFrame({"date": dates, "candidate": ["growth"] + ["dividend"] * 5, "confirmed": True})
        expected = rotation_orders(build_signal_schedule(candidates, market), .75)
        result = events(np.array([1, -1, -1, -1, -1, -1]), np.full(6, 5), 5, date_metadata(market))
        self.assertEqual([dates[j] for _, j, _ in result], expected.date.tolist())

    def test_random_families_repeat_and_satisfy_matching_constraints(self):
        dates = pd.DatetimeIndex(self.market["date"])
        positions = dates.get_indexer(self.baseline["rotation_75"][1]["date"])
        data, budgets = draw_schedules(self.market, positions, count=200, seed=83)
        self.assertEqual(data, draw_schedules(self.market, positions, count=200, seed=83)[0])
        for key, (sequences, _) in data.items():
            self.assertEqual(len(sequences), 200)
            for (a, b, c), used in sequences.items():
                self.assertEqual(used, a - positions[0] + c - b)
                self.assertTrue(self.market.loc[[a, b, c], "tradable"].all())
                self.assertTrue(dates[[positions[0], a, b, c]].to_period("M").is_unique)
                if key == "holding_stages":
                    self.assertEqual(used, budgets["growth"])
                else:
                    self.assertLessEqual(abs(used - budgets["growth"]), budgets["tolerance_sessions"])

    def test_delayed_and_halt_fills_wait_for_actual_open(self):
        orders = rotation_orders(self.schedule, .75)
        delayed = delay_orders(orders, self.market, 10)
        self.assertTrue((delayed["date"] > orders["date"]).all())
        self.assertTrue(delayed["date"].dt.to_period("M").is_unique)
        halted = halt_at_event(self.market, "growth")
        moved = delay_orders(orders, halted, 0)
        self.assertNotIn(EVENT, set(moved["date"]))
        self.assertEqual(moved["date"].iloc[2], EVENT + pd.Timedelta(days=1))
        _, trades = simulate(halted, moved)
        self.assertEqual(len(trades), 4)

    def test_shock_happens_after_open_and_preserves_later_relative_returns(self):
        stressed = shock_market(self.market, .20, ("growth",))
        i = self.market.index[self.market["date"].eq(EVENT)][0]
        self.assertEqual(stressed.loc[i, "growth_open"], self.market.loc[i, "growth_open"])
        self.assertAlmostEqual(stressed.loc[i, "growth_close"], .80 * self.market.loc[i, "growth_close"])
        for field in ("growth_open", "growth_close"):
            np.testing.assert_allclose(stressed.loc[i+2:, field].pct_change(), self.market.loc[i+2:, field].pct_change())
        pd.testing.assert_series_equal(stressed["dividend_close"], self.market["dividend_close"])

    def test_recovery_from_actual_worst_trough_or_right_censoring(self):
        rows = pd.DataFrame({"date": pd.date_range("2024-01-01", periods=5),
                             "prior_close_nav": [100, 100, 120, 80, 100], "nav": [100, 120, 80, 100, 120]})
        found = recovery(rows)
        self.assertEqual(found["trough_date"], rows.date.iloc[2])
        self.assertEqual(found["sessions_trough_to_recovery"], 2)
        self.assertEqual(found["sessions_peak_to_recovery"], 3)
        self.assertFalse(recovery(rows.iloc[:-1])["recovery_observed"])


if __name__ == "__main__":
    unittest.main()
