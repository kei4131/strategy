"""Run the frozen case file without modifying it."""
import argparse
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path

from .audit import cool, drawdown, fact_audit, notify, version
from .cash import allocate, cycle, draw, income_event, ledger_replay, withdraw_fact
from .gates import clock, partial, risk_pair, stage, trade, wait

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE / "scenarios.json"
OPS = {
    "allocate": allocate, "cycle": cycle, "ledger": ledger_replay, "income": income_event,
    "draw": draw, "withdraw_fact": withdraw_fact, "stage": stage, "trade": trade, "wait": wait,
    "partial": partial, "risk_pair": risk_pair, "clock": clock, "cool": cool, "drawdown": drawdown,
    "version": version, "notify": notify, "fact_audit": fact_audit,
}


def evaluate(record):
    result = OPS[record["op"]](**deepcopy(record["input"]))
    expected = record["expected"]
    differences = {
        key: {"expected": value, "actual": result.get(key), "present": key in result}
        for key, value in expected.items() if key not in result or result[key] != value
    }
    return {"id": record["id"], "status": "pass" if not differences else "mismatch",
            "actual": result, "differences": differences}


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def run(output):
    raw = SCENARIOS.read_bytes()
    cases = json.loads(raw)
    results = [evaluate(case) for case in cases]
    output.mkdir(parents=True, exist_ok=True)
    with (output / "scenario_results.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["id", "title", "clauses", "status", "expected_json", "actual_json", "differences_json"])
        for case, result in zip(cases, results, strict=True):
            writer.writerow([
                case["id"], case["title"], ";".join(case["clauses"]), result["status"],
                dump(case["expected"]), dump(result["actual"]), dump(result["differences"]),
            ])
    sha = hashlib.sha256(raw).hexdigest()
    matched = sum(r["status"] == "pass" for r in results)
    print(f"scenarios_sha256={sha}")
    print(f"cases={len(results)} matched={matched} mismatches={len(results)-matched}")
    for r in results:
        if r["status"] == "mismatch":
            print(r["id"], dump(r["differences"]))
    return len(results) - matched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    return int(run(args.output) > 0)


if __name__ == "__main__":
    raise SystemExit(main())
