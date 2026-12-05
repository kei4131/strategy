from hashlib import sha256
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.mechanism.econometrics import (
    engle_granger, half_life, integration, reversion, rolling, segment_breaks, stationarity,
)
from stage5.mechanism.forward import disjoint, event_intervals, future_return


def date_series(x):
    return pd.Series(x, index=pd.bdate_range("2000-01-03", periods=len(x)))


def ar_data(phi=.55, n=1500):
    random = np.random.default_rng(20261204)
    noise = random.normal(size=n)
    value = np.zeros(n)
    for i in range(1, n):
        value[i] = phi * value[i-1] + noise[i]
    return date_series(value)


class MechanismTests(unittest.TestCase):
    def test_stationary_ar1(self):
        series = ar_data()
        adf, kpss = stationarity(series, "c")
        self.assertTrue(adf["reject_01pct"])
        self.assertFalse(kpss["reject_05pct"])
        fit = reversion(series)
        self.assertLess(abs(fit["phi"] - .55), .075)
        self.assertGreater(fit["half_life"], 0)

    def test_random_walk(self):
        random = np.random.default_rng(20261205)
        series = date_series(random.normal(size=2500).cumsum())
        level = stationarity(series, "c")
        difference = stationarity(series.diff(), "c")
        self.assertEqual(integration((level, difference)), "consistent_I1")
        self.assertEqual(reversion(series)["half_life_status"], "unreliable")

    def test_known_cointegration_with_non_unit_beta(self):
        x = date_series(np.random.default_rng(147).normal(size=1500).cumsum())
        y = 2 + 1.7 * x + ar_data()
        out, res = engle_granger(y, x, "c")
        reverse, _ = engle_granger(x, y, "c")
        self.assertTrue(out["reject_01pct"] and reverse["reject_01pct"])
        self.assertAlmostEqual(out["beta"], 1.7, delta=.035)
        self.assertLess(abs(res.mean()), 1e-10)

    def test_known_mean_shift(self):
        rng = np.random.default_rng(8)
        x = rng.normal(0, .1, 900) + np.repeat([0, .7, -.5], 300)
        cuts = segment_breaks(x, trim=.15)
        self.assertEqual(len(cuts), 2)
        self.assertLessEqual(max(abs(i-j) for i,j in zip(cuts, [300,600])), 2)

    def test_half_life_boundaries(self):
        for phi, lo, hi, good in ((.9995,.998,.9999,True), (.96,.91,1.02,True),
                                  (-.1,-.3,.1,True), (.6,.55,.67,False)):
            result = half_life(phi, lo, hi, good)
            self.assertEqual(result[-1], "unreliable")
            self.assertTrue(np.isnan(result[0]))
        value, low, high, label = half_life(.5, .45, .55, True)
        self.assertAlmostEqual(value, 1)
        self.assertTrue(low < value < high)
        self.assertEqual(label, "estimated")

    def test_forward_uses_exact_sessions_and_truncates_suffix(self):
        x = date_series(np.log([1, 2, 4, 5, 10, 20]))
        ret = future_return(x, 2)
        np.testing.assert_allclose(ret.iloc[:4], [3, 1.5, 1.5, 3])
        self.assertTrue(ret.iloc[-2:].isna().all())

    def test_no_interpolation_of_missing_quotes(self):
        x = date_series(np.log([1, 2, np.nan, 4, 8, 16]))
        ret = future_return(x, 2)
        self.assertTrue(ret.iloc[:3].isna().all())
        self.assertAlmostEqual(ret.iloc[3], 3)

    def test_event_merge_and_nonoverlap(self):
        s = pd.Series(["growth", "growth", "none", "growth", "dividend", "dividend", np.nan, "dividend"],
                      index=pd.bdate_range("2024-01-03", periods=8))
        e = event_intervals(s)
        self.assertEqual(e.n_days.tolist(), [2, 1, 2, 1])
        self.assertTrue(e.left_censored.iloc[0] and e.right_censored.iloc[-1])
        self.assertEqual(disjoint(np.array([0, 1, 5, 9, 10]), 5).tolist(), [0, 5, 10])

    def test_rolling_unchanged_after_future_perturbation(self):
        x = ar_data(n=280)
        ratio = ar_data(phi=.8, n=280) / 4
        inputs = pd.DataFrame(dict(log_growth_price=x + ratio, log_dividend_price=x, log_ratio_price=ratio))
        changed = inputs.copy()
        changed.iloc[221:] += np.arange(len(changed)-221)[:, None]
        before = rolling(inputs, "price", sizes=(100,), step=20)
        after = rolling(changed, "price", sizes=(100,), step=20)
        pd.testing.assert_frame_equal(before[before.end <= x.index[220]], after[after.end <= x.index[220]])

    def test_prior_stages_unchanged(self):
        path = Path(__file__).resolve().parents[1] / "frozen_prior_files.json"
        files = json.loads(path.read_text("utf-8"))["files"]
        for relative, expected in files.items():
            with self.subTest(path=relative):
                self.assertEqual(sha256((ROOT / relative).read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main()
