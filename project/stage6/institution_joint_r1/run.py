"""Evaluate preregistered R1 evidence without altering the original C artifacts."""
import argparse
from collections import Counter
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path

from .audit import audit
from .baseline import CASES
from .cash import budgets, cycle, income, proceeds
from .gates import clock, stage, trade

def synthetic_trade(*, authorized, **inputs):
    # The locked author's fixture provides a synthetic verification outcome, not live authority.
    return trade(authorized=authorized, permission_verified=authorized is True, **inputs)


OPS = {"clock": clock, "stage": stage, "trade": synthetic_trade, "proceeds": proceeds,
       "income": income, "cycle": cycle, "audit": audit, "budgets": budgets}


def evaluate(case):
    actual = OPS[case["op"]](**deepcopy(case["input"]))
    differences = {name: {"expected": value, "actual": actual.get(name), "present": name in actual}
                   for name, value in case["expected"].items() if name not in actual or actual[name] != value}
    return {"id": case["id"], "status": "mismatch" if differences else "pass",
            "actual": actual, "differences": differences}


def run(output, matrix):
    raw = CASES.read_bytes()
    cases = json.loads(raw)
    baseline = json.loads((output / "baseline_before.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in cases] == [r["id"] for r in baseline]
    rows = [evaluate(case) for case in cases]
    (output / "outcomes_after.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    with matrix.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["id", "formal_rules", "probe", "before_status", "before_result",
                         "registered_expected", "after_status", "after_actual", "difference"])
        dump = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for case, old, new in zip(cases, baseline, rows, strict=True):
            writer.writerow([case["id"], ";".join(case["rules"]), case["op"], old["status"],
                             dump(old.get("actual", old.get("detail"))), dump(case["expected"]),
                             new["status"], dump(new["actual"]), dump(new["differences"])])
    print("preregistered_sha256", hashlib.sha256(raw).hexdigest())
    print("AFTER", dict(Counter(row["status"] for row in rows)))
    for row in rows:
        if row["differences"]:
            print(row["id"], row["differences"])
    return any(row["differences"] for row in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--matrix", type=Path, required=True)
    args = parser.parse_args()
    return int(run(args.output, args.matrix))


if __name__ == "__main__":
    raise SystemExit(main())
