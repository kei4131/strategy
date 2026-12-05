from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from filelock import FileLock
import numpy as np
import pandas as pd

from src.config import DATA_DIR, END_DATE, ETF_CODES, ROOT
from src.market_data import CALENDAR_NAME, PRICE_COLUMNS
from stage2.analysis import metrics
from tracker.config import SHANGHAI
from tracker.research import comparison, compute
from tracker.store import Snapshot, Store
from tracker.update import latest_closed_date, update


AFTER_CLOSE = datetime(2026, 12, 4, 21, tzinfo=SHANGHAI)
ADDED = ["2026-12-02", "2026-12-03", "2026-12-04"]


class FixtureProvider:
    """Fictional bars for isolated updater tests only."""

    def __init__(self, problem=None):
        self.problem = problem
        self.calls = 0

    def calendar(self, destination):
        self.calls += 1
        if self.problem == "offline":
            raise TimeoutError("模拟网络超时")
        calendar = pd.read_csv(DATA_DIR / CALENDAR_NAME)
        calendar.to_csv(destination / CALENDAR_NAME, index=False)

    def batch(self, start, end, destination):
        self.calls += 1
        dates = ADDED + ["2026-12-07"]
        for name, date_col, close_col in [("399006.csv", "date", "close"), ("H30269.csv", "日期", "收盘")]:
            existing = pd.read_csv(DATA_DIR / name).set_index("date").loc[END_DATE, "close"]
            factors = [1.01, 1.02, 1.03, 3.0] if name == "399006.csv" else [1.001, 1.002, 1.003, 3.0]
            prices = pd.DataFrame({date_col: dates, close_col: [existing * x for x in factors]})
            if self.problem == "gap" and name == "H30269.csv":
                prices = prices.drop(1)
            if self.problem == "anomaly" and name == "399006.csv":
                prices.loc[0, close_col] *= 3
            prices.to_csv(destination / name, index=False)
        for code in ETF_CODES.values():
            bars = pd.read_csv(DATA_DIR / f"etf_{code}_raw.csv").set_index("date").loc[END_DATE]
            prices = pd.DataFrame({
                "date": dates,
                **{column: [bars[column] * x for x in [1.01, 1.02, 1.03, 3.0]] for column in PRICE_COLUMNS},
                "volume": bars["volume"],
            })
            if self.problem == "duplicate" and code == "159915":
                prices.loc[1, "date"] = dates[0]
            if self.problem == "ohlc" and code == "512890":
                prices.loc[1, "low"] = prices.loc[1, "high"] * 2
            prices.to_csv(destination / f"etf_{code}_raw.csv", index=False)
            filename = f"etf_{code}_actions.csv"
            actions = pd.read_csv(DATA_DIR / filename)
            if self.problem == "actions" and code == "512890":
                actions.loc[0, "shares_per_old_share"] = 4
            actions.to_csv(destination / filename, index=False)


class TrackerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_research = compute(Snapshot("seed", DATA_DIR, END_DATE, None))

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))

    def test_all_five_historical_experiments_match_stage_two(self):
        old_path = ROOT / "results_stage2" / "performance.csv"
        old = pd.read_csv(old_path).query("period == 'full'").set_index("strategy")
        self.assertEqual(set(old.index), set(self.seed_research.portfolios))
        fields = ["ending_nav", "cagr", "total_return", "max_drawdown", "annual_volatility",
                  "sharpe", "annual_turnover", "executions", "rebalances", "transaction_cost"]
        for key, (daily, trades) in self.seed_research.portfolios.items():
            outcome = metrics(daily)
            np.testing.assert_allclose([outcome[name] for name in fields], old.loc[key, fields].to_numpy(float),
                                       rtol=1e-12, atol=1e-9)
            recorded = pd.read_csv(ROOT / "results_stage2" / "strategies" / key / "trades.csv", parse_dates=["date"])
            self.assertEqual(recorded["date"].tolist(), trades["date"].tolist())

    def test_append_and_recompute_without_mutating_originals_or_overrunning_calendar(self):
        source_files = {f: sha256(f.read_bytes()).hexdigest() for f in DATA_DIR.glob("*.csv")}
        provider = FixtureProvider()
        result = update(self.store, provider, now=AFTER_CLOSE)
        self.assertEqual(result["status"], "updated", result)
        snap = self.store.active()
        self.assertEqual(snap.end_date, ADDED[-1])
        current = compute(snap)
        self.assertEqual(len(current.indicators), len(self.seed_research.indicators) + 3)
        self.assertEqual(current.indicators["date"].iloc[-1].date().isoformat(), ADDED[-1])
        self.assertNotEqual(current.state["ratio"], self.seed_research.state["ratio"])
        self.assertTrue(np.isfinite(current.state["recent"]))
        self.assertEqual(current.schedule["date"].iloc[-1].date().isoformat(), ADDED[-1])
        self.assertTrue((snap.data_dir / "399006.csv").exists())
        self.assertEqual(
            {f: sha256(f.read_bytes()).hexdigest() for f in DATA_DIR.glob("*.csv")}, source_files,
        )
        for key, (daily, _) in self.seed_research.portfolios.items():
            np.testing.assert_allclose(current.portfolios[key][0]["nav"].iloc[:len(daily)], daily["nav"])
        same = update(self.store, provider, now=AFTER_CLOSE)
        self.assertEqual((same["status"], provider.calls), ("unchanged", 2))

    def test_provider_failures_and_invalid_data_leave_the_pointer_untouched(self):
        for problem, detail in (
            ("offline", "超时"), ("gap", "缺失"), ("duplicate", "重复日期"),
            ("ohlc", "invalid OHLC"), ("actions", "已归档公司行动"), ("anomaly", "需要核验"),
        ):
            with self.subTest(problem=problem):
                result = update(self.store, FixtureProvider(problem), now=AFTER_CLOSE)
                self.assertEqual(result["status"], "error", result)
                self.assertIn(detail, result["message"])
                self.assertEqual(self.store.active().end_date, END_DATE)
                self.assertFalse((self.store.root / "CURRENT.json").exists())
                self.assertTrue((self.store.root / "logs" / f"{result['id']}.json").exists())
        self.assertEqual(len(self.store.logs()), 6)
        self.assertEqual(compute(self.store.active()).state["date"].date().isoformat(), END_DATE)

    def test_existing_incremented_snapshot_remains_usable_offline(self):
        updated = update(self.store, FixtureProvider(), now=AFTER_CLOSE)
        before = (self.store.root / "CURRENT.json").read_bytes()
        after = datetime(2026, 12, 7, 21, tzinfo=SHANGHAI)
        failure = update(self.store, FixtureProvider("offline"), now=after)
        self.assertEqual((updated["status"], failure["status"]), ("updated", "error"))
        self.assertEqual((self.store.root / "CURRENT.json").read_bytes(), before)
        self.assertEqual(compute(self.store.active()).state["date"].date().isoformat(), ADDED[-1])

    def test_busy_update_does_not_publish(self):
        with FileLock(self.store.root / "update.lock"):
            provider = FixtureProvider()
            result = update(self.store, provider, now=AFTER_CLOSE)
        self.assertEqual((result["status"], provider.calls), ("busy", 0))

    def test_only_closed_daily_bars_are_eligible(self):
        during = datetime(2026, 12, 4, 13, tzinfo=SHANGHAI)
        self.assertEqual(latest_closed_date(during), date(2026, 12, 3))
        self.assertEqual(latest_closed_date(AFTER_CLOSE), date(2026, 12, 4))
        result = update(self.store, FixtureProvider(), now=during, as_of="2026-12-04")
        self.assertEqual(result["status"], "error")
        self.assertIn("尚未", result["message"])

    def test_terminal_target_uses_calendar_but_never_fills_a_future_open(self):
        short = compute(Snapshot("short", DATA_DIR, "2020-07-16", None))
        self.assertEqual(short.state["candidate"], "dividend")
        self.assertEqual(short.state["signal"], "dividend")
        self.assertTrue(short.state["confirmed"])
        self.assertGreaterEqual(short.state["streak"], 5)
        self.assertEqual(short.state["pending_date"], pd.Timestamp("2020-07-17"))
        self.assertEqual(short.state["last_execution"], pd.Timestamp("2019-05-13"))
        self.assertEqual(short.state["target_weights"], (.25, .75, 0))
        self.assertGreater(short.state["actual_weights"][0], .5)
        for key, (daily, _) in short.portfolios.items():
            base = self.seed_research.portfolios[key][0]
            np.testing.assert_allclose(daily["nav"], base["nav"].iloc[:len(daily)])

    def test_comparison_range_preserves_previous_positions(self):
        first, last = date(2024, 1, 9), date(2024, 1, 10)
        windows, summary = comparison(self.seed_research.portfolios, first, last)
        self.assertEqual(len(windows), 5)
        result = windows["rotation_75"]
        np.testing.assert_allclose(result["relative_nav"], (1 + result["daily_return"]).cumprod())
        self.assertEqual(summary["rotation_75"]["rebalances"], 1)


if __name__ == "__main__":
    unittest.main()
