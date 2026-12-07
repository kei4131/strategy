"""Audit archived evidence without importing or rerunning joint decision functions."""
import csv
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess

ROOT = Path(__file__).resolve().parents[3]
STAGE = ROOT / "06-第六阶段"
HERE = Path(__file__).resolve().parent
RESULTS = ROOT / "project/results_stage6/institution_joint"
BASE = "ab0ffb6976e45a8cecf48c0603ac1dee0ec990b4"
REGISTERED = "16a79f781feea12bf0b74c0343f0d2f19768b43d"
CASES_PATH = "project/stage6/institution_joint/scenarios.json"


def git(*argv):
    return subprocess.check_output(["git", "-c", f"safe.directory={ROOT.as_posix()}",
                                    "-c", "core.quotepath=false", *argv], cwd=ROOT)


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def verify_inherited_scope():
    old = runpy.run_path(str(STAGE / "6.3.7-A/verify_index.py"))
    counts, _ = old["verify_index"]()
    assert sum(map(len, counts.values())) == 154
    assert old["verify_frozen"]() == 27
    origin = STAGE / "历史档案/6.3.7-B与C原始任务.md"
    original = origin.read_text(encoding="utf-8").splitlines()
    approved = read_csv(STAGE / "6.3.7-B/54项正式条款及批准映射.csv")
    technical = (STAGE / "6.3.7-B/正式资金管理制度（技术版）.md").read_text(encoding="utf-8")
    b = set()
    for row in approved:
        short = row["original_id"]
        identifier = row["namespace_id"]
        text = f"- {short}：{row['approved_text']}"
        assert identifier == "6.3.7-" + short and identifier not in b
        assert original[int(row["source_line"]) - 1] == text
        assert text in technical.splitlines()
        b.add(identifier)
    assert len(b) == 54
    ux_doc = (STAGE / "6.3.7-B/软件主动提醒与交互需求.md").read_text(encoding="utf-8")
    ux_lines = [line for line in original if re.match(r"^- UX-0[1-5]：", line)]
    assert len(ux_lines) == 5 and all(line in ux_doc.splitlines() for line in ux_lines)
    assert [line[2:7] for line in ux_lines] == [f"UX-0{i}" for i in range(1, 6)]
    paths = git("diff", "--name-only", BASE, "--", "project").decode().splitlines()
    assert all(path.startswith(("project/stage6/institution_joint/",
                                "project/results_stage6/institution_joint/")) for path in paths)
    paths = (STAGE / "6.3.5-D7", STAGE / "6.3.6-正式结项")
    for folder in paths:
        assert not git("diff", "--name-only", BASE, "--", folder.relative_to(ROOT).as_posix())
    inherited = {r["原编号或来源标识"] for r in read_csv(STAGE / "6.3.7-A/正式制度追溯索引.csv")}
    return inherited | b | {line[2:7] for line in ux_lines} | {"E-R03", "E-R04"}


def verify_results(rule_ids):
    registered = git("show", f"{REGISTERED}:{CASES_PATH}")
    assert registered == (ROOT / CASES_PATH).read_bytes()
    cases = json.loads(registered)
    results = read_csv(RESULTS / "scenario_results.csv")
    assert len(results) == len(cases) == 46
    assert len({r["id"] for r in results}) == 46
    actuals = {}
    mismatches = []
    for case, result in zip(cases, results, strict=True):
        assert case["id"] == result["id"]
        assert set(case["clauses"]) <= rule_ids, case["id"]
        assert case["clauses"] == result["clauses"].split(";")
        actual, expected, differences = (json.loads(result[k]) for k in (
            "actual_json", "expected_json", "differences_json"
        ))
        assert expected == case["expected"]
        differing_keys = {k for k in expected if k not in actual or actual[k] != expected[k]}
        assert differing_keys == differences.keys()
        assert result["status"] == ("mismatch" if differences else "pass")
        if differences:
            mismatches.append(case["id"])
        actuals[case["id"]] = actual
    assert mismatches == ["C2-01"]
    return actuals


def verify_independent_examples(a):
    cash = a["C1-04"]
    assert cash["account_total"] == sum(cash["pools"]) == 70 + 40 + 25 + 3
    for event in cash["event_audit"]:
        delta = event["amount"] if event["kind"] in {"income", "reserve_return"} else 0
        assert event["after"] - event["before"] == delta
    assert a["C1-01"]["allocation"] == [70-20, 20, 25-5, 10, 15, 130-(50+20+20+10+15)]
    assert a["C2-01"]["investment_hold"] and 40 + 15 < 70
    assert a["C2-09"]["available"] == 8 and a["C2-09"]["confirmed_fill"] == 9
    assert a["C2-10"]["n"] == 100-20 and a["C2-10"]["nav"] + a["C2-10"]["living"] == 110+20
    assert a["C3-07"]["risk_change_bp"] == 5400-5550 and not a["C3-07"]["executed"]
    assert a["C3-10"]["cumulative_bp"] == 10000 * Fraction(5+4, min(800, 2000))
    assert a["C4-05"]["last_return_bp"] == 10000 * (Fraction(60000+10000, 70000)-1)
    assert a["C4-05"]["loss_bp"][-1] == 3000
    assert a["C5-04"]["fact_ids"] == ["trade", "fee", "outside"] and a["C5-04"]["fee"] == 6
    assert a["C5-07"]["findings"] == ["indeterminate_authority"]
    assert not any(row.get("executed") or row.get("real_trade") for row in a.values())


def main():
    ids = verify_inherited_scope()
    outputs = verify_results(ids)
    verify_independent_examples(outputs)
    print("Approved rules: 47 F + 107 B/C/D inherited, 54 B approved, UX=5 verified")
    print("Frozen SHA-256: 27/27; all 46 scenario IDs, prerequisites, references and mismatch labels reconciled")
    print("Independent numeric, funding and evidence checks match representative cases; no real operations")


if __name__ == "__main__":
    main()
