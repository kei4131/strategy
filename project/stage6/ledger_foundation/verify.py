"""Compare a saved result with the preregistered inputs and expectations.

The verifier imports no accounting functions. It also checks independently
computed cash, unit-value, budget and history invariants on saved output.
"""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(case_path, result_path):
    raw = case_path.read_bytes()
    plan = json.loads(raw)
    result = json.loads(result_path.read_bytes())
    cases = {case["id"]: case for case in plan["cases"]}
    actual = {row["id"]: row for row in result["results"]}
    require(len(cases) == len(plan["cases"]) and len(actual) == len(result["results"]),
            "duplicate IDs")
    require(result["protocol"] == plan["protocol"], "protocol mismatch")
    require(result["preregistered_sha256"] == hashlib.sha256(raw).hexdigest(), "case digest mismatch")
    require(cases.keys() == actual.keys(), "case coverage mismatch")
    counts = Counter()
    for key, case in cases.items():
        row = actual[key]
        observed = row["actual"]
        require(row["status"] == case["status"], f"{key} status mismatch")
        for field, expectation in case["expected"].items():
            require(field in observed, f"{key} missing output {field}")
            # Fractions, decimal text, and whole numbers use the same mathematical values.
            require(agree(observed[field], expectation), f"{key}.{field}: {observed[field]} != {expectation}")
        independent_checks(case["engine"], observed)
        counts[case["status"]] += 1
    return counts


def agree(result, expected):
    if isinstance(expected, dict):
        return (isinstance(result, dict) and result.keys() == expected.keys()
                and all(agree(result[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return isinstance(result, list) and len(result) == len(expected) and all(
            agree(a, b) for a, b in zip(result, expected))
    if result is None or expected is None or isinstance(result, bool) or isinstance(expected, bool):
        return type(result) is type(expected) and result == expected
    try:
        return Fraction(result) == Fraction(expected)
    except (ValueError, TypeError, ZeroDivisionError):
        return result == expected


def independent_checks(engine, output):
    if engine == "journal":
        money = Fraction(output["cash"])
        require(sum(map(Fraction, output["accounts"].values())) == money, "account sum")
        require(sum(map(Fraction, output["pools"].values())) + Fraction(output["unassigned"]) == money,
                "pool sum")
    elif engine == "reconcile":
        residual = Fraction(output["residual"])
        if output["ordinary"] is None:
            require(Fraction(output["unexplained"]) == residual, "lost unresolved difference")
        else:
            require(Fraction(output["ordinary"]) == residual and output["unexplained"] == 0,
                    "verified expense double counted")
    elif engine == "budget":
        for cash, reserved in zip(output["cash_path"], output["reserved_path"], strict=True):
            require(0 <= Fraction(reserved) <= Fraction(cash), "reserved cash out of bounds")
    elif engine == "investment":
        high = None
        for point in output["timeline"]:
            if point["N"] is not None:
                require(Fraction(point["N"]) == Fraction(point["I"])-Fraction(point["O"]), "net flow")
                require(Fraction(point["H"]) >= Fraction(point["N"]), "historical contribution peak")
            if point["U"] is not None:
                require(Fraction(point["U"])*Fraction(point["Q"]) == Fraction(point["NAV"]), "unit identity")
                h = Fraction(point["high"])
                require(h >= Fraction(point["U"]), "unit high below current value")
                require(high is None or h >= high, "high-water regression")
                require(Fraction(point["DD"]) == 1-Fraction(point["U"])/h, "drawdown identity")
                high = h


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    count = validate(args.cases, args.results)
    print(f"Contract matches: {count['contract']}; candidate boundary matches: {count['candidate']}")


if __name__ == "__main__":
    main()
