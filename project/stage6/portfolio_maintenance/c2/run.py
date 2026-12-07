"""Run the preregistered C2 grid, preserve event traces and reproduce C1 anchors."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd
import scipy

from ..c1.market import audited_markets, BRIDGES, RELEASE, RETURNS
from ..c1.metrics import summarize
from ..c1.run import csv_write, gzip_text, regime_rules
from ..run_a import ROOT, digest, freeze_check
from .engine import simulate
from .protocol import historical, stresses


PRE = "bd00a9ad4c7651dcea03990f95749f766d194392"
BASE = "eb590c2d791411672b6656bf542c14df5e58979f"
DOC = "06-第六阶段/6.3.5-C2/"
C1OUT = "project/results_stage6/portfolio_maintenance/C1/"
THRESHOLDS = {"l1":.10,"equity_gap":.05,"single_gap":.05}


def episodes(rows, key, threshold):
    result=[]
    start=None
    maximum=0.
    for row in rows:
        signed=row[key]
        direction=("above" if signed>threshold+1e-10 else
                   "below" if signed<-threshold-1e-10 else "")
        if start and direction!=start[1]:
            result.append(episode(key,start,row,maximum,False))
            start=None
        if direction and start is None:
            start=(row,direction)
            maximum=0.
        if start:
            maximum=max(maximum,abs(signed))
    if start:
        result.append(episode(key,start,rows[-1],maximum,True))
    return result


def episode(key,start,end,max_gap,censored):
    row,direction=start
    return dict(metric=key,start=row["date"],end=end["date"],direction=direction,
                duration=(end["date"]-row["date"]).days,sessions=end["session"]-row["session"],
                max_gap=max_gap,right_censored=censored)


def quantify(rows,case,orders,waits,count):
    stats,_=summarize(rows,case)
    stats.update({name:count[name] for name in (
        "checks","coincident","triggers","plans","over_observations","over_episodes","no_demand_check",
        "no_trade_demand","checks_without_new_plan","executed","flow_executed","active_executed","blocked","unknown",
        "expired","rejected","invalid_plan","merged_demands","replaced","empty","end_unfinished",
        "unfunded_exit")})
    stats["mean_internal_l1"]=mean(r["internal_l1"] for r in rows if r["internal_l1"] is not None)
    stats["mean_pretrade_l1"]=mean(r["l1_before_trade"] for r in rows)
    stats["mean_exec_l1"]=mean(r["l1_after_trade"] for r in rows if r["executed"])
    stats["mean_flowday_postflow_l1"]=mean(r["l1_after_flow"] for r in rows if r["flow_in"])
    stats["mean_flowday_preflow_l1"]=mean(r["l1_before_flow"] for r in rows if r["flow_in"])
    stats["max_equity"]=max(r["equity"] for r in rows)
    stats["min_equity"]=min(r["equity"] for r in rows)
    stats["active_turnover"]=sum(r["active_turnover"] for r in rows)
    stats["max_funding_commitment_excess"]=max(max(0.,r["committed"]-r["free"]) for r in rows)
    stats["mean_execution_spacing"]=mean(
        (b["date"]-a["date"]).days for a,b in zip(
            [r for r in rows if r["executed"]],[r for r in rows if r["executed"]][1:]))
    completed=[w for w in waits if not w["censored"]]
    stats["waiting_count"]=len(waits)
    stats["waiting_censored"]=len(waits)-len(completed)
    stats["waiting_mean"]=mean(w["elapsed"] for w in completed)
    stats["waiting_p90"]=float(np.percentile([w["elapsed"] for w in completed],90)) if completed else None
    stats["waiting_max"]=max((w["elapsed"] for w in completed),default=None)
    stats["waiting_market"]=sum(w["outcome"]=="market" for w in completed)
    stats["waiting_buy"]=sum(w["outcome"].startswith("buy_") for w in completed)
    stats["waiting_buy_after_inflow"]=sum(w["outcome"]=="buy_after_inflow" for w in completed)
    stats["waiting_market_share"]=stats["waiting_market"]/len(completed) if completed else None
    stats["waiting_buy_after_inflow_share"]=stats["waiting_buy_after_inflow"]/len(completed) if completed else None
    stats["waiting_sell_candidate"]=sum("sell_candidate" in w["outcome"] for w in completed)
    sells=[n["decision"] for n in orders if n["state"]=="executed" and n["active"] and n["sell"]>0]
    stats["waiting_then_next_execution_sale"]=sum(
        w["end"] in sells
        for w in completed if "sell_candidate" in w["outcome"])
    stats["waiting_max_equity_gap"]=max((w["max_equity_gap"] for w in waits),default=None)
    stats["waiting_mean_cash_weight"]=mean(w["mean_cash_weight"] for w in waits)
    stats["mean_order_notional"]=mean(r["buy"]+r["sell"] for r in rows if r["executed"])
    improved=sum(max(0.,r["trade_l1_improvement"]) for r in rows)
    stats["orders_per_1pp_l1_correction"]=stats["order_count"]*.01/improved if improved else None
    stats["notional_cost_diagnostic_10bps"]=(stats["sell"]+stats["buy"])*.001
    all_episodes=[]
    for key,threshold in THRESHOLDS.items():
        found=episodes(rows,key,threshold)
        all_episodes.extend(found)
        stats[key+"_5pp_equiv_breach_ratio"]=sum(abs(r[key])>threshold+1e-10 for r in rows)/len(rows)
        stats[key+"_longest_breach_days"]=max((r["duration"] for r in found),default=0)
        stats[key+"_longest_breach_sessions"]=max((r["sessions"] for r in found),default=0)
        stats[key+"_right_censored"]=any(r["right_censored"] for r in found)
        if key=="equity_gap":
            for direction in ("above","below"):
                stats[direction+"_breach_sessions"]=sum(x["sessions"] for x in found if x["direction"]==direction)
    return stats,all_episodes


def mean(items):
    values=list(items)
    return float(np.mean(values)) if values else None


def pareto(results):
    items=[r for r in results if r["case"]=="H-main-monthly100"]
    keys=("l1_mean","gross_turnover","sell_count")
    groups=[]
    for item in items:
        vector=[item[k] for k in keys]
        dominated=any(all(r[k]<=x+1e-10 for k,x in zip(keys,vector,strict=True))
                      and any(r[k]<x-1e-10 for k,x in zip(keys,vector,strict=True)) for r in items)
        same=next((j for j,(_,v) in enumerate(groups) if all(abs(a-b)<=1e-10
                      for a,b in zip(vector,v,strict=True))),None)
        if same is None:
            same=len(groups)
            groups.append((item["policy"],vector))
        yield dict(policy=item["policy"], equivalent_to=groups[same][0], distinct=len(groups)==same+1
                   and groups[same][0]==item["policy"], **{k:item[k] for k in keys},
                   nondominated=not dominated,extra_sell_vs_W0=item["sell"],
                   extra_turnover_vs_W0=item["gross_turnover"]-next(r["gross_turnover"]
                                                                for r in items if r["policy"]=="W0"))


def verify_c1(results):
    saved=pd.read_csv(ROOT/(C1OUT+"performance.csv"))
    main=saved.loc[saved.case.eq("H-main-monthly100")].set_index("method")
    mapping={"L0":"L0","L1":"L1","W0":"L2","L3":"L3","L4_L2":"L4_L2","II_sell":"L5"}
    for row in results:
        if row["case"]!="H-main-monthly100" or row["policy"] not in mapping:
            continue
        old=main.loc[mapping[row["policy"]]]
        residuals={k:abs(row[k]-float(old[k])) for k in
                   ("value","twr","mdd","l1_mean","gross_turnover","inflow","sell")}
        if max(residuals.values())>1e-7:
            raise ArithmeticError((row["policy"],residuals))
        yield dict(policy=row["policy"],C1_method=mapping[row["policy"]],max_residual=max(residuals.values()),
                   **residuals)


def main(output):
    output.mkdir(exist_ok=True,parents=True)
    if any(output.iterdir()):
        raise ValueError("C2 output must be empty")
    frozen=freeze_check()
    markets,audit,bridges=audited_markets()
    regimes,regime_counts=regime_rules(markets["etf_main"])
    performance,scenarios,wait_events,orders,limit_events,regime_obs=[],[],[],[],[],[]
    cases=[(case,rules,None,None,(),()) for case,rules in historical(markets)]+list(stresses())
    npoints=0
    fields=("date","value","nav","l1","l1_before_trade","l1_before_flow","l1_after_flow",
            "max_gap","single_gap","internal_l1","internal_equity_gap","equity_gap","free","committed","flow_in","flow_out",
            "minimum_extra_cash","buy","sell","active_turnover","residual")
    with gzip_text(output/"deviation_paths.csv.gz") as stream:
        writer=csv.writer(stream,lineterminator="\n")
        writer.writerow(("case","policy",*fields))
        for case,rules,scheduled,known,unknown,forbidden in cases:
            fair=None
            for rule in rules:
                context=dict(case=case.id,policy=rule.name,layer=case.market.label)
                rows,oe,we,ct=simulate(case,rule,scheduled=scheduled,known=known,
                                        unknown=unknown,forbidden=forbidden)
                npoints+=len(rows)
                flows=[(row["date"],row["flow_in"],row["flow_out"]) for row in rows]
                if fair is None:
                    fair=flows
                elif fair!=flows:
                    raise ArithmeticError(f"different confirmed cash flows in {case.id}")
                stats,episodes_=quantify(rows,case,oe,we,ct)
                performance.append(dict(**context,**stats))
                orders.extend(dict(**context,**event) for event in oe)
                wait_events.extend(dict(**context,**event) for event in we)
                limit_events.extend(dict(**context,**event) for event in episodes_)
                scenarios.append(dict(**context,configuration=case.config,flow=case.flow,
                                      weights=str(case.weights),initial_weights=str(case.initial_weights),
                                      initial=case.initial,start=rows[0]["date"],end=rows[-1]["date"],
                                      **{k:v for k,v in vars(rule).items() if k!="name"}))
                if case.id=="H-main-monthly100" and rule.name in ("W0","RB1_monthly","RB2","RB4_50","W4_20_2x"):
                    for reg in regimes:
                        j,k=reg["earliest_index"],reg["latest_index"]
                        regime_obs.append(dict(**context,**reg,twr=rows[k]["nav"]/rows[j]["nav"]-1,
                                               mean_equity=mean(r["equity"] for r in rows[j:k+1])))
                if case.id=="H-main-monthly100" or case.id.startswith("S-"):
                    writer.writerows((case.id,rule.name,*(row[k] for k in fields)) for row in rows)
    outputs={"performance":performance,"scenario_matrix":scenarios,"intent_events":orders,
             "threshold_episodes":limit_events,"wait_events":wait_events,"pareto":list(pareto(performance)),
             "c1_bridge":list(verify_c1(performance)),"data_timeline":audit,"data_bridges":bridges,
             "market_regimes":regime_counts,"regime_observations":regime_obs,"frozen_check":frozen}
    for name,data in outputs.items():
        csv_write(output/f"{name}.csv",data)
    msg=[f"cases={len(cases)} paths={len(performance)} evaluated_points={npoints} waits={len(wait_events)}",
         f"C1_bridges={len(outputs['c1_bridge'])} frozen={len(frozen)} Pareto_labels={sum(x['nondominated'] for x in outputs['pareto'])} Pareto_distinct={sum(x['nondominated'] and x['distinct'] for x in outputs['pareto'])}",
         f"max_cash_residual={max(r['max_abs_residual'] for r in performance):.12g}",
         f"xirr={dict(sorted(Counter(r['mwr_status'] for r in performance).items()))}",
         f"events={dict(sorted(Counter(r['state'] for r in orders).items()))}"]
    (output/"run.log").write_text("\n".join(msg)+"\n",encoding="utf8")
    folder=Path(__file__).resolve().parent
    code=[*folder.glob("*.py"),*(folder.parent/"c1").glob("*.py"),
          folder.parent/"engine.py",folder.parent/"state.py",folder.parent/"run_a.py"]
    inputs=[RETURNS,RELEASE,BRIDGES,C1OUT+"performance.csv",DOC+"实验预登记.md",
            "project/results_stage4/frozen_baseline.json"]
    manifest=dict(pre=PRE,baseline=BASE,python=platform.python_version(),scipy=scipy.__version__,
                  numpy=np.__version__,pandas=pd.__version__,scope="proxy and ideal same-point research",
                  code={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(code)},
                  inputs={n:digest(ROOT/n) for n in inputs},
                  outputs={p.name:digest(p) for p in sorted(output.iterdir())})
    (output/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(*msg,sep="\n")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output",required=True,type=Path)
    main(cli.parse_args().output)
