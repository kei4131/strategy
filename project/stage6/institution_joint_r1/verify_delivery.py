"""Independently reconcile frozen inputs and recorded before/after evidence."""
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

ROOT = Path(__file__).resolve().parents[3]
STAGE = ROOT / "06-第六阶段"
BASE = "769ea6ad42dd93b8cbddc0fd22997eb2cb1fdd35"
REG = "d3996223ee8f677f36dec3cf03584d359162b402"
C_OLD = ROOT / "project/results_stage6/institution_joint/scenario_results.csv"
OUT = ROOT / "project/results_stage6/institution_joint_r1"
REG_PATH = Path(__file__).with_name("preregistered.json")


def git(*args):
    return subprocess.check_output(["git", "-c", f"safe.directory={ROOT.as_posix()}", *args], cwd=ROOT)


def require_unchanged():
    protected = [
        "project/stage6/institution_joint", "project/results_stage6/institution_joint",
        "project/stage6/admission_validation", "project/results_stage4", "06-第六阶段/6.3.7-A",
        "06-第六阶段/6.3.7-B", "06-第六阶段/6.3.7-C", "06-第六阶段/6.3.6-正式结项",
        "06-第六阶段/6.3.5-D7",
    ]
    assert not git("diff", "--name-only", BASE, "--", *protected)
    a = runpy.run_path(str(STAGE / "6.3.7-A/verify_index.py"))
    counts, _ = a["verify_index"]()
    assert sum(len(values) for values in counts.values()) == 154
    assert a["verify_frozen"]() == 27
    with C_OLD.open(encoding="utf-8", newline="") as stream:
        old = list(csv.DictReader(stream))
    assert len(old) == 46 and sum(r["status"] == "pass" for r in old) == 45
    mismatch, = [r for r in old if r["status"] == "mismatch"]
    assert mismatch["id"] == "C2-01"
    assert json.loads(mismatch["expected_json"])["investment_hold"] is False
    assert json.loads(mismatch["actual_json"])["investment_hold"] is True
    assert hashlib.sha256(C_OLD.read_bytes()).hexdigest() == (
        "dbb49f0744009b2f43c0c09a3e16987bebc1202ddb01b8effb28f5f16d8f3e5e"
    )
    return mismatch["id"]


def main():
    require_unchanged()
    assert REG_PATH.read_bytes() == git("show", f"{REG}:{REG_PATH.relative_to(ROOT).as_posix()}")
    cases = json.loads(REG_PATH.read_bytes())
    baseline = json.loads((OUT / "baseline_before.json").read_bytes())
    after = json.loads((OUT / "outcomes_after.json").read_bytes())
    matrix_path = STAGE / "6.3.7-C-R1/修正前后对照与制度追溯.csv"
    with matrix_path.open(encoding="utf-8", newline="") as stream:
        matrix = list(csv.DictReader(stream))
    assert len(matrix) == len(cases) == len(baseline) == len(after) == 41
    for case, before, result, row in zip(cases, baseline, after, matrix, strict=True):
        assert case["id"] == before["id"] == result["id"] == row["id"]
        assert case["expected"] == json.loads(row["registered_expected"])
        assert result["actual"] == json.loads(row["after_actual"])
        assert case["rules"] == row["formal_rules"].split(";")
        delta = {key for key, value in case["expected"].items()
                 if key not in result["actual"] or result["actual"][key] != value}
        assert not delta and result["status"] == row["after_status"] == "pass"
    before = {r["id"]: r for r in baseline}
    actual = {r["id"]: r["actual"] for r in after}
    assert before["R1-01-02"]["actual"]["days"] == 30
    assert actual["R1-01-02"]["elapsed"] == (date(2026, 1, 30)-date(2026, 1, 1)).days
    assert not actual["R1-01-02"]["qualified"] and actual["R1-01-03"]["qualified"]
    assert before["R1-01-07"]["actual"]["enabled"] and not actual["R1-01-07"]["enabled"]
    assert before["R1-02-05"]["actual"]["decision"] == "precheck_pass"
    assert actual["R1-02-05"]["decision"] == "indeterminate_risk_evidence"
    assert actual["R1-02-06"]["dynamic_change_bp"] == 730-700
    assert actual["R1-02-06"]["equity_change_bp"] == 5400-5550
    assert actual["R1-03-04"]["routine_available"] == 0
    assert actual["R1-03-04"]["history"][1]["detail"][1]["scope"] == "migration"
    assert actual["R1-03-05"]["routine_available"] == 9
    for key in ("R1-04-01", "R1-04-02", "R1-04-03"):
        item = actual[key]
        assert item["actual_income"] == item["unapplied"] + item["living_after"] - 40 + (
            sum(item["reserve_after"]) - 5
        ) + item["candidate"]
        assert not item["authorized"]
    assert actual["R1-05-03"]["facts"][0]["amount"] == 6
    assert actual["R1-05-03"]["findings"] != actual["R1-05-04"]["findings"]
    print("Independent output review: 41 rows match the locked prerequisites and exact expected fields")
    print("Representative old/new failures, funds, policy references and original C2-01 verified")
    print("Protected original C artifacts and 27 frozen SHA-256 files unchanged")


if __name__ == "__main__":
    main()
