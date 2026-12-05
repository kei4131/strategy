import json
from hashlib import sha256
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.capital.config import Fees
from stage5.capital.ledger import Tape, simulate
from stage5.capital.market import load_research_market, orders_for
from stage5.execution.engine import Target, configured_orders, fast_nav, run
from stage5.execution.history import initial_entry, match_quotes, windows
from stage5.execution.run import frozen_test
from stage5.execution.stresses import artificial, delayed


def market(count=12, halts=(), start="2020-01-27", opens=None, closes=None):
    dates = pd.bdate_range(start, periods=count)
    prices = np.tile([2., 3.], (count, 1)) if opens is None else opens
    closes = prices if closes is None else closes
    tradable = ~np.isin(np.arange(count), halts)
    return Tape(dates, prices, closes, np.ones((count, 2)), np.zeros((count, 2)),
                tradable, np.array([], dtype=int))


class ExecutionTests(unittest.TestCase):
    def test_window_boundary(self):
        self.assertEqual(list(windows(251, 1, [0])), [])
        cases = list(windows(504, 1, [0, 252, 253]))
        self.assertEqual([x for x in cases if x[0] == "nonoverlap"],
                         [("nonoverlap", 0, 252), ("nonoverlap", 252, 504)])
        self.assertTrue(all(right - left == 252 and right <= 504 for _, left, right in cases))

    def test_restart_does_not_inherit_position(self):
        px = np.column_stack((np.arange(12) + 2., np.full(12, 3.)))
        tape = market(opens=px)
        plans = {0: Target(.75, .25)}
        full = fast_nav(tape, plans, 0, 12)[0]
        restarted = fast_nav(tape, plans, 6, 12)[0]
        self.assertGreater(full[-1], full[5])
        np.testing.assert_array_equal(restarted, 100_000)

    def test_signal_quotes_align_and_do_not_fill_gaps(self):
        dates = pd.bdate_range("2010-01-01", periods=1600, name="date")
        panel = pd.DataFrame({key: np.arange(1600) + base for key, base in (
            ("growth_price", 10), ("dividend_price", 20), ("growth_total", 30),
            ("dividend_total", 40))}, index=dates)
        panel.loc[dates[-5], "growth_total"] = np.nan
        q, marks = match_quotes(panel)
        self.assertEqual(q.index.tolist(), dates[-4:].tolist())
        self.assertEqual(marks["price"].date.tolist(), marks["total"].date.tolist())
        self.assertNotIn(dates[-5], marks["price"].date.tolist())
        self.assertTrue(marks["total"].percentile_5y.iloc[:1250].isna().all())

    def test_entry_reads_previous_actual_weight_and_respects_truncation(self):
        tape = market(20)
        orders = {2: Target(.75, .25, 1), 12: Target(.25, .75, 11)}
        nav = run(tape, orders)[0]
        nav.loc[4, ["growth", "dividend"]] = [.60, .40]
        marks = pd.DataFrame({"date": tape.dates, "candidate": ["growth"] * 20,
                              "percentile_5y": [.1] * 20})
        actual = initial_entry(tape, orders, marks, nav)
        sample = actual.loc[(actual.origin == tape.dates[5]) & (actual.horizon == 60)].set_index("scheme")
        self.assertAlmostEqual(sample.loc["B", "entry_growth"], .60)
        self.assertAlmostEqual(sample.loc["C", "entry_growth"], .75)
        self.assertEqual(sample.loc["A", "wait_sessions"], 7)
        self.assertFalse(sample.loc["A", "complete"])
        self.assertTrue(pd.isna(sample.loc["A", "return_total"]))
        nav.loc[5:, ["growth", "dividend"]] = [.04, .96]
        rerun = initial_entry(tape, orders, marks, nav)
        pd.testing.assert_frame_equal(actual[actual.origin <= tape.dates[5]],
                                      rerun[rerun.origin <= tape.dates[5]])

    def test_frozen_daily_paths_and_trades(self):
        _, adjusted, marks, frozen = load_research_market()
        tape = Tape.read(adjusted.assign(growth_split=1., dividend_split=1.,
                                        growth_dividend=0., dividend_dividend=0.))
        plans = {name: configured_orders(adjusted, orders)
                 for name, orders in orders_for(adjusted, marks, frozen).items()}
        _, result = frozen_test(tape, plans, frozen)
        self.assertTrue(all(x["execution_days"] == 4 and x["max_nav_delta"] <= 1e-7
                            for x in result.values()))

    def test_realistic_one_day_matches_capital_ledger_including_corporate_actions(self):
        raw, adjusted, marks, frozen = load_research_market()
        tape = Tape.read(raw)
        self.assertGreater(len(tape.actions), 0)
        orders = orders_for(adjusted, marks, frozen)["rotation_75"]
        fees = Fees(5, 3, 2)
        capital = 1500
        early = simulate(tape, orders, capital, fees, lot=100, rounding="down")
        daily, _, fills = run(tape, configured_orders(raw, orders), capital=capital, lot=100, fees=fees)
        np.testing.assert_allclose(daily.nav, early.daily.nav, atol=1e-8)
        np.testing.assert_allclose(daily.cash, early.daily.cash, atol=1e-8)
        self.assertEqual(len(fills), len(early.orders))

    def test_linear_migration_and_quantification(self):
        _, steps, orders = run(market(), {0: Target(.75, .25)}, days=3)
        np.testing.assert_allclose(steps.target_growth, [.25, .50, .75])
        np.testing.assert_allclose(steps.actual_dividend, steps.target_dividend)
        self.assertEqual(steps.step.tolist(), [1, 2, 3])
        self.assertEqual(len(orders), 6)

    def test_no_rebalance_after_natural_drift(self):
        px = np.column_stack((np.arange(12) + 2., np.full(12, 3.)))
        daily, steps, _ = run(market(opens=px), {0: Target(.75, .25)}, days=2)
        self.assertEqual(len(steps), 2)
        self.assertGreater(daily.growth.iloc[-1], .75)
        self.assertEqual(daily.growth_shares.nunique(), 2)

    def test_reverse_in_progress_lock_and_replace(self):
        targets = {0: Target(.75, .25), 1: Target(.25, .75, 0)}
        _, lock, _ = run(market(), targets, days=3, policy="lock")
        _, repl, _ = run(market(), targets, days=3, policy="replace")
        self.assertEqual(lock.first_session.tolist(), [0, 0, 0, 3, 3, 3])
        self.assertEqual(repl.first_session.tolist(), [0, 1, 1, 1])
        self.assertAlmostEqual(repl.actual_growth.iloc[-1], .25)

    def test_repeated_active_target_does_not_restart(self):
        _, steps, _ = run(market(), {0: Target(.75, .25), 1: Target(.75, .25, 0)}, days=3)
        self.assertEqual(steps.migration.nunique(), 1)
        self.assertEqual(len(steps), 3)

    def test_one_target_uses_several_suborders_across_month_boundary(self):
        _, steps, orders = run(market(), {2: Target(.75, .25, 1)}, days=5)
        self.assertEqual(steps.migration.nunique(), 1)
        self.assertEqual(steps.date.dt.month.nunique(), 2)
        self.assertEqual(len(orders), 10)

    def test_delays_skip_halts_and_may_cross_months(self):
        tape = market(halts=(3, 4))
        plans = {2: Target(.75, .25, 1)}
        shifted = delayed(tape, plans, 1)
        self.assertEqual(list(shifted), [5])
        self.assertEqual(tape.dates[5].month, 2)
        _, steps, _ = run(tape, plans, days=2)
        self.assertEqual(steps.session.tolist(), [2, 5])

    def test_new_signal_cancels_outstanding_delayed_order(self):
        tape = market()
        plans = {1: Target(.75, .25, 0), 3: Target(.25, .75, 2)}
        self.assertEqual(list(delayed(tape, plans, 3)), [6])

    def test_integer_fees_and_unfilled_steps(self):
        t = market()
        d, s, o = run(t, {0: Target(.75, .25)}, days=4, capital=500, lot=100, fees=Fees(5, 3, 2))
        self.assertTrue((d.cash >= 0).all())
        self.assertTrue((o.shares % 100 == 0).all())
        self.assertTrue((o.commission == 5).all())
        self.assertTrue(s.zero_trade.any())
        self.assertTrue((s.loc[s.zero_trade, "commission"] == 0).all())

    def test_artificial_switch_restores_original_state(self):
        t = market(35)
        plans = {2: Target(.75, .25, 1)}
        mark = pd.DataFrame({"date":t.dates, "candidate":"none", "percentile_5y":.5})
        changed, ((start, end),) = artificial(t, plans, mark, np.random.default_rng(42), 1, 5, "dividend")
        self.assertGreater(start, 2)
        self.assertEqual(end - start, 5)
        self.assertEqual(changed[end].weights.tolist(), plans[2].weights.tolist())
        self.assertEqual(changed[end].signal, end - 1)

    def test_future_quotes_do_not_change_past_and_same_day_signal_rejected(self):
        plans = {0: Target(.75, .25), 6: Target(.25, .75, 5)}
        tape = market()
        changed = tape.opens.copy()
        changed[6:] *= [2., 3.]
        a = run(tape, plans, days=3)[1]
        b = run(market(opens=changed), plans, days=3)[1]
        pd.testing.assert_frame_equal(a[a.session < 6], b[b.session < 6])
        with self.assertRaises(ValueError):
            run(tape, {6: Target(.25, .75, 6)})

    def test_protected_artifacts_match_pre_execution_snapshot(self):
        snapshot = json.loads(Path(__file__).with_name("protected_prior_sha256.json").read_text("utf-8"))
        self.assertGreater(len(snapshot["files"]), 270)
        changed = [name for name, digest in snapshot["files"].items()
                   if sha256((ROOT.parent / name).read_bytes()).hexdigest() != digest]
        self.assertEqual(changed, [])
