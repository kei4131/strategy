"""C3-A scoped historical paths and B2 verification; no policy grid search."""
import argparse
from collections import Counter
import csv
from dataclasses import asdict,replace
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd
import scipy

from ..c1.ledger import path as ideal
from ..c1.market import audited_markets as ideal_market
from ..c1.metrics import summarize
from ..c1.protocol import registered as ideal_cases
from ..c1.run import csv_write,gzip_text
from ..c2.engine import simulate as c2_ideal
from ..c2.protocol import W0
from ..run_a import ROOT,digest,freeze_check
from ..state import Q
from .funding import Wallet
from .ledger import Case,simulate,legal_capacity
from .market import load_market
from .policy import monitor,extra_needed,timing
from .replay import reconcile
from .trading import Fee


PRE="c47b6de3ce0ac0e274abdd5fc730c07ae585d0bb"
BASE="2894ae53e409c291c11064254b9739fa45a09d86"
PREFIX="project/results_stage6/portfolio_maintenance/"
RATE=Q(".0003")
SLIP=Q(".0002")
FIVE=Fee(RATE,Q(5),SLIP)


def cases():
    yield Case("T1_raw_fraction",3000,"T1",fraction=True)
    yield Case("T2_raw_lots",3000,"T2")
    for floor in (0,1,5):
        yield Case(f"T3_fee_floor{floor}",3000,"T3",Fee(RATE,Q(floor),SLIP))
    yield Case("cash_no_trade",3000,"T2",method="R0")
    yield Case("small_500",500,"T3",FIVE)
    yield Case("small_1500_accumulate",1500,"T3",FIVE,accumulate=300)
    yield Case("fixed_500_flow",3000,"T3",FIVE,funds="500",method="R1")
    yield Case("R5_discrete",1500,"T3",FIVE,method="R5")
    yield Case("extension_5pct",20000,"T3",FIVE,funds="5pct",method="R3",expansion=True)
    yield Case("irregular_no_drip",20000,"T3",FIVE,funds="irregular")
    yield Case("irregular_drip",20000,"T3",FIVE,funds="irregular",dividends=True)
    yield Case("paused_F",20000,"T4",FIVE,funds="pause",sell="F",lag=2,reuse=True)
    yield Case("paused_G",20000,"T4",FIVE,funds="pause",sell="G",lag=2,reuse=True)
    active=Case("lag0_explicit",100000,"T3",FIVE,funds="none",sell="complete",reuse=True)
    yield active
    yield replace(active,id="lag2_unlicensed",mode="T4",lag=2,reuse=False)
    yield replace(active,id="lag2_licensed",mode="T4",lag=2)
    yield replace(active,id="lag2_partial",mode="T4",lag=2,fraction_repair=Q(".5"))
    yield replace(active,id="lag2_boundary",mode="T4",lag=2,repair_edge=Q(".05"))
    yield replace(active,id="lag2_middle",mode="T4",lag=2,repair_edge=Q(".025"))


def prior_bridge():
    market,_,_=ideal_market()
    c=next(x for x in ideal_cases(market) if x.id=="H-main-monthly100")
    for base,label,make in (("C1","L2",lambda:ideal(c,"L2")[0]),
                            ("C2","W0",lambda:c2_ideal(c,W0)[0])):
        saved=pd.read_csv(ROOT/(PREFIX+base+"/performance.csv"))
        method="method" if base=="C1" else "policy"
        anchor=saved.loc[saved.case.eq(c.id)&saved[method].eq(label)].iloc[0]
        s,_=summarize(make(),c)
        diff=max(abs(s[k]-anchor[k]) for k in ("value","inflow","twr","mdd","l1_mean","gross_turnover"))
        if diff>1e-7:
            raise ArithmeticError("published anchor failed")
        yield dict(case=base+"_"+label,layer="T0",initial=c.initial,
                   anchor_max_abs_diff=diff,**{k:v for k,v in s.items() if k!="initial"})


def hypotheticals():
    result=[]
    c=Case("hypothetical",1000,"T4")
    w=c.weights
    value={"D":Q(600),"B":Q(400)}
    risk=monitor(value,w,Q(1000))
    continuous=extra_needed(value,w,Q(1000),Q(".05"))
    for label,forecast,prices,mode in (("future_sufficient",200,(1,1),"G"),
                                         ("future_lot_too_big",200,(1,10),"G"),
                                         ("forecast_missing",0,(1,1),"G"),
                                         ("fixed_without_forecast",0,(1,1),"F")):
        holdings={a:value[a]/px for a,px in zip(value,prices,strict=True)}
        wallet=Wallet()
        now,later=legal_capacity(c,holdings,dict(zip(value,map(Q,prices),strict=True)),w,wallet,0,0,Q(forecast))
        decision=timing(mode,risk,0,forecast,continuous,now,later,0)
        result.append(dict(case=label,step="forecast",decision=decision,possible_at_price=later,
                           continuous_min=continuous,projected_cash=forecast,actual_permitted_cash=wallet.total))
    # Independent 50/50 control under zero interest, with no actual market price for cash.
    result.append(dict(case="synthetic_strategic_cash",step="valuation",decision="no_trade",
                       initial_equity=500,strategic_cash=500,end_equity=550,end_economic=1050,twr=.05))
    growth=monitor({"D":Q(300),"G":Q(200),"B":Q(500)},
                   {"D":Q(".4"),"G":Q(".1"),"B":Q(".5")},Q(1000))
    result.append(dict(case="equity_internal",step="risk",decision="|".join(growth.triggers(Q(".05"))),
                       equity_offset=growth.equity_signed,internal=Q(".2")))
    return result


def report_metrics(case,rows,transactions,waiting):
    s,_=summarize(rows,case)
    count=Counter(r["state"] for r in transactions)
    fees=sum(r["fee"] for r in rows)
    slip=sum(r["slippage"] for r in rows)
    floor=sum(r["minimum_fee_extra"] for r in rows)
    recovered=count["configuration_recovered"]
    still=count["configuration_still_outside"]
    needs={r["need"] for r in waiting if r.get("need")}
    filled={r.get("need") for r in transactions if r["state"]=="filled" and r["side"]=="sell"}
    settled={r.get("need") for r in transactions if r["state"] in ("cash_trade_allowed","cash_unlicensed")
             and r.get("origin")=="sale"}
    improvement=sum(max(0.,r["trade_l1_improvement"]) for r in rows)
    return dict(case=case.id,layer=case.mode,**s,fees=fees,fee_floor_increment=floor,
                proportional_fee=fees-floor,slippage=slip,cost_vs_net=(fees+slip)/s["net_contributed"],
                cost_vs_ending_value=(fees+slip)/s["value"],
                cost_per_1pp_improved=(fees+slip)*.01/improvement if improvement else None,
                average_fee_per_maintenance=fees/(recovered+still) if recovered+still else None,
                standalone_recoveries=recovered,still_outside=still,
                within_5pp_on_execution=recovered/(recovered+still) if recovered+still else None,
                daily_equity_breach=sum(abs(r["equity_gap"])>.05 for r in rows),
                daily_internal_breach=sum(r["internal"]>.05 for r in rows),
                avg_eligible=sum(r["eligible_free"] for r in rows)/len(rows),
                avg_restricted_weight=sum((r["locked"]+r["receivable"])/r["value"] for r in rows)/len(rows),
                attributed_trade_needs=len(needs&filled),settled_sale_needs=len(needs&settled),
                waited_candidates=len(needs),wait_records=len(waiting),
                order_eligibility_ratio=count["filled"]/count["submitted_next_open"] if
                count["submitted_next_open"] else None,
                **{k:count[k] for k in ("submitted_next_open","no_legal_order","price_budget_rejected",
                                        "blocked","corporate_action_invalidated","right_censored",
                                        "receivable_right_censored","dividend_accrued","cash_unlicensed")})


def main(output):
    output.mkdir(parents=True,exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("C3-A needs empty results directory")
    frozen=freeze_check()
    points,splits,dividends,missing,inputs=load_market()
    equiv,b2_trace,failures=reconcile()
    base=list(prior_bridge())
    perf=[]; journal=[]; waiting=[]; matrix=[]
    with gzip_text(output/"share_ledger.csv.gz") as stream:
        writer=None
        for case in cases():
            rows,j,w=simulate(case,points,splits,dividends)
            stat=report_metrics(case,rows,j,w)
            perf.append(stat)
            config=asdict(case)
            matrix.append(dict(**config,weights=str(case.weights),
                               data_scope="raw ETF proxy; archive open conditional"))
            journal.extend(dict(case=case.id,**r) for r in j)
            waiting.extend(dict(case=case.id,**r) for r in w)
            block=[dict(case=case.id,**row) for row in rows]
            if writer is None:
                cols=[k for k in block[0] if not k.startswith("G_")]
                cols.extend(("G_shares","G_raw_close","G_sellable_next_session"))
                writer=csv.DictWriter(stream,cols,lineterminator="\n")
                writer.writeheader()
            writer.writerows(block)
    links={p["case"]:p for p in base+perf}
    bridge=[]
    for before,after,note in (
        ("C1_L2","C2_W0","ideal rule regression"),
        ("C1_L2","T1_raw_fraction","raw prices, actual distribution cash, initial deployment and opening clock"),
        ("T1_raw_fraction","T2_raw_lots","100-share lot and allocator"),
        ("T2_raw_lots","T3_fee_floor0","commission and modeled execution loss"),
        ("T3_fee_floor0","T3_fee_floor1","minimum fee 1"),
        ("T3_fee_floor1","T3_fee_floor5","minimum fee 5"),
        ("lag0_explicit","lag2_licensed","modeled proceeds availability after two sessions"),
        ("lag2_unlicensed","lag2_licensed","same availability with different source permission"),
        ("lag2_licensed","lag2_partial","integerized half correction"),
        ("lag2_licensed","lag2_boundary","integerized conditional tolerance edge"),
        ("lag2_boundary","lag2_middle","move toward half-band")):
        a,b=links[before],links[after]
        bridge.append(dict(before=before,after=after,delta_terminal=b["value"]-a["value"],
                           delta_annual_twr=b["twr_annual"]-a["twr_annual"],delta_l1=b["l1_mean"]-a["l1_mean"],
                           interpretation=note,causal="paired but path dependent"))
    actions=[dict(kind="split",date=day,asset=asset,factor=factor) for (day,asset),factor in splits.items()]
    actions.extend(dict(kind="distribution",date=e.ex_date,record=e.record_date,announced=e.announced_on,
                        pay=e.pay_date,asset="B",per_old_share=e.per_old_share,evidence=s,source=n)
                   for e,s,n in dividends)
    tables=dict(performance=perf,scenario_matrix=matrix,transactions=journal,wait_events=waiting,
                T0_anchors=base,bridge=bridge,b2_equivalence=equiv,b2_events=b2_trace,
                b2_exceptions=failures,synthetic_controls=hypotheticals(),data_exceptions=missing,
                corporate_actions=actions,frozen_check=frozen)
    for name,table in tables.items():
        csv_write(output/f"{name}.csv",table)
    lines=[f"historic_paths={len(perf)} valuations={len(perf)*len(points)} calendar={len(points)} jointly_observed={sum(p.common for p in points)}",
           f"historical_actions={len(actions)} b2_controls={len(equiv)} B2_only_paths={len(failures)} T0_anchors={len(base)} frozen={len(frozen)}",
           f"max_unexplained_cash={max(p['max_abs_residual'] for p in perf):.12g}",
           f"events={dict(sorted(Counter(x['state'] for x in journal).items()))}",
           f"wait={dict(sorted(Counter(x['state'] for x in waiting).items()))}"]
    (output/"run.log").write_text("\n".join(lines)+"\n",encoding="utf8")
    for n in ("C1","C2"):
        path=PREFIX+n+"/performance.csv"
        inputs[path]=digest(ROOT/path)
    here=Path(__file__).resolve().parent
    desk="06-第六阶段/6.3.5-C3-A/实验预登记.md"
    task="06-第六阶段/历史档案/6.3.5-C3-A原始任务.md"
    inputs.update({n:digest(ROOT/n) for n in (desk,task,"project/stage5/portfolio_base/inputs.py")})
    code=set(p for folder in (here,here.parent,*(here.parent/n for n in ("b1","b2","c1","c2"))) for p in folder.glob("*.py"))
    manifest=dict(pre=PRE,baseline=BASE,python=platform.python_version(),numpy=np.__version__,
                  pandas=pd.__version__,scipy=scipy.__version__,inputs=inputs,
                  code={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(code)},
                  outputs={p.name:digest(p) for p in sorted(output.iterdir())})
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(*lines,sep="\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    main(parser.parse_args().output)
