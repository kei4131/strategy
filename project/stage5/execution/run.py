"""Run and export every fixed Stage 5.3 experimental family."""

import argparse
from hashlib import sha256
import json
from importlib.metadata import version
import logging
from pathlib import Path
import platform
from time import perf_counter

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.capital.config import BASE_FEES, Fees
from stage5.capital.ledger import Tape
from stage5.capital.market import CLOSE, OPEN, load_research_market, orders_for
from stage5.mechanism.data import prepare

from .engine import configured_orders, run
from .history import CAPITAL, ENTRY_HORIZONS, compare_histories, initial_entry, match_quotes, stats
from .stresses import DELAYS, DURATIONS, PRINCIPALS, SEED, errors, execution_sweep


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def frozen_test(tape, plans, frozen):
    replay, checks={},{}
    for strategy in ("rotation_75","rotation_100"):
        tilt=strategy.split("_")[-1]
        nav,steps,orders=run(tape,plans[strategy])
        original=pd.read_csv(ROOT/f"results_stage4/frozen_rotation_{tilt}_daily.csv")
        saved_trades=pd.read_csv(ROOT/f"results_stage4/frozen_rotation_{tilt}_trades.csv")
        assert nav.date.dt.strftime("%Y-%m-%d").tolist()==original.date.tolist()
        np.testing.assert_allclose(nav.nav,original.nav,rtol=1e-10,atol=1e-7)
        assert steps.date.dt.strftime("%Y-%m-%d").tolist()==saved_trades.date.tolist()
        np.testing.assert_allclose((nav.commission+nav.slippage).sum(),frozen["baseline_performance"][strategy]["transaction_cost"],atol=1e-7)
        s=stats(nav.nav.to_numpy())
        expected=frozen["baseline_performance"][strategy]
        for key, old in (("cagr","cagr"),("mdd","max_drawdown")):
            np.testing.assert_allclose(s[key],expected[old],atol=1e-10)
        checks[strategy]=dict(cagr=s["cagr"],mdd=s["mdd"],ending_nav=nav.nav.iloc[-1],execution_days=len(steps),
                              legs=len(orders),max_nav_delta=float(np.max(np.abs(nav.nav-original.nav))))
        replay[strategy]=nav
    return replay,checks


def summarize_roll(roll):
    columns=["return_basis","strategy","benchmark","years","method","initialization"]
    rows=[]
    for labels, x in roll.groupby(columns,sort=False):
        worst=x.loc[x.return_total.idxmin()]
        rows.append(dict(zip(columns,labels),n=len(x),positive=(x.return_total>0).mean(),
                         median_relative=x.return_total.median(),p05=x.return_total.quantile(.05),
                         p95=x.return_total.quantile(.95),worst_relative=worst.return_total,
                         worst_start=worst.start,worst_end=worst.end,median_cagr_diff=x.cagr_gap.median()))
    return pd.DataFrame(rows)


def summarize_entries(entries):
    rows=[]
    for category, part in (("monthly",entries[entries.month]),("quarterly",entries[entries.quarter]),
                           ("yearly",entries[entries.year]),("prior_growth",entries[entries.prior_candidate.eq("growth")]),
                           ("prior_dividend",entries[entries.prior_candidate.eq("dividend")]),
                           ("prior_normal",entries[entries.prior_candidate.eq("none")])):
        for (scheme,h),x in part.groupby(["scheme","horizon"]):
            complete=x[x.complete]
            if complete.empty:
                rows.append(dict(sample=category,scheme=scheme,horizon=h,n=0,censored=len(x)))
                continue
            worst=complete.loc[complete.return_total.idxmin()]
            rows.append(dict(sample=category,scheme=scheme,horizon=h,n=len(complete),censored=len(x)-len(complete),
                             return_median=complete.return_total.median(),median_cagr=complete.cagr.median(),worst_return=worst.return_total,
                             worst_origin=worst.origin,median_mdd=complete.mdd.median(),
                             worst_mdd=complete.mdd.min(),worst_floating_loss=complete.max_floating_loss.min(),
                             median_cash_wait=complete.wait_sessions.median(),censored_waits=int(complete.wait_censored.sum()),
                             observed_exposure_convergence=complete.observed_exposure_convergence.mean(),
                             median_exposure_convergence=complete.loc[complete.observed_exposure_convergence,"convergence_sessions"].median(),
                             median_initial_cost=complete.initial_cost.median(),
                             median_return_minus_A=complete.return_minus_A.median(),
                             median_relative_to_continuous=complete.relative_to_continuous.median()))
    return pd.DataFrame(rows)


def alignment_summary(alignment):
    rows=[]
    for asset,x in alignment.groupby("return_basis"):
        for stage in ("candidate","confirmed","signal","target_on_close"):
            row=dict(return_basis=asset,stage=stage,n=len(x),agreement=(x[f"{stage}_price"]==x[f"{stage}_total"]).mean())
            for basis in ("price","total"):
                values=x[f"{stage}_{basis}"]
                row[f"{basis}_active"]=int(values.ne("none").sum() if stage!="confirmed" else values.sum())
            rows.append(row)
    return pd.DataFrame(rows)


def event_leads(alignment,daily):
    rows=[]
    for asset,x in alignment.groupby("return_basis"):
        calendar=pd.DatetimeIndex(x.date)
        for direction in ("growth","dividend"):
            a=x[x.signal_price.eq(direction)][["date","planned_execution_date_price"]].reset_index(drop=True)
            b=x[x.signal_total.eq(direction)][["date","planned_execution_date_total"]].reset_index(drop=True)
            for i,row in a.add_suffix("_p").join(b.add_suffix("_tr"),how="outer").iterrows():
                pr,tr=row.date_p,row.date_tr
                gap=calendar.get_loc(tr)-calendar.get_loc(pr) if pd.notna(pr) and pd.notna(tr) else np.nan
                rows.append(dict(return_basis=asset,direction=direction,ordinal=i+1,price_target=pr,total_target=tr,
                                 price_fill=row.planned_execution_date_price_p,total_fill=row.planned_execution_date_total_tr,
                                 target_gap_sessions=gap,paired=pd.notna(gap)))
    tilt=[]
    chosen=daily.query("strategy != 'growth' and signal_basis != 'static'")
    for (asset,strategy),x in chosen.groupby(["return_basis","strategy"]):
        if set(x.signal_basis)!={"price","total"}:
            continue
        wide=x.pivot(index="date",columns="signal_basis",values="growth")
        delta=wide.price-wide.total
        tilt.append(dict(return_basis=asset,strategy=strategy,n=len(wide),mean_absolute_growth_weight_delta=delta.abs().mean(),
                         max_absolute_growth_weight_delta=delta.abs().max(),growth_weight_disagrees=(delta.abs()>1e-8).mean()))
    return pd.DataFrame(rows),pd.DataFrame(tilt)


def attribution(p, entry, sweep, tape, commands, replay, history):
    def long_return(asset,basis,strategy):
        return p.query("return_basis == @asset and signal_basis == @basis and strategy == @strategy").cagr.iloc[0]
    def s(env,c,minimum,n):
        return sweep.query("environment == @env and capital == @c and minimum == @minimum and days == @n and commission_bp == 3 and policy == 'replace'").cagr.iloc[0]
    free,_,_=run(tape,commands,fees=Fees(0,0,0))
    t0=s("fractional",100000,0,1)
    t1=s("fractional",100000,0,60)
    middle=s("integer",1000,0,60)
    final=s("integer",1000,5,60)
    pairs=[
        ("index_return_reinvestment_at_price_signal",long_return("price","price","rotation_75"),long_return("total","price","rotation_75")),
        ("signal_basis_at_total_return",long_return("total","price","rotation_75"),long_return("total","total","rotation_75")),
        ("signal_basis_while_holding_etf_quotes",long_return("etf_matched","price","rotation_75"),long_return("etf_matched","total","rotation_75")),
        ("static_drift_to_timed_direction_75",long_return("etf_frozen","static","drift_50"),t0),
        ("same_direction_target_75_to_100",t0,long_return("etf_frozen","frozen","rotation_100")),
        ("fee_on_baseline",stats(free.nav.to_numpy())["cagr"],t0),
        ("fractional_1d_to_60d",t0,t1),
        ("fractional_to_integer_and_cash_1000",t1,middle),
        ("minimum_commission_1000",middle,final),
    ]
    m=entry.query("sample == 'monthly' and horizon == 250").set_index("scheme")
    pairs += [(f"initial_{case}_minus_A_monthly250",m.loc["A","median_cagr"],m.loc[case,"median_cagr"]) for case in "BCDEF"]
    table=pd.DataFrame([dict(component=k,from_cagr=a,to_cagr=b,cagr_difference=b-a) for k,a,b in pairs])
    idx=sorted(commands)
    wealth=replay.nav.to_numpy()
    benchmark=history.query("return_basis == 'etf_frozen' and strategy == 'annual_50'").nav.to_numpy()
    excess=wealth-benchmark
    assert len(excess)==len(tape.dates)
    phases=[]
    for i,(a,b) in enumerate(zip([0,*idx],[*idx,len(wealth)])):
        initial=CAPITAL if a==0 else wealth[a-1]
        gain=wealth[b-1]-initial
        benchmark_gain=benchmark[b-1]-(CAPITAL if a==0 else benchmark[a-1])
        relative_gain=excess[b-1]-(0. if a==0 else excess[a-1])
        phases.append(dict(phase=i,start=tape.dates[a],end=tape.dates[b-1],
                           direction="cash" if i==0 else commands[a].label,gain=gain,
                           share_of_total_gain=gain/(wealth[-1]-CAPITAL),annual_50_gain=benchmark_gain,
                           excess_gain=relative_gain,share_of_net_excess=relative_gain/excess[-1] if excess[-1] else np.nan))
    return table,pd.DataFrame(phases)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"results_stage5/execution")
    a=parser.parse_args()
    output=a.output
    if output.exists() and any(output.iterdir()):
        parser.error("Use a new output directory for a research rerun.")
    output.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(message)s",
        handlers=[logging.StreamHandler(),logging.FileHandler(output/"run.log",encoding="utf-8")])
    log=logging.getLogger("execution")
    starting = perf_counter()
    raw,adjusted,marks,frozen=load_research_market()
    panel,_,_,_,inputs=prepare()
    adjusted=adjusted.assign(growth_split=1.,dividend_split=1.,growth_dividend=0.,dividend_dividend=0.)
    market,unadjusted=Tape.read(adjusted),Tape.read(raw)
    plans={k:configured_orders(adjusted,v) for k,v in orders_for(adjusted,marks,frozen).items()}
    baseline,check=frozen_test(market,plans,frozen)
    (output/"frozen_validation.json").write_text(json.dumps(dict(strategy=frozen["strategy_version"],cutoff=frozen["data_cutoff_Asia_Shanghai"],
        atol_nav=1e-7,rtol_nav=1e-10,results=check),indent=2)+"\n","utf-8")
    def save(name,data):
        data.to_csv(output/f"{name}.csv",index=False,encoding="utf-8-sig",lineterminator="\n")
    log.info("5.3.1/2 long history, static controls, rolling and signal cross-design")
    q,index_marks=match_quotes(panel)
    p,d,x,alignment,rolling=compare_histories(q,index_marks,market,marks)
    leads,weight_gaps=event_leads(alignment,d)
    rs=summarize_roll(rolling)
    for label,frame in (("long_period_performance",p),("signal_event_alignment",alignment),
                        ("signal_agreement",alignment_summary(alignment)),("signal_basis_comparison",p[p.signal_basis.ne("static")]),
                        ("relative_performance",x),("rolling_excess_returns",rolling),("rolling_excess_summary",rs)):
        save(label,frame)
    d.to_csv(output/"historical_paths.csv.gz",index=False,compression={"method":"gzip","mtime":0})
    save("signal_event_leads",leads)
    save("signal_weight_disagreement",weight_gaps)
    commands=plans["rotation_75"]
    replay=baseline["rotation_75"]
    ref=replay.nav.to_numpy()
    log.info("5.3.3 initial entry")
    entry=initial_entry(market,commands,marks,replay)
    ei=summarize_entries(entry)
    save("initial_entry_results",entry)
    save("initial_entry_summary",ei)
    log.info("5.3.4 execution design")
    sweep,counts,steps,paths=execution_sweep(market,unadjusted,commands,ref)
    save("staged_execution_results",sweep)
    summary_fields = ["environment","capital","minimum","commission_bp","slippage_bp","days",
                      "policy","cagr","mdd","relative_final","relative_cagr","orders","zero_orders",
                      "commission","slippage","average_cash","max_path_error","scheduled_completions",
                      "realized_weight_completions","delta_return_vs_same_cost_1d"]
    save("staged_execution_summary",sweep[summary_fields])
    save("execution_order_statistics",counts)
    save("execution_path_error",steps)
    log.info("5.3.5 fixed stress cases")
    stress,combined,stress_paths=errors(market,unadjusted,commands,marks,ref)
    save("signal_error_stress",stress)
    save("combined_stress_results",combined)
    pd.concat([paths,stress_paths],ignore_index=True).to_csv(output/"representative_daily_ledgers.csv.gz",
         index=False,compression={"method":"gzip","mtime":0})
    attr,phase=attribution(p,ei,sweep,market,commands,replay,d)
    save("performance_attribution",attr)
    save("holding_stage_contribution",phase)
    run_info=dict(experiment_id="rotation-stage5.3-2026-12-05-v1", preregistered_commit="9562ef3e1136a501083a4b2b89305969f768882c",
                  version=frozen["strategy_version"],cutoff=frozen["data_cutoff_Asia_Shanghai"],seed=SEED,
                  entry=ENTRY_HORIZONS,rolling_years=[1,3,5,7],rolling_stride=21,execution_days=DURATIONS,principals=PRINCIPALS,
                  minimum_commissions=[0,1,5],standard_commission_bp=3,standard_slippage_bp=2,
                  stress_commission_bp=65, lot_size=100, annualization_sessions=252,
                  delay_sessions=DELAYS,individual_case_counts=dict(rolling=len(rolling),initial=len(entry),staged=len(sweep),stress=len(stress),combined=len(combined)),
                  elapsed_seconds_before_report=round(perf_counter()-starting,3),
                  censored_entry_rows=int((~entry.complete).sum()),nonfill_step_rows=int(steps.zero_trade.sum()),
                  incomplete_notes="Right-censored entry horizons lack terminal return metrics; nonfill steps retained. No historical overlapping targets.",
                  source_code={z.name:digest(z) for z in sorted(Path(__file__).parent.glob("*.py"))},
                  prior_data_and_code=inputs,python=platform.python_version(),
                  dependencies={n:version(n) for n in ("numpy","pandas","scipy","statsmodels","matplotlib")})
    (output/"experiment_manifest.json").write_text(json.dumps(run_info,ensure_ascii=False,indent=2)+"\n","utf-8")
    from .report import render
    render(output,p,d,rs,rolling,ei,entry,sweep,steps,stress,combined,attr,phase)
    log.info("Complete: %s",run_info["individual_case_counts"])
