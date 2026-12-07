import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path

import check_feasibility as f


class AllocationChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = f.tool_data()

    def test_eight_confirmed_capital_milestones_and_weights(self):
        self.assertEqual(f.CAPITALS, (500, 1000, 1500, 3000, 7500, 20000, 50000, 100000))
        self.assertEqual(len(f.NAMES), 8)
        for route in f.ROUTES.values():
            self.assertEqual(len(route), 8)
            for targets in route:
                self.assertEqual(sum(targets.values()), 100)
                self.assertEqual(targets["dividend"] + targets.get("growth", 0), 50)
                self.assertTrue(set(targets) <= set(f.ASSETS))
        self.assertEqual(f.ROUTES["B"][4], {"dividend": 40, "growth": 10, "bond_short_policy": 50})
        self.assertEqual(f.ROUTES["B"][6],
                         {"dividend": 40, "growth": 10, "bond_short_policy": 20, "bond_mid_gov": 30})

    def test_lot_and_commission_edges(self):
        one_lot = f.D("14167.3319")
        price = f.D("141.595")
        self.assertEqual(f.order(one_lot - f.D(".0001"), price), (0, 0, 0, 0))
        self.assertEqual(f.order(one_lot, price), (100, f.D("14159.5"), f.D("5"), f.D("2.8319")))
        self.assertEqual(f.order(f.D("250"), f.D("1.245")),
                         (100, f.D("124.50"), f.D("5"), f.D(".0249")))
        self.assertEqual(f.etf_cost(f.D("20000")), (f.D("6"), f.D("4")))

    def test_buying_results_and_missing_routes(self):
        cases = [("A", 0, "混合条件", 2, "120.4751", "25.1"),
                 ("B", 4, "混合条件", 3, "40.2602", ".68"),
                 ("B", 6, "场内整数", 3, None, None)]
        for route, index, mode, covered, cash, error in cases:
            target = f.ROUTES[route][index]
            result = f.simulate(f.CAPITALS[index], target, mode, self.evidence)
            self.assertEqual(result["coverage"], covered)
            if cash is not None:
                self.assertEqual(result["cash"], f.D(cash))
                self.assertEqual(result["l1"], f.D(error))
        for index, expected in ((6, 100), (7, 200)):
            targets = f.ROUTES["B"][index]
            mixed = f.simulate(f.CAPITALS[index], targets, "混合条件", self.evidence)
            self.assertEqual(mixed["legs"][-1]["shares"], expected)
            self.assertEqual(mixed["legs"][-1]["net"] / f.CAPITALS[index], f.D(".28319"))
            otc = f.simulate(f.CAPITALS[index], targets, "场外条件", self.evidence)
            self.assertEqual(otc["coverage"], 3)
            self.assertIsNone(otc["legs"][-1]["code"])
            self.assertIn("无同敞口", otc["legs"][-1]["status"])

    def test_conservation_across_all_64_cases(self):
        count = 0
        for route in f.ROUTES.values():
            for capital, targets in zip(f.CAPITALS, route):
                for mode in f.MODES:
                    count += 1
                    result = f.simulate(capital, targets, mode, self.evidence)
                    for leg in result["legs"]:
                        self.assertGreaterEqual(leg["cash"], 0)
                        self.assertEqual(leg["fees"],
                                         leg["commission"] + leg["slippage"] + leg["entry_fee"])
                        self.assertEqual(leg["budget"], leg["net"] + leg["cash"] + leg["fees"])
                        if leg["shares"] is not None:
                            self.assertEqual(leg["shares"] % f.LOT, 0)
                    self.assertEqual(sum(x["net"] for x in result["legs"]) + result["cash"], result["portfolio"])
                    self.assertEqual(result["portfolio"] + result["fees"], capital)
                    if mode == "理想":
                        self.assertEqual(result["l1_cash"], 0)
        self.assertEqual(count, 64)

    def test_correctly_maps_original_tree_dependencies(self):
        old = f.HERE.parent / "6.3.4-C/科技树与成长路线.md"
        new = f.HERE / "科技树编号与能力映射.md"
        old_rows = re.findall(r"^\| ([FTEMSR]\d) [^|]+\| ([^|]+)\|", old.read_text(encoding="utf-8"), re.M)
        new_rows = re.findall(r"^\| ([^|]+) \| ([FTEMSR]\d) \| (TREE:\w+) \| [^|]+\| ([^|]+)\| ([^|]+)\|",
                              new.read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(old_rows), 26)
        self.assertEqual(len(new_rows), 26)
        self.assertEqual(len({row[0] for row in new_rows}), 6)
        names = {old_id: new_id for _, old_id, new_id, _, _ in new_rows}
        self.assertEqual(len(set(names.values())), 26)
        for branch, old_id, new_id, deps, _ in new_rows:
            self.assertTrue(branch)
            original = dict(old_rows)[old_id].strip().replace("、", "，")
            self.assertEqual(deps.strip(), re.sub(r"[FTEMSR]\d", lambda m: names[m[0]], original))
            if old_id.startswith("S"):
                self.assertEqual(new_id, "TREE:STR0" + old_id[-1])
        reference_ids = {x for row in new_rows for x in re.findall(r"N\d\d", row[-1])}
        self.assertEqual(reference_ids, {f"N{i:02}" for i in range(1, 11)})
        self.assertTrue(all("N10" not in row[-2] for row in new_rows))

    def test_frozen_file_sha256(self):
        spec = json.loads((f.REPO / "project/results_stage4/frozen_baseline.json").read_text(encoding="utf-8"))
        relative_data = Path("project/runtime/snapshots") / spec["snapshot_id"] / "data"
        files = {relative_data / name: sha for name, sha in spec["frozen_input_files"].items()}
        for group in ("code_files_sha256", "stage4_files_sha256"):
            files.update({Path("project") / name: sha for name, sha in spec[group].items()})
        self.assertEqual(len(files), 27)
        for relative, sha in files.items():
            with self.subTest(path=relative):
                self.assertEqual(hashlib.sha256((f.REPO / relative).read_bytes()).hexdigest(), sha)

    def test_generated_table_and_user_summary_agree(self):
        with tempfile.TemporaryDirectory() as temp:
            result = Path(temp) / "summary.md"
            f.report(result)
            source = result.read_text(encoding="utf-8")
        self.assertEqual(source, (f.HERE / "八阶段本金可行性数表.md").read_text(encoding="utf-8"))
        brief = (f.HERE / "八阶段配置选择报告.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| ([\d,]+) \| ([^|]+) \| ([^|]+) \| [^|]+ \|$", brief, re.M)
        self.assertEqual(len(rows), 8)
        for i, (capital, col_a, col_b) in enumerate(rows):
            cap = int(capital.replace(",", ""))
            self.assertEqual(cap, f.CAPITALS[i])
            for route, column in (("A", col_a), ("B", col_b)):
                target = f.ROUTES[route][i]
                result = f.simulate(cap, target, "混合条件", self.evidence)
                self.assertEqual(column, f"{result['coverage']}/{len(target)} · {result['l1']:.2f} · {result['fees']:.2f}")


if __name__ == "__main__":
    unittest.main()
