"""Independently reconcile the released C3-B CSVs and manifest using stdlib."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path


def verify(root, results):
    manifest = json.loads((results / "manifest.json").read_text(encoding="utf8"))
    for base, section in ((results, "outputs"), (root, "inputs"), (root, "code")):
        for name, digest in manifest[section].items():
            assert hashlib.sha256((base / name).read_bytes()).hexdigest() == digest, name
        print(f"{section} SHA-256 verified: {len(manifest[section])}")

    previous, contributed = {}, {}
    marks = 0
    errors = [Decimal(0)] * 3
    cash = ("free", "locked", "receivable", "strategic")
    with gzip.open(results / "daily_share_ledger.csv.gz", "rt", encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            case = row["case"]

            def money(key):
                return Decimal(row[key] or "0")

            if case not in previous:
                previous[case] = contributed[case] = money("cash_flow_net")
            value = money("value")
            marked = sum(money(a + "_shares") * money(a + "_mark") for a in ("D", "B", "G"))
            flow = money("flow_in") - money("flow_out")
            contributed[case] += flow
            differences = (marked + sum(map(money, cash)) - value,
                           previous[case] + money("market_pnl") + flow - value,
                           contributed[case] - money("cash_flow_net"))
            errors = [max(err, abs(diff)) for err, diff in zip(errors, differences)]
            assert all(money(k) >= 0 for k in cash) and money("eligible") <= money("free")
            previous[case] = value
            marks += 1
    assert max(errors) < Decimal("1e-7"), errors

    sales = defaultdict(set)
    fills = 0
    with (results / "execution_events.csv").open(encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            if row["state"] != "filled":
                continue
            assert row["decision"] < row["date"]
            gross, fees, slip, paid = (Fraction(row[k]) for k in ("gross", "fee", "slippage", "paid"))
            assert paid == gross + (fees + slip) * (1 if row["side"] == "buy" else -1)
            if row["side"] == "sell":
                assert row["need"]
                sales[row["need"]].add(row["date"])
            fills += 1
    assert all(len(days) == 1 for days in sales.values())
    print(f"CSV ledger: paths={len(previous)}, marks={marks}, fills={fills}, sale demands={len(sales)}")
    print("Maximum absolute residuals in CNY (marks, PnL and flows, net flows):",
          *(str(v) for v in errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--results", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    verify(args.root, args.results)
