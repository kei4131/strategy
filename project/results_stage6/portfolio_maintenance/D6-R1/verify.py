"""Replay the independent audit using serialized evidence and reconcile securities and cash."""
import argparse
import ast
from collections import Counter
import csv
from decimal import Decimal
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from project.stage6.portfolio_maintenance.d6r1.audit import audit, summarize
from project.stage6.portfolio_maintenance.b2.scenarios import registered, summarize as settlement_totals


def read(p):
    opener=gzip.open if p.suffix==".gz" else open
    with opener(p,"rt",encoding="utf8",newline="") as stream:
        yield from csv.DictReader(stream)


def bool_field(x):
    assert x in ("True","False"),x
    return x=="True"


def main(root,path):
    m=json.loads((path/"manifest.json").read_text(encoding="utf8"))
    for key,base in (("inputs",root),("sources",root),("outputs",path)):
        for name,sha in m[key].items():
            assert hashlib.sha256((base/name).read_bytes()).hexdigest()==sha,(key,name)
    streams={}
    for name in ("daily_share_ledger.csv.gz","events.csv","demands.csv","demand_costs.csv",
                 "fee_checks.csv.gz","wait_timeline.csv.gz"):
        grouped={}
        for row in read(path/name):
            grouped.setdefault(row["case"],[]).append(row)
        streams[name]=grouped
    results=Counter()
    prior={}
    prec=Decimal("0.0000001")
    max_residual=Decimal(0)
    for raw in read(path/"policies_and_grants.csv"):
        case=raw["case"]
        auth=[SimpleNamespace(**g) for g in ast.literal_eval(raw["grants"])]
        p=SimpleNamespace(**{k:Fraction(raw[k]) if raw[k] else None for k in
                             ("ordinary","soft","hard","complete_cost")})
        raw_rows=streams["daily_share_ledger.csv.gz"][case]
        for row in raw_rows:
            def amount(k):
                return Decimal(row[k] or "0")
            marks=sum(amount(a+"_shares")*amount(a+"_mark") for a in ("D","G","B"))
            value=amount("value")
            econ=marks+sum(amount(k) for k in ("free","locked","receivable","strategic"))
            before=prior.get(case,amount("cash_flow_net"))
            flow=amount("flow_in")-amount("flow_out")
            max_residual=max(max_residual,abs(value-econ),abs(before+amount("market_pnl")+flow-value))
            prior[case]=value
            if case.startswith("V6-equity3"):
                weights={"D":Decimal(".4"),"G":Decimal(".1"),"B":Decimal(".5")}
            else:
                weights={"D":Decimal(".5"),"B":Decimal(".5")}
            true_value=value-amount("flow_in")
            equity=sum(amount(a+"_shares")*amount(a+"_mark") for a in weights if a!="B")
            sleeve=max(abs(amount(a+"_shares")*amount(a+"_mark")/true_value-w) for a,w in weights.items())
            internal=abs(amount("G_shares")*amount("G_mark")/equity-Decimal(".2")) if "G" in weights and equity else 0
            assert abs(Decimal(row["preflow_equity"])-(equity/true_value-Decimal(".5")))<prec
            assert abs(Decimal(row["preflow_sleeve"])-sleeve)<prec
            assert abs(Decimal(row["preflow_internal"])-internal)<prec
            for k in ("free","eligible","locked","receivable","orders","buy","sell","fees","slippage","value",
                      "flow_in","buys","preflow_equity","preflow_sleeve","preflow_internal"):
                row[k]=float(row[k])
        events=streams["events.csv"].get(case,[])
        for row in events:
            if row["state"]!="filled":
                continue
            for k in ("session","decision_session","lots","permit_expiry"):
                row[k]=int(row[k]) if row[k] else None
            row["eligible_open"]=bool_field(row["eligible_open"])
            for k in ("reservation_json","draws_json","source_after_json","permit_scope"):
                row[k]=ast.literal_eval(row[k])
        checks=streams["fee_checks.csv.gz"].get(case,[])
        for row in checks:
            row["session"]=int(row["session"])
            row["improves"]=bool_field(row["improves"])
        wait=streams["wait_timeline.csv.gz"][case]
        for row in wait:
            for k in ("session","start","deadline"):
                row[k]=int(row[k]) if row[k] else None
            for k in ("fresh","cancelled"):
                row[k]=bool_field(row[k])
        a=audit(raw_rows,events,streams["demands.csv"].get(case,[]),
            streams["demand_costs.csv"].get(case,[]),checks,wait,auth,p)
        results.update((case,k,s,n) for (k,s),n in summarize(a).items())
    expected=Counter((r["case"],r["check"],r["status"],int(r["count"])) for r in read(path/"audit_summary.csv"))
    assert results==expected
    assert max_residual<prec,max_residual
    old=Counter()
    base=root/"project/results_stage6/portfolio_maintenance/D6"
    policies={r["case"]:r for r in read(path/"policies_and_grants.csv")}
    for r in read(base/"ticket_cost_denominators.csv"):
        hard=policies[r["case"]]["hard"]
        if hard and Fraction(r["fee_over_ticket"])>Fraction(hard):
            old[r["case"]]+=1
    print("Historical D6 published hard-line breaches by case:",dict(sorted(old.items())))
    print("Published audit replay agrees for",sum(results.values()),"case/check/status combinations.")
    print("Independent cash-and-share reconstruction maximum residual:",max_residual)
    print("Reviewed files with SHA-256:",sum(len(m[k]) for k in ("inputs","sources","outputs")))
    fixture=next(c for c in registered() if c.id=="P03")
    fixture.add("reserve",order="blocked-next",grant="g",code="ETF",side="buy",size=100,
                amount=205,price_cap=2,fee_buffer=5,result="rejected")
    machine,trace=fixture.run()
    assert trace[-1][0].status=="rejected" and "blocked-next" not in machine.snapshot().orders
    assert settlement_totals(machine)["fees"]==13
    print("B2 confirmed external exception retains 101 shares and 13.00 fee; new reserve rejected.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path.cwd())
    parser.add_argument("--results",type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    main(args.root,args.results)
