"""Run pre-gated, sparse historical and synthetic comparisons for C3-B."""
import argparse
from collections import Counter
import csv
from dataclasses import asdict,replace
import gzip
import io
import json
from pathlib import Path
import platform
import unittest

import numpy as np
import pandas as pd
import scipy

from ..c1.market import audited_markets,RETURNS,RELEASE,BRIDGES
from ..c1.metrics import summarize
from ..c1.run import csv_write,gzip_text,regime_rules
from ..c3a.market import load_market
from ..c3a.replay import reconcile
from ..c3a.trading import Fee
from ..c3a.funding import Wallet
from ..c3a.policy import monitor
from ..run_a import ROOT,digest,freeze_check
from ..state import Q
from .allocation import oracle,quote,error
from .engine import Case,FEES,simulate
from .test_c3b import B0

BASE="9d7f9327c3b09a5fc9e152ee8c891263546ee2bb"
PRE="6b5a19a87481b691f5142bcaf67699e427429a6d"
C3A="project/results_stage6/portfolio_maintenance/C3-A/"
SCALES=(500,1000,1500,3000,7500,20000,50000,100000)
WINDOWS=(("2019-01-18","2020-12-31"),("2021-01-01","2023-12-31"),("2024-01-01","2026-12-04"))
W={"D":Q(".5"),"B":Q(".5")}


def trials():
    for equity in (1500,3000,7500,20000,100000):
        for lot in (100,10):
            yield Case(f"scale-{equity}-lot{lot}",equity,lot_b=lot)
    main=Case("base",3000,lot_b=10)
    for method in ("R0","R1","R3","R4","R5"):
        yield replace(main,id="alloc-"+method,method=method)
    for minimum in (0,1):
        yield replace(main,id=f"fee-min{minimum}",fee=Fee(Q(".0003"),Q(minimum),Q(".0002")))
    yield replace(main,id="fee-zero",fee=Fee())
    yield replace(main,id="deploy-legal-min",minimum_gate=True)
    for quota in (100,300,500):
        yield replace(main,id=f"deploy-{quota}",amount_wait=quota)
    yield replace(main,id="deploy-feecap",fee_limit=Q(".01"))
    yield replace(main,id="deploy-monthly",frequency="monthly")
    yield replace(main,id="deploy-hybrid",amount_wait=300,fee_limit=Q(".01"),minimum_gate=True)
    for flow in ("none","500","5pct","irregular","pause","once"):
        yield Case("flow-"+flow,20000,flows=flow,lot_b=10)
    for i,w in enumerate(WINDOWS,1):
        yield replace(main,id=f"window{i}-R2",window=w)
        yield replace(main,id=f"window{i}-R1",window=w,method="R1")
    yield Case("equity-internal",20000,lot_b=10,expansion=True,active="G")
    yield Case("strategic-zero",3000,strategic_only=True)
    yield Case("two-calendar",20000,calendar="related")
    yield Case("dividend-permitted",20000,dividends=True)
    yield Case("B0-paused_F",20000,flows="pause",active="F")
    yield Case("B0-paused_G",20000,flows="pause",active="G")
    active=Case("P3-feasible",100000,flows="none",active="threshold")
    for c in (active,replace(active,id="P4-fixed",active="F"),replace(active,id="P5-capacity",active="G"),
              replace(active,id="P6-full",active="full"),
              replace(active,id="P7-partial",partial=Q(".5")),
              replace(active,id="P7-boundary",edge=Q(".05")),
              replace(active,id="P7-middle",edge=Q(".025")),
              replace(active,id="P6-lag0",active="full",lag=0),
              replace(active,id="P6-no-reuse",active="full",reuse=False),
              replace(active,id="P6-release-denied",active="full",release_permission=False)):
        yield c


def anchors(path):
    manifest=json.loads((ROOT/(C3A+"manifest.json")).read_text(encoding="utf8"))
    if digest(ROOT/(C3A+path))!=manifest["outputs"][path]:
        raise ValueError("C3-A anchor mismatch")
    return ROOT/(C3A+path)


def accept_b0():
    report=unittest.TextTestRunner(stream=io.StringIO()).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(B0))
    if not report.wasSuccessful():
        raise ValueError("B0 failed; active-policy matrix is blocked")
    return report.testsRun


def diagnostics(points):
    px={a:points[0].marks[a] for a in W}
    for scale in SCALES:
        for step in (100,10):
            lots=dict(D=100,B=step)
            cash=Wallet()
            cash.add("capital",Q(scale),"research",[(a,"buy") for a in W])
            chosen,status=quote(dict.fromkeys(W,Q(0)),px,W,cash,0,FEES,lots,"R2")
            held={a:sum(n for code,n,*_ in chosen if a==code) for a in W}
            idle=scale-sum(x[2]+x[3]+x[4] for x in chosen)
            total_lot={a:sum(FEES.amounts(lots[a],px[a])) for a in W}
            checked=scale<=7500
            best,num,both=oracle(px,W,lots,Q(scale),FEES) if checked else (None,None,None)
            lzero=error(held,px,W,idle)
            yield dict(initial=scale,bond_lot=step,stock_price=px["D"],bond_price=px["B"],
                       bond_min_cash=total_lot["B"],equity_min_cash=total_lot["D"],
                       bond_total_affordable=scale>=total_lot["B"],
                       bond_sleeve_affordable=scale/2>=total_lot["B"],
                       min_capital_bond_target=2*total_lot["B"],
                       initial_buyable_assets_in_budgets=sum(scale/2>=v for v in total_lot.values()),
                       both_lots_total_affordable=scale>=sum(total_lot.values()),
                       bond_first_lot_weight=lots["B"]*px["B"]/(scale-sum(FEES.amounts(lots["B"],px["B"])[1:]))
                       if scale>=total_lot["B"] else None,
                       first_lot_bond_abs_target_gap=abs(Q(".5")-lots["B"]*px["B"]/
                           (scale-sum(FEES.amounts(lots["B"],px["B"])[1:]))) if scale>=total_lot["B"] else None,
                       r2_status=status,r2_bond_units=held["B"],r2_l1=lzero,continuous_ideal_l1=0,
                       independent_combinations=num,independent_both_sleeves=both,
                       oracle_l1=best[0] if best else None,r2_minus_oracle=lzero-best[0] if best else None)


def stats(case,rows,events,demands,hits):
    p,_=summarize(rows,case)
    fees=sum(r["fees"] for r in rows)
    slip=sum(r["slippage"] for r in rows)
    costs=fees+slip
    improvements=sum(max(0.,r["trade_l1_improvement"]) for r in rows)
    burden=max((abs(r["equity_gap"]) for r in rows),default=0.)
    outside=[abs(r["equity_gap"])>.05 or r["max_gap"]>.05 or r["internal"]>.05 for r in rows]
    current=longest=0
    for bad in outside:
        current=current+1 if bad else 0
        longest=max(longest,current)
    formed=[r["date"] for r in rows if not r["shortfall"]]
    completed=sum(x["state"]=="completed" for x in demands)
    return dict(case=case.id,**p,commission=fees,slippage=slip,total_cost=costs,
                minimum_extra_cost=sum(r["minimum"] for r in rows),
                cost_to_net=costs/p["net_contributed"],cost_to_value=costs/p["value"],
                cost_per_execution=(costs/p["maintenance_count"] if p["maintenance_count"] else None),
                cost_per_one_pp=costs*.01/improvements if improvements else None,
                avg_free_cash=sum(r["free"] for r in rows)/len(rows),
                mean_internal=sum(r["internal"] for r in rows)/len(rows),
                max_equity_gap=burden,threshold_share=sum(outside)/len(rows),longest_breach_sessions=longest,
                first_all_sleeves=formed[0] if formed else None,missing_any_sleeve=sum(r["shortfall"]>0 for r in rows),
                first_all_sleeves_sessions=next((r["session"] for r in rows if not r["shortfall"]),None),
                pending_order=int(events[-1]["state"]=="end_unfinished_order") if events else 0,
                end_eligible=rows[-1]["eligible"],end_unlicensed=max(0.,rows[-1]["free"]-rows[-1]["eligible"]),
                completed=completed,completion_rate=completed/len(demands) if demands else None,
                incomplete=sum(x["state"].startswith("right_censored") for x in demands),
                **{k:hits[k] for k in ("observations","warnings","severe_warnings","suppressed_review",
                                      "active_reviews","temporarily_no_candidate","blocked_duplicate","demand_created",
                                      "submitted","no_passive_order","filled","price_budget_rejected",
                                      "wait_started","fixed_wait","capacity_wait","unknown_quarantine")})


def b0_bridges(perf):
    reference=pd.read_csv(anchors("performance.csv")).set_index("case")
    counts=Counter()
    breaches=Counter()
    n=Counter()
    with gzip.open(anchors("share_ledger.csv.gz"),"rt",encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            case=row["case"]
            if case not in ("paused_F","paused_G"):
                continue
            net=Q(row["value"])-Q(row["flow_in"])
            h={a:Q(row[a+"_shares"])*Q(row[a+"_raw_close"]) for a in W}
            flags=monitor(h,W,net)
            overall=monitor(h,W,Q(row["value"]))
            if overall.triggers(Q(".05")) or Q(row["max_gap"])>Q(".05"):
                breaches[case]+=1
            n[case]+=1
            if flags.triggers(Q(".05")):
                counts[case]+=1
    for k in ("paused_F","paused_G"):
        old=reference.loc[k]
        initial=next(r for r in perf if r["case"]=="B0-"+k)
        if (initial["active_reviews"]>=old.waited_candidates or not initial["warnings"]
                or initial["inflow"] != old.inflow):
            raise ArithmeticError("B0 historic trigger guard failed")
        yield dict(case=k,engine="C3-A read-only",warnings=counts[k],demand_candidate=old.waited_candidates,
                   quote_attempts=old.waited_candidates,unavailable=old.no_legal_order,
                   unavailable_definition="all no legal orders",sell_count=old.sell_count,
                   sales=old.sell,fees=old.fees,threshold_diagnostic=breaches[k]/n[k],
                   l1=old.l1_mean,unclosed=None,inflow=old.inflow)
        yield dict(case=k,engine="C3-B",warnings=initial["warnings"],demand_candidate=initial["demand_created"],
                   quote_attempts=initial["active_reviews"],unavailable=initial["temporarily_no_candidate"],
                   unavailable_definition="active preflight only",sell_count=initial["sell_count"],
                   sales=initial["sell"],fees=initial["commission"],threshold_diagnostic=initial["threshold_share"],
                   l1=initial["l1_mean"],unclosed=initial["incomplete"],inflow=initial["inflow"])


def pareto(items):
    # Compare the explicit 3,000 / lot10 / same fees, feeds and window block.
    core=[r for r in items if r["case"]=="scale-3000-lot10" or r["case"].startswith(("alloc-","deploy-"))]
    keys=("l1_mean","total_cost","filled","mean_free_weight")
    for a in core:
        eligible=a["first_all_sleeves"] is not None
        dominated=any(b["first_all_sleeves"] is not None and
                      all(b[k]<=a[k]+1e-10 for k in keys) and
                      any(b[k]<a[k]-1e-10 for k in keys) for b in core)
        yield dict(case=a["case"],group="3000_lot10_fixed100_same_fees",eligible=eligible,
                   excluded_reason="" if eligible else "target sleeve never established",
                   nondominated=eligible and not dominated,**{k:a[k] for k in keys})


def main(out,b0_only=False):
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("use an empty output")
    tests=accept_b0()
    frozen=freeze_check()
    market,splits,dividends,data_issues,inputs=load_market()
    prior,_,_=audited_markets()
    regimes,labels=regime_rules(prior["etf_main"])
    selected=list(trials())
    b0=[c for c in selected if c.id.startswith("B0-")]
    plans=b0 if b0_only else [*b0,*[c for c in selected if c not in b0]]
    perf,txs,demands,configs,pressure=[],[],[],[],[]
    npoints=0
    b0_report=None
    columns=()
    with gzip_text(out/"daily_share_ledger.csv.gz") as stream:
        writer=None
        for c in plans:
            panel=[p for p in market if c.window[0]<=str(p.day)<=c.window[1]]
            rows,events,needs,hits=simulate(c,panel,splits,dividends)
            perf.append(stats(c,rows,events,needs,hits))
            if len(perf)==len(b0):
                b0_report=list(b0_bridges(perf))
            configs.append(dict(**asdict(c),weights=str(c.weights),lotD=100,lotB=c.lot_b,
                                evidence="raw historical quote" if c.lot_b==100 and not c.strategic_only else
                                "economic-preserving counterfactual"))
            npoints+=len(rows)
            txs.extend(dict(case=c.id,**x) for x in events)
            demands.extend(dict(case=c.id,**n) for n in needs)
            if c.id in ("scale-3000-lot100","scale-3000-lot10","P4-fixed","P5-capacity"):
                nav={r["date"]:r["nav"] for r in rows}
                for row in regimes:
                    if row["window_start"] in nav and row["window_end"] in nav:
                        pressure.append(dict(case=c.id,**row,
                                             twr=nav[row["window_end"]]/nav[row["window_start"]]-1))
            if writer is None:
                columns=("case",*rows[0],"G_shares","G_mark")
                writer=csv.DictWriter(stream,columns,lineterminator="\n")
                writer.writeheader()
            writer.writerows({"case":c.id,**r} for r in rows)
    tables=dict(b0_comparison=b0_report,performance=perf,scenario_matrix=configs,execution_events=txs,
                maintenance_demands=demands,frozen_check=frozen,data_exceptions=data_issues)
    if not b0_only:
        replay,events,exceptions=reconcile()
        tables.update(tool_fit=list(diagnostics(market)),pareto=list(pareto(perf)),market_regimes=labels,
                      regime_observations=pressure,b2_equivalence=replay,b2_events=events,b2_exceptions=exceptions)
    for name,data in tables.items():
        csv_write(out/f"{name}.csv",data)
    lines=[f"B0 tests={tests}; historical_anchor_matched=2; mode={'B0-only' if b0_only else 'full'}",
           f"paths={len(plans)} marks={npoints} demands={len(demands)} frozen={len(frozen)}",
           f"fills={sum(r['filled'] for r in perf)} maximum_cash_residual={max(r['max_abs_residual'] for r in perf)}",
           f"events={dict(sorted(Counter(x['state'] for x in txs).items()))}"]
    (out/"run.log").write_text("\n".join(lines)+"\n",encoding="utf8")
    prefix="06-第六阶段/"
    needed=[RETURNS,RELEASE,BRIDGES,C3A+"performance.csv",C3A+"share_ledger.csv.gz",C3A+"manifest.json",
            prefix+"6.3.5-C3-B/实验预登记.md",prefix+"历史档案/6.3.5-C3-B原始任务.md"]
    inputs.update({k:digest(ROOT/k) for k in needed})
    here=Path(__file__).resolve().parent
    src=[here,here.parent,*(here.parent/k for k in ("b1","b2","c1","c2","c3a"))]
    files=[p for folder in src for p in folder.glob("*.py")]
    m=dict(base=BASE,pre=PRE,python=platform.python_version(),pandas=pd.__version__,numpy=np.__version__,
           scipy=scipy.__version__,inputs=inputs,
           code={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(files)},
           outputs={p.name:digest(p) for p in sorted(out.iterdir())})
    (out/"manifest.json").write_text(json.dumps(m,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(*lines,sep="\n")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--b0-only",action="store_true")
    arg=ap.parse_args()
    main(arg.output,arg.b0_only)
