"""Replay each preregistered old call against the untouched C module."""
import argparse
import json
from pathlib import Path

from ..institution_joint.run import OPS

CASES = Path(__file__).with_name("preregistered.json")


def replay(case):
    old = case["old"]
    if old is None:
        return {"id": case["id"], "status": "no_registered_old_call"}
    try:
        actual = OPS[old["op"]](**old["input"])
    except (KeyError, ValueError, TypeError) as exc:
        return {"id": case["id"], "status": "old_error", "error": type(exc).__name__,
                "detail": str(exc)}
    comparable = dict(actual)
    if old["op"] == "clock":
        comparable["elapsed"] = actual["days"]
    different = {k: {"old": comparable[k], "expected": v} for k, v in case["expected"].items()
                 if k in comparable and comparable[k] != v}
    missing = sorted(case["expected"].keys() - comparable.keys())
    status = "contradicts" if different else "insufficient_fields" if missing else "matches"
    return {"id": case["id"], "status": status, "actual": actual, "difference": different,
            "missing_fields": missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    path = parser.parse_args().output
    results = [replay(case) for case in json.loads(CASES.read_text(encoding="utf-8"))]
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("OLD", {key: sum(r["status"] == key for r in results)
                  for key in sorted({r["status"] for r in results})})
    for row in results:
        if row["status"] in {"contradicts", "old_error"}:
            print(row["id"], row.get("difference") or row.get("detail"))


if __name__ == "__main__":
    main()
