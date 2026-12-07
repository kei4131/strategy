"""Reconcile public results and verify that each filled buy draws only its own proceeds."""
import argparse
import ast
import csv
from decimal import Decimal
from fractions import Fraction
import importlib.util
import gzip
from pathlib import Path


def verify(root, out):
    prior = root / "project/results_stage6/portfolio_maintenance/C3-B/verify_outputs.py"
    spec = importlib.util.spec_from_file_location("frozen_audit",prior)
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    reader.verify(root,out)
    cycles={}
    with (out/"execution_events.csv").open(encoding="utf8") as stream:
        for r in csv.DictReader(stream):
            need=r["need"]
            if not need or r["state"]!="filled":
                continue
            amount=(Fraction(r["gross"]),Fraction(r["fee"])+Fraction(r["slippage"]))
            if need not in cycles:
                cycles[need]=[0,0,0,0]
            k=0 if r["side"]=="sell" else 2
            cycles[need][k]+=amount[0]
            cycles[need][k+1]+=amount[1]
            if k:
                sources=ast.literal_eval(r["funding_sources"])
                assert sources and all(x.startswith(need+"/") for x in sources),(need,sources)
    maximum=Decimal(0)
    verified=0
    with (out/"demand_costs.csv").open(encoding="utf8") as stream:
        for r in csv.DictReader(stream):
            actual=cycles.get(r["id"],(0,0,0,0))
            assert sum(actual[::2])==Fraction(r["actual_gross"])
            assert sum(actual[1::2])==Fraction(r["actual_direct"])
            if actual[2]:
                assert Fraction(r["actual_direct"]) <= Fraction(r["estimated_gross"])*Fraction(".01")
                assert Fraction(r["actual_direct"]) <= Fraction(r["actual_gross"])*Fraction(".01")
            expected=Fraction(r["actual_direct"])/Fraction(r["estimated_gross"])
            err=Fraction(r["cost_over_expected"])-expected
            maximum=max(maximum,abs(Decimal(err.numerator)/Decimal(err.denominator)))
            verified+=1
    print(f"Whole demands audited: {verified}; demands with actual fills: {len(cycles)}; anchor-ratio error: {maximum}")


def export_ticket_costs(out, destination):
    ledger, needs = {}, {}
    with gzip.open(out / "daily_share_ledger.csv.gz","rt",encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            ledger[row["case"],row["date"]] = (Fraction(row["value"]),
                Fraction(row["eligible"])+Fraction(row["locked"]))
    with (out / "demand_costs.csv").open(encoding="utf8") as stream:
        needs = {row["id"]: row for row in csv.DictReader(stream)}
    rows = []
    with (out / "execution_events.csv").open(encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            if row["state"] != "filled":
                continue
            value, eligible = ledger[row["case"],row["decision"]]
            need = needs.get(row["need"])
            authorized = Fraction(need["estimated_gross"]) if need else eligible
            cycle = Fraction(need["actual_gross"]) if need else None
            gross, fee, slip = (Fraction(row[k]) for k in ("gross","fee","slippage"))
            cost = fee+slip
            assert min(gross,authorized,value) > 0
            rows.append(dict(case=row["case"],decision=row["decision"],fill=row["date"],need=row["need"],
                asset=row["asset"],side=row["side"],gross=gross,direct=cost,decision_value=value,
                gross_authorization_basis=authorized,fee_over_ticket=cost/gross,fee_over_decision_value=cost/value,
                fee_over_authorization_basis=cost/authorized,fee_over_realized_cycle=cost/cycle if cycle else None))
    with destination.open("w",encoding="utf8",newline="") as stream:
        writer = csv.DictWriter(stream,list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path.cwd())
    p.add_argument("--results",type=Path,default=Path(__file__).resolve().parent)
    p.add_argument("--ticket-costs",type=Path)
    args=p.parse_args()
    verify(args.root,args.results)
    if args.ticket_costs:
        print("Ticket cost rows:",export_ticket_costs(args.results,args.ticket_costs))
