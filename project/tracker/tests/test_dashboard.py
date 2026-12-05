from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.config import ROOT
from tracker.store import Store
from tracker.update import update

from test_tracker import AFTER_CLOSE, FixtureProvider


class DashboardTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.patch_env = patch.dict(os.environ, {"ROTATION_TRACKER_RUNTIME": str(Path(folder.name))})
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        self.app = AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=20).run()

    def test_five_pages_and_each_plot_render(self):
        for page, count in [
            ("策略总览", 1), ("历史指标", 3), ("模拟组合", 2), ("策略对照", 2), ("数据管理", 0),
        ]:
            with self.subTest(page=page):
                self.app.radio[0].set_value(page).run()
                self.assertFalse(self.app.exception, self.app.exception)
                self.assertEqual(len(self.app.get("plotly_chart")), count)
        self.assertEqual(self.app.button[0].label, "手动更新数据")

    def test_interval_filter_updates_comparison(self):
        self.app.radio[0].set_value("策略对照").run()
        self.app.date_input[0].set_value((date(2024, 1, 9), date(2024, 1, 10))).run()
        self.assertFalse(self.app.exception, self.app.exception)
        frame = self.app.dataframe[0].value
        self.assertEqual(len(frame), 5)
        self.assertEqual(frame.loc[frame["策略"].eq("75/25 动态轮动"), "调仓次数"].iloc[0], 1)

    def test_update_button_reports_error_and_other_pages_still_render(self):
        self.app.radio[0].set_value("数据管理").run()
        with patch("tracker.view.update", side_effect=lambda: update(Store(), FixtureProvider("offline"), now=AFTER_CLOSE)):
            self.app.button[0].click().run()
        self.assertFalse(self.app.exception, self.app.exception)
        self.assertIn("模拟网络超时", self.app.error[0].value)
        self.app.radio[0].set_value("策略总览").run()
        self.assertFalse(self.app.exception, self.app.exception)
        self.assertEqual(len(self.app.get("plotly_chart")), 1)
        self.assertIn("上次有效快照", self.app.warning[0].value)

    def test_update_button_activates_snapshot_and_refreshes_calculations(self):
        old_ratio = self.app.metric[0].value
        self.app.radio[0].set_value("数据管理").run()
        with patch("tracker.view.update", side_effect=lambda: update(Store(), FixtureProvider(), now=AFTER_CLOSE)):
            self.app.button[0].click().run()
        self.assertFalse(self.app.exception, self.app.exception)
        self.assertTrue(any("追加 3 个交易日" in widget.value for widget in self.app.success))
        self.app.radio[0].set_value("策略总览").run()
        self.assertFalse(self.app.exception, self.app.exception)
        self.assertNotEqual(old_ratio, self.app.metric[0].value)
        self.assertTrue(any("2026-12-04" in widget.value for widget in self.app.markdown))
