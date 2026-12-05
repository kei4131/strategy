"""Run stage 5.4.2 experiments from frozen inputs and export auditable tables."""
import argparse
from dataclasses import dataclass
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
from time import perf_counter

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.portfolio_contract.calendar import AssetOpen, ExecutionMode, SessionStatus, next_open
from .audit import check_rows, event_holding, frozen_recheck, reserve_rotation
from .engine import (ALLOCATIONS, CAPITAL, COSTED, FREE, COST, mix, reinvest_economics,
                     rotation, static_shares, theory_static)
from .inputs import (COMMON_START, MAIN_START, THEORY_START, INPUTS, digest, equity_splits,
                     load, opening, recent_target_entry)
from .metrics import (chronology, compare, exposure, module_attribution, performance, periods,
                      phase_attribution, rolling, rolling_summary)

REVIEW="a3233797d54d09b637557094c9e032ea2888e44b"
PREREG="d5471e00fabd68e20c3e1e70f06113afbcb28387"

@dataclass(frozen=True)
class Experiment:
    name: str
    sleeves: tuple
    orders: pd.DataFrame
    markets: pd.DataFrame
    debt: str
    calendar: pd.DataFrame
    entry: pd.Timestamp
    copied_target_from: pd.Timestamp | None = None

def selected_open(raw,dates,assets):
    """The historical execution bound uses observed prices, with planned dates separate."""
    candidates=[]
    for asset in assets:
        for d,row in raw[asset].loc[dates].iterrows():
            candidates.append(AssetOpen(asset,d.date(),opening(d),True,SessionStatus(row.status),
                row.raw_open if row.tradable else None))
    start=opening(dates[0]-pd.Timedelta(days=1))
    filled=next_open(candidates,required_assets=assets,decision_at=start,
                     valuation_date=start.date(),replay_through=opening(dates[-1]),mode=ExecutionMode.OBSERVED)
    if filled is None:
        raise ValueError("No observed common entry")
    return pd.Timestamp(filled.date())

def calendar_rows(data,dates,bond):
    rows=pd.DataFrame(index=dates)
    assets=dict(growth="159915",dividend="512890",bond=bond)
    rows["scheduled_session"]=True
    for k,asset in assets.items():
        s=data.raw[asset].loc[dates]
        for column in s:
            rows[k+"_"+column]=s[column].to_numpy()
    rows["all_joint_observed"]=rows[[k+"_tradable" for k in assets]].all(axis=1)
    rows["information_clock"]="archived_date_labels_observed_ex_post"
    return rows

def etf_experiment(data, name, bond, start, *, fees=COSTED,reinvestment=False,short=False,base=None):
    markets=data.ideal.loc[data.ideal.date.ge(pd.Timestamp(start))]
    dates=pd.DatetimeIndex(markets.date)
    assets=("159915","512890",bond)
    entry=selected_open(data.raw,dates,assets)
    calendar=calendar_rows(data,dates,bond)
    if entry!=dates[0]:
        raise ValueError("Unexpected first jointly executable day")
    if short and not calendar.all_joint_observed.all():
        raise ValueError("The joint alternative sample has an execution gap")
    orders,copied=recent_target_entry(data.orders,entry,prior_target=short)
    dynamic=rotation(markets,orders) if base is None else base.sleeves[0]
    model=reinvest_economics if reinvestment else static_shares
    dividend=model(data.raw["512890"].loc[dates],"512890",(),equity_splits("512890"),start=entry,fees=fees)
    fixed=model(data.raw[bond].loc[dates],bond,data.events[bond],{},start=entry,fees=fees)
    return Experiment(name,(dynamic,dividend,fixed),orders,markets,bond,calendar,entry,copied)

def theory_experiment(data):
    theory=data.theory
    pairs=theory[["growth_total","dividend_total"]].rename(
               columns={"growth_total":"growth_close","dividend_total":"dividend_close"})
    markets=pairs.assign(date=pairs.index,tradable=True,growth_open=pairs.growth_close,
                         dividend_open=pairs.dividend_close).reset_index(drop=True)
    r=rotation(markets,data.theory_orders,fees=FREE,close_only=True)
    d=theory_static(theory.dividend_total,"H20269","dividend")
    b=theory_static(theory.bond_total,"CB_GOV_3_5_WEALTH","bond")
    calendar=theory.assign(scheduled_session=True,all_joint_observed=True,
                            information_clock="matched_close_theoretical_no_executable_price")
    return Experiment("theory_main",(r,d,b),data.theory_orders,markets,"CB_GOV_3_5_WEALTH",calendar,theory.index[0])

def write(out,name,frame):
    options=dict(index=False,encoding="utf-8-sig",lineterminator="\n")
    if name.endswith(".gz"):
        options["compression"]={"method":"gzip","mtime":0}
    frame.to_csv(out/name,**options)

def dump(out,name,x):
    (out/name).write_text(json.dumps(x,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8",newline="\n")

def labeled(frame):
    return frame.rename_axis("date").reset_index()

def joins(rows):
    return pd.concat([x for x in rows if not x.empty],ignore_index=True)

def run_experiments(data):
    main=etf_experiment(data,"etf_main","511010",MAIN_START)
    main_zero=etf_experiment(data,"etf_zero_outer_fee","511010",MAIN_START,fees=FREE,base=main)
    total=etf_experiment(data,"etf_reinvest_economic","511010",MAIN_START,reinvestment=True,base=main)
    theory=theory_experiment(data)
    a=etf_experiment(data,"same_period_511010","511010",COMMON_START,short=True)
    b=etf_experiment(data,"same_period_511520","511520",COMMON_START,short=True,base=a)
    assert a.markets.date.tolist()==b.markets.date.tolist()
    assert a.orders.equals(b.orders) and a.copied_target_from==b.copied_target_from
    return (main,main_zero,total,theory,a,b)

def export(data,experiments,out):
    portfolio={}
    metrics={}
    daily_rows=[]
    modules=[]
    trades=[]
    events=[]
    annual_monthly=[]
    relative=[]
    attrib=[]
    stages=[]
    exposure_rows=[]
    rolls=[]
    schedules=[]
    calendars=[]
    for exp in experiments:
        calendars.append(labeled(exp.calendar).assign(scenario=exp.name,bond=exp.debt))
        schedules.append(exp.orders.assign(scenario=exp.name,
            position_effect="after_close" if exp.name=="theory_main" else "at_open",
            copied_old_target_from=exp.copied_target_from))
        for group,w in ALLOCATIONS.items():
            daily,ledger,tx,actions=mix(exp.sleeves,w,scenario=exp.name,plan=group)
            portfolio[(exp.name,group)]=(daily,ledger,tx)
            key=dict(scenario=exp.name,group=group)
            metrics[(exp.name,group)]=performance(daily.nav)|key
            daily["daily_return"],daily["drawdown"],_=chronology(daily.nav)
            base,base_ledger,_=portfolio[(exp.name,"A")]
            daily["q"]=daily.nav/base.nav
            daily_rows.append(labeled(daily))
            modules.append(labeled(ledger))
            trades.append(tx)
            events.append(actions)
            annual_monthly.append(periods(daily.nav).assign(**key))
            expo=exposure(daily,tx)|key
            exposure_rows.append(expo)
            attrib.extend(row|key for row in module_attribution(ledger,base_ledger,daily.nav))
            stages.extend(row|key for row in phase_attribution(daily,ledger,base,base_ledger,exp.orders.date))
            relative.append(compare(daily,base,metrics[(exp.name,group)],metrics[(exp.name,"A")])|key)
            rolls.append(rolling(daily.nav,base.nav).assign(**key))
    performance_table=pd.DataFrame(metrics.values())
    daily_table=joins(daily_rows)
    rel_table=pd.DataFrame(relative)
    all_rolling=joins(rolls)
    module_table=joins(modules)
    attribution=pd.DataFrame(attrib)
    keys=["cagr","volatility","mdd","sharpe","calmar","final_nav"]
    direction=[]
    for reference,case in (("same_period_511010","same_period_511520"),("etf_main","etf_zero_outer_fee"),
                            ("etf_main","etf_reinvest_economic")):
        for group in ALLOCATIONS:
            a,b=metrics[(reference,group)],metrics[(case,group)]
            left=portfolio[(reference,group)][0]
            right=portfolio[(case,group)][0]
            delta=compare(right,left,b,a)
            direction.append(dict(reference=reference,case=case,group=group,
                **{"reference_"+k:a[k] for k in keys},**{"case_"+k:b[k] for k in keys},
                nav_difference=b["final_nav"]-a["final_nav"],**delta))
    nrows=[]
    for exp in experiments:
        c=exp.calendar
        nrows.append(dict(scenario=exp.name,start=c.index[0],end=c.index[-1],valuation_days=len(c),
          joint_observations=int(c.all_joint_observed.sum()),not_joint_dates="|".join(
                c.loc[~c.all_joint_observed].index.strftime("%Y-%m-%d")),
          initial_static_entry=exp.entry,copied_target_execution=exp.copied_target_from,
          first_dynamic_execution=exp.orders.date.min(),
          real_open=exp.name!="theory_main",bond=exp.debt))
    files={
      "allocations.csv":pd.DataFrame.from_dict(ALLOCATIONS,orient="index",columns=["rotation","static_red","bond"]).rename_axis("group").reset_index(),
      "coverage.csv":pd.DataFrame(nrows), "performance.csv":performance_table, "relative_to_A.csv":rel_table,
      "bond_fee_dividend_comparisons.csv":pd.DataFrame(direction),
      "etf_daily.csv.gz":daily_table.loc[~daily_table.scenario.eq("theory_main")],
      "theory_daily.csv.gz":daily_table.loc[daily_table.scenario.eq("theory_main")],
      "module_ledger.csv.gz":module_table, "trades_and_costs.csv":joins(trades),
      "corporate_action_journal.csv":joins(events), "calendar_and_marks.csv.gz":joins(calendars),
      "exposure_summary.csv":pd.DataFrame(exposure_rows), "execution_plan.csv":joins(schedules),
      "period_performance.csv":joins(annual_monthly), "rolling.csv.gz":all_rolling,
      "rolling_summary.csv":rolling_summary(all_rolling),
      "module_attribution.csv":attribution,"holding_phases.csv":pd.DataFrame(stages),
    }
    for name,frame in files.items():
        write(out,name,frame)
    return portfolio

def verify(data,experiments,portfolio,out):
    independent={}
    checks=[]
    for e in (experiments[0],experiments[3],experiments[4],experiments[5]):
        theory=e.name=="theory_main"
        rate=0. if theory else .0005
        f=reserve_rotation(e.markets,e.orders,CAPITAL,rate)
        ind=f.copy()
        ind["cost"]=f.cost
        if e.name=="etf_main":
            checks+=frozen_recheck(f,e.sleeves[0],e.sleeves[0].trades)
        daily,modules,tx=portfolio[(e.name,"C")]
        chosen=f*.25
        chosen["cash"]=chosen.waiting+chosen.ordinary
        check=cross_module(modules,"rotation",chosen)
        checks+=check_rows(e.name+"-C-independent-rotation",check,chosen,
                           [(k,k,k) for k in ("nav","growth","dividend","cash","cost")])
        expected_nav=f.nav*.25
        expected_fee=f.cost*.25
        for name,asset,weight,key in (("static_red","512890",.25,"dividend"),("bond",e.debt,.50,"bond")):
            own=modules.loc[modules.module.eq(name)].copy()
            own["cost"]=own.commission+own.slippage
            if theory:
                p=data.theory["dividend_total" if key=="dividend" else "bond_total"]
                other=pd.DataFrame({"nav":CAPITAL*weight*p/p.iloc[0],"cost":0.},index=p.index)
                cols=[(k,k,k) for k in ("nav","cost")]
            else:
                events=data.events[asset] if key=="bond" else ()
                splits=equity_splits(asset) if key=="dividend" else {}
                other=event_holding(data.raw[asset].loc[daily.index],asset,events,splits,e.entry,CAPITAL*weight,rate)
                cols=[(k,k,k) for k in ("nav","cost","shares","ordinary","locked","receivable")]+[("security",key,"security")]
            checks+=check_rows(e.name+"-C-independent-"+name,own,other,cols)
            expected_nav+=other.nav
            expected_fee+=other.cost
        combined=pd.DataFrame({"nav":expected_nav,"cost":expected_fee})
        checks+=check_rows(e.name+"-C-portfolio",daily.assign(cost=daily.commission+daily.slippage),
                           combined,[("nav","nav","nav"),("cost","cost","cost")])
        independent[e.name]=labeled(combined).assign(scenario=e.name,group="C")
    write(out,"independent_reconciliation.csv",pd.DataFrame(checks))
    write(out,"independent_C_paths.csv.gz",joins(list(independent.values())))
    return len(checks)

def cross_module(modules,name,expected):
    f=modules.loc[modules.module.eq(name)].copy()
    assert f.index.equals(expected.index)
    return f.assign(cash=f.waiting+f.ordinary,cost=f.commission+f.slippage)

def run(out,checkpoint):
    if not re.fullmatch("[a-f0-9]{40}",checkpoint) or checkpoint!=PREREG:
        raise ValueError("Supply the verified preregistration commit")
    tick=perf_counter()
    data=load()
    study=run_experiments(data)
    print("5.4.2 frozen calendars: main ETF 1910/1908, theory 2757, same-period 999")
    p=export(data,study,out)
    checks=verify(data,study,p,out)
    files=list(INPUTS)
    archived={str(x.relative_to(ROOT)):digest(x) for x in sorted(files)}
    for f,h in data.manifest["frozen_input_files"].items():
        archived["frozen_snapshot/data/"+f]=h
    dump(out,"manifest.json",dict(version="stage5.4.2-v1",strategy=data.manifest["strategy_version"],
      cutoff="2026-12-04",review_baseline=REVIEW,preregistration=checkpoint,capital=CAPITAL,
      weights=ALLOCATIONS,transaction_fee_bps={"commission":3,"slippage":2},cash_rate=0,rf=0,
      case_order=[e.name for e in study],securities={"ETF":["159915","512890","511010","511520"],
        "index_signal":["399006","H30269"],"index_return":["399606","H20269","CB_GOV_3_5_WEALTH"]},
      start_main=MAIN_START,start_theory=THEORY_START,start_common=COMMON_START,rolling_sessions_per_year=252,
      rolling_years=[1,3,5,7],rolling_step=21,independent_checks=checks,
      sources_sha256=archived,frozen_code_sha256=data.manifest["code_files_sha256"],
      runtime=dict(python=platform.python_version(),pandas=version("pandas"),numpy=version("numpy"),
                   matplotlib=version("matplotlib")),output_sha256={f.name:digest(f) for f in sorted(out.iterdir())}))
    print(f"Exported {len(study)} cases × {len(ALLOCATIONS)} allocations, {checks} independent checks in {perf_counter()-tick:.1f}s")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--preregistration",required=True)
    a=parser.parse_args()
    if a.out.exists() and any(a.out.iterdir()):
        parser.error("Use an empty output directory to protect prior experiments")
    a.out.mkdir(parents=True,exist_ok=True)
    run(a.out,a.preregistration)

if __name__=="__main__":
    main()
