"""Re-run the fixed D6 matrix and retain independent R1 acceptance evidence."""
import argparse
import csv
from dataclasses import asdict,replace
from collections import Counter
from datetime import date
import gzip
import json
import platform
from pathlib import Path
from types import SimpleNamespace

from ..c1.run import csv_write,gzip_text
from ..c3a.funding import Wallet
from ..c3a.market import load_market
from ..c3a.replay import record_run
from ..c3b.allocation import oracle
from ..c3b.mechanism import SellPermit
from ..b2.scenarios import registered,summarize as b2_summary
from ..d6.ledger import D6Ledger
from ..d6.policy import Q,ZERO
from ..d6.run import capture,risk_replay
from ..d6.scenarios import DEFAULT,PLAIN,FEE,matrix,synthetic
from ..run_a import ROOT,digest,freeze_check
from .audit import audit,summarize,FAIL,ISOLATED
from .ledger import RevisedLedger,FeeGrant
from .solver import diagnose

BASE="4677004d0959b155ce0cdacc3f8fe08a77a18fe8"
PRE="3940eeaeea723a68e159a243530d262210d22ce1"
PREVIOUS=ROOT/"project/results_stage6/portfolio_maintenance/D6"


def grants(case):
    if not case.policy.exception:
        return ()
    return tuple(FeeGrant("R1-research-fee-"+purpose,purpose,frozenset(case.weights),10000)
                 for purpose in ("passive","sale","followup"))


def fixtures():
    for c,p,a,f,x in synthetic():
        yield c,p,a,f,x,({5:(7,)} if c.id=="S-cancelled-flow" else {})


def fee_counterexample(points):
    case=next(c for c in matrix() if c.id=="V6-equity3-full")
    first=next(p for p in points if p.day==date(2020,12,31))
    with gzip.open(PREVIOUS/"daily_share_ledger.csv.gz","rt",encoding="utf8") as stream:
        r=next(x for x in csv.DictReader(stream) if x["case"]==case.id and x["date"]==str(first.day))
    out=[]
    evidence=[]
    for label,klass in (("D6",D6Ledger),("R1",RevisedLedger)):
        book=klass(case,[first],{},[],**({"grants":grants(case)} if label=="R1" else {}))
        book.i,book.p,book.open_ok=0,first,True
        book.held={a:Q(r[a+"_shares"]) for a in case.weights}
        book.marks=first.marks
        book.cash=Wallet()
        book.cash.add("carried",Q(r["free"]),"archived-economic-cash",book.scope)
        risk=book.risk(first.marks)
        sales=book.sale_rows(risk,first.marks)
        status,plan=book.plan_sale(sales,first.marks,SellPermit(
            frozenset((a,"sell") for a in case.weights),Q(50000),20))
        out.append(dict(engine=label,date=first.day,state=status,requested_sell=str(sales),
                        projected=bool(plan)))
        evidence.extend(getattr(book,"proof",[]))
    original=list(csv.DictReader((PREVIOUS/"ticket_cost_denominators.csv").open(encoding="utf8")))
    for x in original:
        if x["need"]=="V6-equity3-full-demand-1":
            out.append(dict(engine="D6 archived fill",date=x["fill"],state=x["side"],asset=x["asset"],
                            gross=x["gross"],direct=x["direct"],single=x["fee_over_ticket"]))
    return out,evidence


def solver_cases(points):
    px={a:points[0].marks[a] for a in ("D","B")}
    w=dict.fromkeys(px,Q(".5"))
    lots={"D":100,"B":10}
    args=(px,w,lots,Q(1500),FEE)
    scope=tuple(px)
    no_gate=replace(PLAIN,complete_cost=Q(1))
    _,_,bridge=oracle(px,w,lots,Q(1500),FEE)
    assert bridge==3
    for label,values,parameters,opts in (
        ("1500_legacy",args,no_gate,{}),("1500_policy",args,DEFAULT,{}),
        ("default_good",(*args[:3],Q(3000),FEE),no_gate,{}),
        ("all_risk_rejected",args,no_gate,{"risk_ok":lambda _:False}),
        ("infeasible",(*args[:3],Q(200),FEE),no_gate,{}),
        ("bounded",args,no_gate,{"limit":1}),("unauthorized",args,no_gate,{"scope":("D",)}),
        ("missing_data",({},w,lots,Q(1500),FEE),no_gate,{})):
        kwargs=dict(scope=scope,key_assets=scope)|opts
        state,plans,n=diagnose(*values,parameters,**kwargs)
        yield dict(case=label,state=state,policy_compliant=len(plans),structural=n,
                   sample=str(plans[0]) if plans else "",local_oracle_1500=bridge)


def external_example():
    case=next(c for c in registered() if c.id=="P03")
    machine,events=record_run(case)
    summary=b2_summary(machine)
    fill=next(x for x in machine.snapshot().fills.values())
    assert fill.fee==13 and fill.units==101
    assert any(x["result"]=="applied_with_alert" for x in events)
    return [dict(case="B2-P03",state=ISOLATED,fee=fill.fee,shares=fill.units,
                 economic=summary["economic_value"],alerts=summary["alerts"],
                 evidence="confirmed overfill kept, ledger alert raised; scenario does not auto-authorize retry")]


def parse_before():
    p=PREVIOUS/"performance.csv"
    with p.open(encoding="utf8") as stream:
        return {r["case"]:r for r in csv.DictReader(stream)}


def compare(before,new):
    fields=("filled","commission","total_cost","demand_created","l1_mean","max_equity_gap","risk_equal_breach",
            "mean_free_weight","severe_sessions","wait_started_count","wait_expired_or_reevaluated",
            "wait_recovered","temporary_infeasible","completed","violations","insufficient")
    for row in new:
        old=before[row["case"]]
        line=dict(case=row["case"])
        for f in fields:
            line[f+"_before"]=old.get(f,"not_independently_audited")
            line[f+"_after"]=row[f]
        line["old_reported_safety_violations"]=old["safety_violations"]
        yield line


def main(out):
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Use an empty directory")
    points,splits,dividends,_,inputs=load_market()
    frozen=freeze_check()
    old=parse_before()
    paths=[(c,[p for p in points if c.window[0]<=str(p.day)<=c.window[1]],None,None,None,{})
           for c in matrix()]+list(fixtures())
    performance,events,demands,costs,summary,flags=[],[],[],[],[],[]
    fee_checks=[]
    authorities=[]
    with gzip_text(out/"daily_share_ledger.csv.gz") as ds, gzip_text(out/"wait_timeline.csv.gz") as ws:
        dw=ww=None
        for c,market,actual,forecast,faults,cancel in paths:
            history=not c.id.startswith("S-")
            auth=grants(c)
            authorities.append(dict(case=c.id,**asdict(c.policy),grants=str([dict(id=g.id,purpose=g.purpose,
                assets=sorted(g.assets),expires=g.expires) for g in auth])))
            book=RevisedLedger(c,market,splits if history else {},dividends if history else [],actual,
                               forecast,faults,grants=auth,cancellations=cancel)
            rows,activity,needs,counts=book.run()
            scored=[]
            for row,risk,prior in zip(rows,book.risk_observations,book.preflow,strict=True):
                scored.append(dict(case=c.id,**row,risk_sleeve=risk["sleeve"],severity=risk["severity"],
                                   **prior))
            results=audit(scored,activity,needs,book.demand_costs,book.proof,book.wait_proof,auth,c.policy)
            counts_by=summarize(results)
            for (rule,status),count in sorted(counts_by.items()):
                summary.append(dict(case=c.id,check=rule,status=status,count=count))
            for rule,status,need,day in results:
                if status==FAIL:
                    flags.append(dict(case=c.id,check=rule,status=status,need=need,date=day))
            item=capture(book,c,rows,activity,needs,counts)
            item.pop("safety_violations")
            item.update(violations=sum(v for (r,s),v in counts_by.items() if s==FAIL),
                        insufficient=sum(v for (r,s),v in counts_by.items() if s=="insufficient_evidence"))
            performance.append(item)
            events.extend(dict(case=c.id,**e) for e in activity)
            demands.extend(dict(case=c.id,**d) for d in needs)
            costs.extend(dict(case=c.id,**d) for d in book.demand_costs)
            fee_checks.extend(book.proof)
            if dw is None:
                dw=csv.DictWriter(ds,(*scored[0],"G_shares","G_mark"),lineterminator="\n")
                dw.writeheader()
                ww=csv.DictWriter(ws,tuple(book.wait_proof[0]),lineterminator="\n")
                ww.writeheader()
            dw.writerows(scored)
            ww.writerows(book.wait_proof)
    special,special_fees=fee_counterexample(points)
    csv_write(out/"performance.csv",performance)
    csv_write(out/"comparison.csv",compare(old,performance))
    csv_write(out/"events.csv",events)
    csv_write(out/"demands.csv",demands)
    csv_write(out/"demand_costs.csv",costs)
    csv_write(out/"audit_summary.csv",summary)
    csv_write(out/"audit_flags.csv",flags or [dict(status="no_detected_violations")])
    csv_write(out/"fee_counterexample.csv",special)
    csv_write(out/"fee_counterexample_checks.csv",special_fees)
    with gzip_text(out/"fee_checks.csv.gz") as stream:
        writer=csv.DictWriter(stream,tuple(fee_checks[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(fee_checks)
    from .test_r1 import wait_replay
    csv_write(out/"wait_counterexample.csv",wait_replay())
    csv_write(out/"policies_and_grants.csv",authorities)
    csv_write(out/"solver_cases.csv",solver_cases(points))
    csv_write(out/"external_confirmation.csv",external_example())
    csv_write(out/"frozen.csv",frozen)
    totals=dict(paths=len(paths),marks=sum(r["observed_marks"] for r in performance),
        fills=sum(r["filled"] for r in performance),demands=len(demands),violations=len(flags),
        insufficient=sum(r["insufficient"] for r in performance),frozen=len(frozen))
    (out/"run.log").write_text(json.dumps(totals,indent=2)+"\n",encoding="utf8")
    print(totals)
    inputs.update({p.relative_to(ROOT).as_posix():digest(p) for p in (
        PREVIOUS/"manifest.json",PREVIOUS/"performance.csv",PREVIOUS/"daily_share_ledger.csv.gz",
        PREVIOUS/"ticket_cost_denominators.csv")})
    manifest=dict(base=BASE,pre=PRE,python=platform.python_version(),inputs=inputs,
        sources={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
        outputs={p.name:digest(p) for p in sorted(out.iterdir())})
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    if flags:
        raise RuntimeError("Independent audit failed; evidence retained")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    main(parser.parse_args().output)
