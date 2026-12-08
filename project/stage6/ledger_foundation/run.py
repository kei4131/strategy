"""Run the locked synthetic accounting cases and emit a complete result artifact."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path

from .budget import budget
from .investment import investment
from .ledger import coverage, cycle, journal, reconcile


RESULTS = Path(__file__).resolve().parents[2] / "results_stage6" / "ledger_foundation"
METHODS = {
    "reconcile": reconcile, "journal": journal, "budget": budget,
    "cycle": cycle, "coverage": coverage, "investment": investment,
}


def fraction_text(value):
    numerator, denominator = value.numerator, value.denominator
    if denominator == 1:
        return str(numerator)
    remaining = denominator
    twos = fives = 0
    while remaining % 2 == 0:
        remaining //= 2
        twos += 1
    while remaining % 5 == 0:
        remaining //= 5
        fives += 1
    if remaining > 1:
        return f"{numerator}/{denominator}"
    digits = max(twos, fives)
    scaled = abs(numerator) * 10**digits // denominator
    raw = str(scaled).zfill(digits + 1)
    return ("-" if numerator < 0 else "") + raw[:-digits] + "." + raw[-digits:]


def normalized(value):
    if isinstance(value, Fraction):
        return fraction_text(value)
    if isinstance(value, dict):
        return {key: normalized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalized(item) for item in value]
    return value


def run(case_path):
    raw = case_path.read_bytes()
    plan = json.loads(raw)
    ids = [case["id"] for case in plan["cases"]]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicated preregistered case")
    output = []
    for case in plan["cases"]:
        actual = normalized(METHODS[case["engine"]](**case["input"]))
        output.append({"id": case["id"], "status": case["status"], "actual": actual})
    return {"protocol": plan["protocol"], "preregistered_sha256": hashlib.sha256(raw).hexdigest(),
            "results": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=RESULTS / "preregistered_cases.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.cases)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8", newline="\n")
    print(f"Wrote {len(result['results'])} results from {result['preregistered_sha256']}")


if __name__ == "__main__":
    main()
