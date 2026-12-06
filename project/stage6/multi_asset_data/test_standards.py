"""Numerical checks for the B1 research adapter, using artificial inputs."""
from types import SimpleNamespace
import unittest

import exchange_calendars as xc
import numpy as np
import pandas as pd

from stage6.multi_asset_data.build import clock_columns, market_quotes, span, time_grids
from stage6.multi_asset_data.catalog import registry
from stage6.multi_asset_data.standards import (
    cash_id_count, common_intervals, evidence_flags, fx_levels, known_asof,
    parse_levels, point_asof, segments, to_intervals, validate_fee_basis,
)


def levels(values, dates=None):
    index = pd.date_range("2024-01-02", periods=len(values)) if dates is None else pd.to_datetime(dates)
    return pd.Series(values, index=index, dtype=float)


class StandardsTest(unittest.TestCase):
    def test_duplicate_dates(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse_levels(pd.DataFrame({"date": ["2024-01-02"] * 2, "close": [1, 2]}))

    def test_unordered_dates(self):
        with self.assertRaisesRegex(ValueError, "unordered"):
            parse_levels(pd.DataFrame({"date": ["2024-01-03", "2024-01-02"], "close": [1, 2]}))

    def test_invalid_levels(self):
        for value in [0, -1, np.inf, "unavailable"]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "invalid"):
                parse_levels(pd.DataFrame({"date": ["2024-01-02"], "close": [value]}))

    def test_missing_expected_session_is_not_flat_or_joined(self):
        marks = levels([1, 2, 3, 4]).drop(pd.Timestamp("2024-01-03"))
        dense = to_intervals(marks, basis="price", expected=pd.date_range("2024-01-02", periods=4))
        self.assertEqual(dense.start.tolist(), [pd.Timestamp("2024-01-04")])
        self.assertAlmostEqual(dense.v.iloc[0], 1 / 3)
        compact = to_intervals(marks, basis="price")
        self.assertEqual((compact.start.iloc[0], compact.end.iloc[0]),
                         (pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-04")))

    def test_price_index_distinct_from_total_return_index(self):
        price = to_intervals(levels([100, 95]), basis="price")
        total = to_intervals(levels([100, 102]), basis="total_return_index")
        self.assertAlmostEqual(price.v.iloc[0], -.05)
        self.assertAlmostEqual(total.v.iloc[0], .02)

    def test_dividend_and_split_old_share_units(self):
        marks = levels([100, 48, 49])
        events = pd.DataFrame({"cash": [4], "split": [2]}, index=marks.index[1:2])
        result = to_intervals(marks, basis="raw_etf_economic", actions=events)
        self.assertAlmostEqual(result.v.iloc[0], 0.)
        self.assertAlmostEqual(result.v.iloc[1], 49 / 48 - 1)

    def test_split_only(self):
        marks = levels([1.2, .6])
        events = pd.DataFrame({"cash": [0], "split": [2]}, index=marks.index[1:])
        self.assertAlmostEqual(to_intervals(marks, basis="unit_nav_economic", actions=events).v.iloc[0], 0.)

    def test_duplicate_unmatched_and_invalid_actions(self):
        marks = levels([1., 1.])
        for dates, splits in [
            ([marks.index[1], marks.index[1]], [1, 1]),
            ([pd.Timestamp("2023-01-03")], [1]),
            ([marks.index[1]], [0]),
        ]:
            with self.assertRaises(ValueError):
                events = pd.DataFrame({"cash": 0, "split": splits}, index=dates)
                to_intervals(marks, basis="unit_nav_economic", actions=events)

    def test_cannot_adjust_reinvested_series(self):
        marks = levels([1., .99])
        events = pd.DataFrame({"cash": [.01], "split": [1]}, index=marks.index[1:])
        with self.assertRaisesRegex(ValueError, "double adjustment"):
            to_intervals(marks, basis="total_return_index", actions=events)

    def test_fees_embedded_guard(self):
        validate_fee_basis("yes", 0)
        validate_fee_basis("no", .002)
        for flag in ("yes", "embedded_in_tool_price", "unknown"):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "embedded or unverified"):
                validate_fee_basis(flag, .002)

    def test_exchange_direction_and_missing(self):
        usd = levels([10, 11, 12])
        fx = levels([7, np.nan, 7.35])
        converted = fx_levels(usd, fx, direction="CNY_per_USD")
        self.assertAlmostEqual(converted.iloc[-1] / converted.iloc[0], 1.2 * 1.05)
        self.assertTrue(pd.isna(converted.iloc[1]))
        for bad_fx, direction in [(1/fx, "CNY_per_USD"), (fx, "USD_per_CNY")]:
            with self.assertRaises(ValueError):
                fx_levels(usd, bad_fx, direction=direction)

    def test_us_dst_early_close_and_exchange_holiday(self):
        dates = pd.to_datetime(["2024-03-08", "2024-03-11", "2024-07-03", "2024-07-04"])
        cn, us = time_grids(dates, xc.get_calendar("XNYS", start="2024-03-01", end="2024-07-08"))
        close = us.set_index("date").close_utc
        self.assertEqual(cn.close_utc.dt.hour.tolist(), [7] * 4)
        self.assertEqual([close[day].hour for day in dates[:3]], [21, 20, 17])
        self.assertNotIn(dates[-1], close.index)

    def test_future_foreign_close_not_used(self):
        source = pd.DataFrame({"us": pd.to_datetime(["2024-01-02T21:00Z", "2024-01-03T21:00Z"], utc=True),
                               "value": [1., 2.]})
        target = pd.DataFrame({"close_utc": pd.to_datetime(["2024-01-03T07:00Z"], utc=True)})
        self.assertEqual(point_asof(source, target, clock="us").value.iloc[0], 1.)

    def test_valuation_does_not_prove_public_availability(self):
        instant = pd.Timestamp("2024-01-03T07:00Z")
        rows = pd.DataFrame({"valuation_utc": [instant, instant, instant],
                             "available_utc": [pd.NaT, instant + pd.Timedelta(hours=1), instant]})
        self.assertEqual(known_asof(rows, instant).index.tolist(), [2])

    def test_clocks_attached_to_both_endpoints(self):
        marks = levels([1., 2.])
        cn, us = time_grids(marks.index, xc.get_calendar("XNYS", start="2024-01-02", end="2024-01-08"))
        spec = next(s for s in registry() if s.series=="CN300_TR")
        intervals = clock_columns(to_intervals(marks, basis="price"), spec, cn, us)
        self.assertEqual(intervals.start_valuation_utc.iloc[0], pd.Timestamp("2024-01-02T07:00Z"))
        self.assertEqual(intervals.valuation_utc.iloc[0], pd.Timestamp("2024-01-03T07:00Z"))
        self.assertTrue(intervals.available_utc.isna().all())

    def test_halt_preserves_mark_without_trading(self):
        dates = pd.to_datetime(["2021-02-05", "2021-02-08", "2021-02-09"])
        cn, _ = time_grids(dates, xc.get_calendar("XNYS", start="2021-02-01", end="2021-02-12"))
        quotes = pd.DataFrame({"date": dates, "open": [1.2, 1.2, 1.3], "close": [1.2, 1.2, 1.35]})
        spec = SimpleNamespace(instrument="159915", series="test", use="historical_execution_proxy")
        result = market_quotes(quotes, cn, spec)
        self.assertEqual(result.status.tolist(), ["observed_trade", "known_halt", "observed_trade"])
        self.assertAlmostEqual(result.mark.iloc[1], 1.2)
        self.assertEqual(result.stale_days.tolist(), [0, 3, 0])
        self.assertTrue(pd.isna(result.execution_open.iloc[1]))
        self.assertFalse(result.return_eligible.iloc[2])

    def test_conversion_segments_never_bridge(self):
        marks = levels([1, 1.1, 5, 5.1])
        separate = segments(marks, [("old", None, "2024-01-03"), ("new", "2024-01-04", None)])
        self.assertEqual([len(to_intervals(s, basis="price")) for s in separate.values()], [1, 1])
        self.assertAlmostEqual(to_intervals(separate["new"], basis="price").v.iloc[0], .02)

    def test_exact_intervals_require_same_start_and_end(self):
        a = to_intervals(levels([1., 2., 3., 4.]), basis="price")
        b = to_intervals(levels([1., 3., 4.], ["2024-01-02","2024-01-04","2024-01-05"]), basis="price")
        joined = common_intervals(a, b)
        self.assertEqual(joined.start.tolist(), [pd.Timestamp("2024-01-04")])
        first, last, count, longest, *_ = span(joined)
        self.assertEqual((str(first), str(last), count, longest), ("2024-01-04", "2024-01-05", 1, 1))

    def test_same_exposure_share_classes_are_not_counted_twice(self):
        gold = [s for s in registry() if s.instrument in {"000216", "000217", "518880"}]
        self.assertGreater(len(gold), 3)
        self.assertEqual(cash_id_count(gold), 1)

    def test_incomplete_evidence_stays_incomplete(self):
        for actions, source, time, quote in [(False, True, True, True), (True, True, False, True),
                                              (True, True, True, False), (True, False, True, True)]:
            flags = evidence_flags(actions_checked=actions, source_checked=source, quote=quote, timing=time)
            self.assertFalse(flags["execution_evidence"])


if __name__ == "__main__":
    unittest.main()
