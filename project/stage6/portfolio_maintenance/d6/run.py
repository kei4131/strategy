"""Execute preregistered D6 tests, finite historical matrix and reference checks."""
import argparse
import csv
from dataclasses import asdict,replace
import gzip
import json
from pathlib import Path
from datetime import date
import platform
import unittest

import numpy as np
import pandas as pd
import scipy

from ..c1.run import csv_write,gzip_text
from ..c3a.market import load_market
from ..c3a.replay import reconcile
from ..c3a.funding import Wallet
from ..c3a.trading import Fee
from ..c3b.allocation import quote
from ..c3b.run import anchors,diagnostics,stats
from ..run_a import ROOT,digest,freeze_check
from .ledger import D6Ledger
from .policy import Q,ZERO
from .scenarios import DEFAULT,matrix,synthetic,synthetic_diagnostics
from .test_d6 import D6Tests

PRE="c55bf23fd7bd600e463184e8dde7142725cacbab"
BASE="39731fab61c586f7dae9e7fbf81160b125e572c0"
C3B="project/results_stage6/portfolio_maintenance/C3-B/"
DOC="06-第六阶段/6.3.5-D/"


def tool_cases(points):
    yield from diagnostics(points)
    h={"D":Q(200),"G":ZERO,"B":Q(200)}
    prices={a:Q(1) for a in h}
    weights={"D":Q(".4"),"G":Q(".1"),"B":Q(".5")}
    lots=dict.fromkeys(h,100)
    for label,available,deposit in (("insufficient",("D","B","G"),100),
              ("target_blocked",("D",),1000),("target_returns",("D","B","G"),1000),("no_scope",(),1000)):
        cash=Wallet()
        cash.add("old",Q(30),"confirmed",[(a,"buy") for a in available])
        cash.add("external",Q(deposit),"confirmed",[(a,"buy") for a in available])
        rows,status=quote(h,prices,weights,cash,0,Fee(),lots,"R2")
        yield dict(scenario=label,credited=deposit+30,authorized=cash.budget(h,0),
                   status=status,legal_assets="|".join(b[0] for b in rows),targets="|".join(available))


def risk_metrics(obs):
    longest=run=severe=ordinary=events=0
    previous="normal"
    for r in obs:
        status=r["severity"]
        ordinary+=status=="ordinary"
        severe+=status=="severe"
        if status!="normal":
            run+=1
            events+=previous=="normal"
            longest=max(longest,run)
        else:
            run=0
        previous=status
    return dict(ordinary_sessions=ordinary,severe_sessions=severe,risk_episodes=events,
                peak_streak=longest,risk_breach_share=(ordinary+severe)/len(obs),
                missing_mark_sessions=sum(not r["fresh"] for r in obs),
                user_notices=sum(r["notice"] for r in obs),
                avg_positive_equity=sum(max(0,r["equity"]) for r in obs)/len(obs),
                avg_negative_equity=sum(min(0,r["equity"]) for r in obs)/len(obs))


def risk_replay(rows):
    n=len(rows)
    for o,s in ((.03,.075),(.05,.10),(.075,.15)):
        for mode in ("daily","weekly","monthly","event"):
            obs=[]
            previous=stamp=None
            for r in rows:
                day=date.fromisoformat(str(r["date"]))
                level=max(abs(r["equity_gap"]),r["internal"],max(
                    abs(r[f"{a}_mark"]*float(Q(r[f"{a}_shares"]))/r["value"]-.5) for a in ("D","B")))
                severity="severe" if level>s else "ordinary" if level>o else "normal"
                kind=(severity,r["equity_gap"]>0,r["shortfall"]) if severity!="normal" else ("normal",)
                window={"daily":day,"weekly":day.isocalendar()[:2],"monthly":(day.year,day.month),"event":kind}[mode]
                if mode=="event" and kind==previous:
                    continue
                if mode!="event" and window==stamp:
                    continue
                obs.append(dict(severity=severity,notice=kind!=previous and severity!="normal",
                                equity=r["equity_gap"],fresh=r["open_ok"]))
                previous,stamp=kind,window
            yield dict(ordinary=Q(str(o)),severe=Q(str(s)),frequency=mode,observations=len(obs),
                       underlying_sessions=n,**risk_metrics(obs))
    for cash in (.05,.10,.20):
        for duration in (5,21,63):
            age=episodes=days=0
            for r in rows:
                age=age+1 if r["free"]/r["value"]>cash else 0
                episodes+=age==duration
                days+=age>=duration
            yield dict(frequency="cash_diagnostic",cash=cash,duration=duration,alerts=episodes,
                       qualifying_sessions=days,underlying_sessions=n)


def non_dominated(rows):
    candidates=[r for r in rows if r["case"].startswith("V6-")]
    keys=("risk_equal_breach","l1_mean","total_cost","filled","mean_free_weight")
    for a in candidates:
        eligible=bool(a["first_all_sleeves"]) and not a["safety_violations"]
        others=[b for b in candidates if b["profile"]==a["profile"] and not b["safety_violations"] and b["first_all_sleeves"]]
        beat=[b["case"] for b in others if all(b[k]<=a[k]+1e-10 for k in keys) and any(b[k]<a[k]-1e-10 for k in keys)]
        yield dict(case=a["case"],profile=a["profile"],eligible=eligible,nondominated=eligible and not beat,
                   dominated_by="|".join(beat),**{k:a[k] for k in keys})


def capture(book,case,rows,events,demands,counts):
    observed=book.risk_observations
    k=risk_metrics(observed)
    metrics=dict(**stats(case,rows,events,demands,counts),profile=case.profile,
                evidence="synthetic" if case.id.startswith("S-") else
                    "raw_etf" if case.lot_b==100 else "lot10_counterfactual",
                safety_violations=0,**k)
    metrics.update(risk_equal_breach=sum(max(abs(r["equity"]),r["sleeve"],r["internal"])>
                        .05 for r in observed)/len(observed),
                   max_cash_age=max(r["cash_age"] for r in observed),
                   interest_cents=counts["interest_cents"],
                   demand_cost=sum(float(x["actual_direct"]) for x in book.demand_costs),
                   wait_started_count=counts["waiting"],wait_expired_or_reevaluated=counts["wait_review"],
                   wait_recovered=counts["wait_recovered"],
                   authorized_demands=counts["demand_created"],authorized_denials=counts["authorization_denied"],
                   temporary_infeasible=counts["temporarily_no_candidate"])
    passive_orders=[e for e in events if e["state"]=="submitted" and e.get("side")=="passive"]
    planned=len({e["date"] for e in passive_orders})
    attempts=planned+counts["no_passive_order"]
    metrics.update(passive_submitted=len(passive_orders),passive_plan_count=planned,
                   passive_attempt_count=attempts,passive_plan_rate=planned/attempts if attempts else None,
                   all_sleeves_share=1-metrics["missing_any_sleeve"]/len(rows))
    return metrics


def write_journal(out,plans,splits,dividends):
    perf,txs,demands,costs,configs=[],[],[],[],[]
    observed_main=None
    with gzip_text(out/"daily_share_ledger.csv.gz") as stream:
        writer=None
        for c,points,actual,forecast,faults in plans:
            historical=not c.id.startswith("S-")
            book=D6Ledger(c,points,splits if historical else {},dividends if historical else [],actual,forecast,faults)
            rows,events,needs,counts=book.run()
            assert len(rows)==len(book.risk_observations)
            marks=[]
            for row,risk in zip(rows,book.risk_observations,strict=True):
                marks.append(dict(case=c.id,**row,severity=risk["severity"],notice=risk["notice"],
                                  fresh=risk["fresh"],cash_age=risk["cash_age"],risk_sleeve=risk["sleeve"]))
            if writer is None:
                writer=csv.DictWriter(stream,(*marks[0],"G_shares","G_mark"),lineterminator="\n")
                writer.writeheader()
            writer.writerows(marks)
            perf.append(capture(book,c,rows,events,needs,counts))
            txs.extend(dict(case=c.id,**x) for x in events)
            demands.extend(dict(case=c.id,**x) for x in needs)
            costs.extend(dict(case=c.id,**x) for x in book.demand_costs)
            configs.append(dict(case=c.id,profile=c.profile,capital=c.initial,flows=c.flows,method=c.method,
                   start=rows[0]["date"],end=rows[-1]["date"],lot_b=c.lot_b,expansion=c.expansion,
                   fee=str(asdict(c.fee)),policy=str(asdict(c.policy)),active=c.active,hold=c.hold,
                   dividends=c.dividends,release_permission=c.release_permission,lag=c.lag,
                   amount_wait=c.amount_wait,passive_frequency=c.frequency))
            if c.id=="V6-paused-buy":
                observed_main=rows
    return perf,txs,demands,costs,configs,observed_main


def main(out):
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Use an empty output directory")
    test=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(D6Tests))
    if not test.wasSuccessful():
        raise RuntimeError("D6 acceptance blocked")
    frozen=freeze_check()
    points,splits,dividends,issues,inputs=load_market()
    b2,b2_events,b2_exceptions=reconcile()
    cases=list(matrix())
    plans=[(c,[p for p in points if c.window[0]<=str(p.day)<=c.window[1]],None,None,None) for c in cases]
    perf,txs,demands,costs,configs,obs=write_journal(out,[*plans,*synthetic()],splits,dividends)
    tables=dict(performance=perf,execution_events=txs,maintenance_demands=demands,demand_costs=costs,
                scenario_matrix=configs,pareto=non_dominated(perf),tool_cases=tool_cases(points),
                risk_diagnostics=risk_replay(obs),mechanism_cases=synthetic_diagnostics(),
                b2_checks=b2,b2_events=b2_events,b2_exceptions=b2_exceptions,
                frozen_check=frozen,data_exceptions=issues)
    for name,rows in tables.items():
        csv_write(out/f"{name}.csv",rows)
    summary=dict(paths=len(perf),historical=len(cases),synthetic_paths=len(perf)-len(cases),
                 valuations=sum(r["observed_marks"] for r in perf),trades=sum(r["filled"] for r in perf),
                 demands=len(demands),b2_events=len(b2_events),b2_exceptions=len(b2_exceptions),
                 frozen=len(frozen),gate_tests=test.testsRun,
                 max_exact_residual=max(r["max_abs_residual"] for r in perf))
    (out/"run.log").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf8")
    inputs.update({path:digest(ROOT/path) for path in (DOC+"实验预登记.md",
        "06-第六阶段/历史档案/6.3.5-D6原始任务.md",C3B+"tool_fit.csv",C3B+"manifest.json")})
    folders=[Path(__file__).resolve().parent.parent]
    folders+=sorted(p for p in folders[0].iterdir() if p.is_dir() and not p.name.startswith("_"))
    code={p.relative_to(ROOT).as_posix():digest(p) for folder in folders for p in sorted(folder.glob("*.py"))}
    manifest=dict(base=BASE,pre=PRE,python=platform.python_version(),pandas=pd.__version__,numpy=np.__version__,
                  scipy=scipy.__version__,inputs=inputs,code=code,
                  outputs={p.name:digest(p) for p in sorted(out.iterdir())})
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(summary)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    main(parser.parse_args().output)
