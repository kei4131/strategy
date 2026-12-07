"""Check the R1 audit fields and reproducibility against the original B1 cache."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from stage6.multi_asset_data import build

ACTION_FILES = {
    "159915": build.FROZEN + "etf_159915_actions.csv",
    "512890": build.FROZEN + "etf_512890_actions.csv",
    "511010": build.BOND + "511010_cash_actions.csv",
    "511520": build.BOND + "511520_cash_actions.csv",
}
BASELINE = os.getenv("B1_R1_ORIGINAL_AUDIT")
AUDIT = os.getenv("B1_R1_AUDIT")


class InputAuditTest(unittest.TestCase):
    def test_action_reads_track_hashes_even_when_no_events_and_after_mutation(self):
        dates = pd.to_datetime(["2024-01-02", "2024-01-03"])
        levels = pd.Series([1., 1.], index=dates)
        header = b"date,dividend_per_old_share,shares_per_old_share\n"
        with TemporaryDirectory() as tmp, patch.object(build, "ROOT", Path(tmp)):
            tracked = set()
            for code, name in ACTION_FILES.items():
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(header)
                actions = build.action_frame(code, levels, None, None, tracked)
                self.assertTrue(actions.empty)
            expected = hashlib.sha256(header).hexdigest()
            original = build.input_hashes(tracked)
            self.assertEqual(original, dict.fromkeys(ACTION_FILES.values(), expected))
            for name in ACTION_FILES.values():
                with self.subTest(name=name):
                    path = Path(tmp) / name
                    path.write_bytes(header + b"2024-01-03,0.1,1\n")
                    updated = build.input_hashes(tracked)
                    self.assertEqual(updated[name], hashlib.sha256(path.read_bytes()).hexdigest())
                    self.assertNotEqual(updated[name], original[name])
                    self.assertEqual({k: v for k, v in updated.items() if k != name},
                                     {k: v for k, v in original.items() if k != name})
                    path.write_bytes(header)
            path = Path(tmp) / "empty.csv"
            path.touch()
            build.record_input(path, tracked)
            self.assertEqual(build.input_hashes(tracked)["empty.csv"], hashlib.sha256(b"").hexdigest())

    def test_invalid_price_counts_source_rows_not_bad_cells_or_missing_rows(self):
        raw = pd.DataFrame({"close": [1., -2., None, "bad", float("inf"), 2.],
                            "open": [0., 0., None, 1., 1., 3.]})
        self.assertEqual(build.count_invalid_prices(raw, "close", "L3"), 4)
        self.assertEqual(build.count_invalid_prices(raw, "close", "L2"), 3)

    def test_strategy_freeze(self):
        spec = json.loads((build.ROOT / "project/results_stage4/frozen_baseline.json").read_text())
        files = {build.FROZEN + name: sha for name, sha in spec["frozen_input_files"].items()}
        for group in ("code_files_sha256", "stage4_files_sha256"):
            files.update({"project/" + name: sha for name, sha in spec[group].items()})
        self.assertEqual(len(files), 27)
        for name, sha in files.items():
            with self.subTest(name=name):
                self.assertEqual(build.digest(build.ROOT / name), sha)


@unittest.skipUnless(BASELINE and AUDIT, "set B1_R1_ORIGINAL_AUDIT and B1_R1_AUDIT after local rebuild")
class RebuiltAuditTest(unittest.TestCase):
    def setUp(self):
        self.audit = Path(AUDIT)
        self.original = Path(BASELINE)
        self.before = json.loads((self.original / "manifest.json").read_text(encoding="utf8"))
        self.after = json.loads((self.audit / "manifest.json").read_text(encoding="utf8"))

    def test_build_manifest_tracks_real_action_inputs_and_code_dependencies(self):
        expected = {name: build.digest(build.ROOT / name) for name in ACTION_FILES.values()}
        self.assertEqual(self.after["inputs"], self.before["inputs"] | expected)
        self.assertEqual(self.after["code_dependencies"], {
            name: build.digest(build.ROOT / name) for name in build.CODE_DEPENDENCIES})

    def test_split_quality_counts_and_arithmetic(self):
        quality = pd.read_csv(self.audit / "quality.csv").set_index("series")
        detail = pd.read_csv(self.audit / "action_audit.csv").set_index("series")
        bridge = pd.read_csv(self.audit / "verified_action_bridges.csv").iloc[0]
        self.assertEqual(bridge.action_date, "2022-03-29")
        self.assertAlmostEqual(bridge.return_economic, 2 * 1.39 / 2.735 - 1, places=14)
        fields = ["invalid_price_records", "unmatched_action_records",
                  "bridged_action_records", "unresolved_action_records"]
        self.assertNotIn("invalid_or_unmatched", quality.columns)
        self.assertEqual(quality.loc["ETF_513500", fields].to_list(), [0, 1, 1, 0])
        self.assertEqual(int(quality.invalid_price_records.sum()), 0)
        self.assertEqual(int(quality.bridged_action_records.sum()), 1)
        self.assertEqual(int(quality.unresolved_action_records.sum()), 0)
        self.assertTrue(quality.loc[detail.index, "unmatched_action_records"].eq(detail.unmatched).all())

    def test_scope_and_evidence_for_official_csi_series(self):
        h00300 = pd.read_csv(self.audit / "sequence_metadata.csv").set_index("series").loc["CN300_TR"]
        self.assertEqual(h00300.source, "CSI H00300")
        self.assertEqual(h00300.crosscheck, "provider_definition_only")
        self.assertEqual(h00300.use, "conditional_index_research")
        self.assertFalse(h00300.source_crosscheck)
        self.assertIn("independently unverified", h00300.gap)

    def test_data_outputs_unchanged(self):
        self.assertEqual(self.before["private_outputs"], self.after["private_outputs"])
        unchanged = set(self.before["public_outputs"]) - {"quality.csv", "sequence_metadata.csv"}
        for name in unchanged:
            with self.subTest(name=name):
                self.assertEqual((self.original / name).read_bytes(), (self.audit / name).read_bytes())
        self.assertIn("common_samples.csv", unchanged)
        self.assertIn("action_audit.csv", unchanged)
        before = pd.read_csv(self.original / "quality.csv").drop(columns="invalid_or_unmatched")
        after = pd.read_csv(self.audit / "quality.csv")
        pd.testing.assert_frame_equal(before, after[before.columns])


if __name__ == "__main__":
    unittest.main()
