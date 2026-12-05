import itertools
import unittest

import numpy as np
import pandas as pd

from stage2.engine import ORDER_COLUMNS

from stage5.capital.allocation import allocate, charges, legal_delta, score
from stage5.capital.config import BASE_FEES, Fees, ROTATIONS
from stage5.capital.experiments import validate_frozen
from stage5.capital.ledger import Tape, simulate
from stage5.capital.market import load_research_market, orders_for


def synthetic_tape(*, split=False, dividend=False, blocked=False):
    dates = pd.date_range("2024-01-02", periods=4)
    standard = np.tile([1., 2.], (4, 1))
    multiples = np.ones((4, 2))
    payouts = np.zeros((4, 2))
    tradable = np.ones(4, dtype=bool)
    if split:
        standard[1:, 0] /= 2
        multiples[1, 0] = 2.
    if dividend:
        standard[1:, 0] -= .1
        payouts[1, 0] = .1 * multiples[1, 0]
    if blocked:
        tradable[1] = False
    return Tape(dates, standard, standard.copy(), multiples, payouts, tradable,
                np.flatnonzero(((multiples != 1) | (payouts != 0)).any(axis=1)))


def orders(tape, items):
    dates = tape.dates
    return pd.DataFrame([(dates[i], dates[s] if s is not None else pd.NaT, "test", growth, 1 - growth)
                         for i, s, growth in items], columns=ORDER_COLUMNS)


class CapitalTests(unittest.TestCase):
    def test_per_order_fee_and_slippage(self):
        commission, slip = charges([0, 1000, 50000], Fees(5, 3, 2))
        np.testing.assert_allclose(commission, [0, 5, 15])
        np.testing.assert_allclose(slip, [0, .2, 10])
        commission, slip = charges([10000], Fees(0, 65, 2))
        np.testing.assert_allclose(commission + slip, [67])

    def test_round_lot_and_odd_remainder_policy(self):
        for new in (0, 50, 100, 150, 200, 250, 350, 550):
            self.assertTrue(legal_delta(250, new, 100))
        for new in (-1, 10, 230, 275, 250.5, 1000350):
            self.assertFalse(legal_delta(250, new, 100))

    def test_exact_integer_allocation_against_exhaustive_search(self):
        random = np.random.default_rng(88402)
        for _ in range(55):
            held = random.integers(0, 12, size=2)
            p = random.integers(5, 33, size=2) / 7.
            cash = float(random.integers(2, 30))
            growth = random.choice([0., .25, .5, .75, 1.])
            w = np.array([growth, 1 - growth])
            f = Fees(float(random.choice([0, 1, 3])), float(random.choice([0, 3, 30, 400])), 2)
            ceiling = (float(held @ p) + cash) / p
            candidates = [[q for q in range(int(limit) + 1) if legal_delta(old, q, 4)]
                          for old, limit in zip(held, ceiling)]
            best = min(err for q in itertools.product(*candidates)
                       for left, err, _ in [score(np.array(q), held, p, cash, w, f)] if left >= -1e-8)
            q = allocate(held, p, cash, w, f, 4, "min_error")
            left, err, _ = score(q, held, p, cash, w, f)
            self.assertGreaterEqual(left, -1e-8)
            self.assertAlmostEqual(err, best, places=10)

    def test_zero_fill_when_no_lot_is_affordable_and_no_negative_cash(self):
        tape = synthetic_tape()
        plan = orders(tape, [(0, None, .75)])
        for mode in ("down", "min_error"):
            result = simulate(tape, plan, 95, Fees(5, 3, 2), lot=100, rounding=mode)
            self.assertEqual(result.summary["orders"], 0)
            self.assertEqual(result.summary["unfunded_buy_orders"], 2)
            self.assertEqual(result.summary["missing_dual_targets"], 1)
            self.assertEqual(result.summary["ending_nav"], 95)

    def test_actual_fee_balance_and_no_extra_orders(self):
        tape = synthetic_tape()
        plan = orders(tape, [(0, None, .75), (2, 1, .25)])
        result = simulate(tape, plan, 1000, Fees(5, 3, 2), lot=100, rounding="min_error")
        self.assertEqual(result.summary["orders"], 4)
        self.assertEqual(result.summary["actual_rebalances"], 1)
        self.assertEqual(result.summary["cumulative_commission"], 20)
        self.assertEqual([r["side"] for r in result.orders[-2:]], ["sell", "buy"])
        daily = result.daily
        self.assertGreaterEqual(daily.cash.min(), 0)
        np.testing.assert_allclose(daily.nav,
                                   daily.cash + daily.growth_shares * daily.growth_close
                                   + daily.dividend_shares * daily.dividend_close)
        for row in result.orders:
            self.assertTrue(legal_delta(row["shares_before"], row["shares_after"], 100))

    def test_split_and_cash_credit_without_fake_profit_or_fee(self):
        tape = synthetic_tape(split=True, dividend=True)
        plan = orders(tape, [(0, None, 1.)])
        result = simulate(tape, plan, 300, Fees(0, 0, 0), lot=100)
        self.assertEqual(result.daily.growth_shares.tolist(), [300, 600, 600, 600])
        self.assertEqual(result.daily.cash.tolist(), [0, 60, 60, 60])
        np.testing.assert_allclose(result.daily.nav, [300] * 4)
        self.assertEqual(result.summary["orders"], 1)
        self.assertEqual(len(result.actions), 1)
        self.assertEqual(result.actions[0]["cash_dividend"], 60)

    def test_blocked_open_and_same_or_future_signal_are_rejected(self):
        tape = synthetic_tape(blocked=True)
        for i, s in [(1, 0), (2, 2), (2, 3)]:
            with self.subTest(i=i, s=s), self.assertRaisesRegex(ValueError, "not-yet-observed"):
                simulate(tape, orders(tape, [(i, s, .75)]), 1000, BASE_FEES, lot=100)

    def test_future_prices_do_not_change_existing_integer_trades_or_daily_nav(self):
        tape = synthetic_tape()
        plan = orders(tape, [(0, None, .75), (2, 1, .25)])
        altered = synthetic_tape()
        altered.opens[2:] *= 20
        altered.closes[2:] *= 20
        first = simulate(tape, plan, 1000, BASE_FEES, lot=100, rounding="min_error")
        second = simulate(altered, plan, 1000, BASE_FEES, lot=100, rounding="min_error")
        pd.testing.assert_frame_equal(first.daily.iloc[:2], second.daily.iloc[:2])
        self.assertEqual(first.orders[:2], second.orders[:2])

    def test_real_frozen_daily_replay_and_real_split(self):
        raw, adjusted, marks, record = load_research_market()
        tape = Tape.read(raw)
        schedules = orders_for(raw, marks, record)
        audit = validate_frozen(tape, adjusted, schedules, record)
        self.assertEqual(set(audit), set(ROTATIONS))
        self.assertEqual(audit["rotation_75"]["execution_dates"],
                         ["2019-05-13", "2020-07-17", "2024-01-10", "2026-05-13"])
        result = simulate(tape, schedules["rotation_75"], 1000, Fees(1, 3, 2), lot=100)
        split, = result.actions
        self.assertEqual(split["date"], pd.Timestamp("2021-10-25"))
        self.assertEqual(split["code"], "512890")
        self.assertGreater(split["shares_before_action"], 0)
        self.assertEqual(split["shares_after_action"], 2 * split["shares_before_action"])
        self.assertEqual(result.daily.cash_dividends.sum(), 0)


if __name__ == "__main__":
    unittest.main()
