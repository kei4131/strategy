"""Checks against the archived 5.3 run and transaction-day attribution."""

import json

import numpy as np
import pandas as pd

from stage5.execution.engine import run
from stage5.execution.history import CAPITAL, with_initial
from stage5.execution.run import frozen_test
from .ledger import simulate


ATOL = 1e-8
RTOL = 1e-10


def decomposed_pnl(tape,replay,capital=CAPITAL):
    previous_shares = np.vstack((np.zeros((1,2)),replay.shares[:-1]))
    previous_closes = np.vstack((tape.closes[:1],tape.closes[:-1]))
    overnight = ((tape.opens-previous_closes)*previous_shares).sum(axis=1)
    intraday = ((tape.closes-tape.opens)*replay.shares).sum(axis=1)
    costs = replay.commission+replay.slippage
    change = replay.nav-np.r_[capital,replay.nav[:-1]]
    residual = change-overnight-intraday+costs
    np.testing.assert_allclose(residual,0.,atol=1e-7,rtol=0)
    return overnight,intraday,costs,change,residual


def overnight_attribution(tape,plans):
    immediate = simulate(tape,plans)
    equal = simulate(tape,with_initial(tape,0,"annual_50"))
    old,new,costs,changes,residual = decomposed_pnl(tape,immediate)
    base_old,base_new,base_cost,base_changes,base_residual = decomposed_pnl(tape,equal)
    events = sorted(plans)
    days = np.arange(len(tape.dates))
    previous_phase = np.searchsorted(events,days,side="left")
    current_phase = np.searchsorted(events,days,side="right")
    daily = pd.DataFrame(dict(date=tape.dates,old_phase=previous_phase,new_phase=current_phase,
        strategy_old_holdings_overnight=old,strategy_new_holdings_intraday=new,strategy_cost=costs,
        reference_old_holdings_overnight=base_old,reference_new_holdings_intraday=base_new,
        reference_cost=base_cost,strategy_daily_pnl=changes,reference_daily_pnl=base_changes,
        strategy_residual=residual,reference_residual=base_residual))
    entries = []
    for i in range(len(events)+1):
        before = previous_phase==i
        after = current_phase==i
        each = dict(phase=i,start=tape.dates[days[after][0]],end=tape.dates[days[after][-1]],
            old_overnight=float(old[before].sum()),new_intraday=float(new[after].sum()),new_cost=float(costs[after].sum()),
            benchmark_overnight=float(base_old[before].sum()),benchmark_intraday=float(base_new[after].sum()),
            benchmark_cost=float(base_cost[after].sum()),prior_boundary_phase_pnl=float(changes[after].sum()),
            prior_boundary_excess=float((changes-base_changes)[after].sum()))
        each["reassigned_pnl"] = each["old_overnight"]+each["new_intraday"]-each["new_cost"]
        each["reassigned_excess"] = each["reassigned_pnl"]-(each["benchmark_overnight"]+
            each["benchmark_intraday"]-each["benchmark_cost"])
        each["pnl_change_from_prior"] = each["reassigned_pnl"]-each["prior_boundary_phase_pnl"]
        each["share_of_net_excess_split"] = each["reassigned_excess"]/(immediate.nav[-1]-equal.nav[-1])
        each["share_of_net_excess_prior"] = each["prior_boundary_excess"]/(immediate.nav[-1]-equal.nav[-1])
        entries.append(each)
    summary = pd.DataFrame(entries)
    np.testing.assert_allclose(summary.reassigned_pnl.sum(),immediate.nav[-1]-CAPITAL,atol=ATOL,rtol=RTOL)
    np.testing.assert_allclose(summary.reassigned_excess.sum(),immediate.nav[-1]-equal.nav[-1],atol=ATOL,rtol=RTOL)
    return summary,daily


def frozen_paths(ideal,plans,manifest):
    _, baseline = frozen_test(ideal,plans,manifest)
    additional = {}
    for name,targets in plans.items():
        old = run(ideal,targets)[0]
        new = simulate(ideal,targets)
        np.testing.assert_allclose(new.nav,old.nav,rtol=RTOL,atol=1e-7)
        additional[name] = dict(**baseline[name],additional_max_nav_error=float(abs(new.nav-old.nav.to_numpy()).max()),
                               additional_cagr=(new.nav[-1]/100000)**(252/len(new.nav))-1,
                               additional_ending_nav=float(new.nav[-1]))
    return dict(strategy=manifest["strategy_version"],cutoff=manifest["data_cutoff_Asia_Shanghai"],results=additional,
                atol_nav=1e-7,rtol_nav=RTOL)


def compare_frames(old,new):
    if old.shape!=new.shape or old.columns.tolist()!=new.columns.tolist():
        return False,np.nan
    maximum = 0.
    for key in old:
        a,b = old[key],new[key]
        if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
            af,bf = a.to_numpy(float),b.to_numpy(float)
            if not np.allclose(af,bf,atol=ATOL,rtol=RTOL,equal_nan=True):
                return False,np.nan
            valid = np.isfinite(af)&np.isfinite(bf)
            if valid.any():
                maximum = max(maximum,abs(af[valid]-bf[valid]).max())
        elif not a.fillna("<missing>").equals(b.fillna("<missing>")):
            return False,np.nan
    return True,maximum


def recheck(original,rerun,rounding,overnight,realistic):
    checked = []

    def check(label,expected,computed,tolerance=ATOL,detail="independent calculation"):
        numeric = isinstance(expected,(int,float,np.number))
        ok = bool(np.isclose(expected,computed,atol=tolerance,rtol=RTOL)) if numeric else expected==computed
        checked.append(dict(check=label,expected=expected,computed=computed,
            abs_error=abs(computed-expected) if numeric else np.nan,atol=tolerance,rtol=RTOL,passed=ok,detail=detail))

    tables = ("long_period_performance.csv","signal_basis_comparison.csv","rolling_excess_returns.csv",
              "rolling_excess_summary.csv","initial_entry_results.csv","initial_entry_summary.csv",
              "staged_execution_results.csv","execution_order_statistics.csv","execution_path_error.csv",
              "signal_error_stress.csv","holding_stage_contribution.csv","representative_daily_ledgers.csv.gz",
              "historical_paths.csv.gz")
    for filename in tables:
        before,after = (pd.read_csv(folder/filename) for folder in (original,rerun))
        passed,maximum = compare_frames(before,after)
        checked.append(dict(check=filename,expected=len(before),computed=len(after),abs_error=maximum,
                            atol=ATOL,rtol=RTOL,passed=passed,detail="independent output-directory replay"))
    for key,expected in json.loads((original/"frozen_validation.json").read_text("utf-8"))["results"].items():
        actual=json.loads((rerun/"frozen_validation.json").read_text("utf-8"))["results"][key]
        for metric in ("ending_nav","execution_days","mdd","cagr","max_nav_delta"):
            check(f"frozen_{key}_{metric}",expected[metric],actual[metric],detail="original frozen daily replay")

    orig = pd.read_csv(original/"initial_entry_results.csv")
    eligible = orig[orig.month & orig.complete & orig.horizon.eq(250)]
    check("complete_month_250",83,eligible.origin.nunique(),0)
    check("A_month_250_wait_censored",46,int(eligible.loc[eligible.scheme.eq("A"),"wait_censored"].sum()),0)
    continuous = realistic.query("method == 'ideal' and complete and horizon == 250")
    combined = eligible[["scheme","origin","return_total"]].merge(
        continuous.assign(origin=continuous.origin.dt.strftime("%Y-%m-%d"))[["scheme","origin","return_total"]],
        on=["scheme","origin"],suffixes=("_old","_new"),validate="one_to_one")
    check("all ideal 250-day rows joined",len(eligible),len(combined),0)
    for scheme in "ABCDEF":
        x=combined[combined.scheme.eq(scheme)]
        check(f"median_month250_{scheme}",x.return_total_old.median(),x.return_total_new.median())
    positions = pd.read_csv(original/"rolling_excess_returns.csv")
    windows = positions.query("return_basis == 'etf_frozen' and strategy == 'rotation_75' and benchmark == 'annual_50' and method == 'nonoverlap' and initialization == 'continuous'")
    for horizon,expected in zip((1,3,5,7),(7,2,1,1)):
        check(f"frozen_no_overlap_{horizon}yr",expected,int(windows.years.eq(horizon).sum()),0)
    phase=pd.read_csv(original/"holding_stage_contribution.csv")
    idx=phase.excess_gain.idxmax()
    check("key_phase_original_net_excess_share",phase.loc[idx,"share_of_net_excess"],
          overnight.loc[idx,"share_of_net_excess_prior"])
    check("key_phase_rounded_report",.5760,overnight.loc[idx,"share_of_net_excess_prior"],5e-5)

    old=pd.read_csv(original/"staged_execution_results.csv")
    old=old[old.environment.eq("integer")]
    keys=["capital","minimum","commission_bp","policy"]
    a=old.rename(columns={"days":"duration"}).merge(rounding[rounding.method.eq("down")],
        on=[*keys,"duration"],suffixes=("_old","_new"),validate="one_to_one")
    check("old_rounding_grid_matched",len(old),len(a),0)
    for f,g in [("orders","legs"),("zero_orders","zero_steps"),("cagr","cagr"),("mdd","mdd"),
                ("commission","commission"),("slippage","slippage"),("avg_path_error","mean_path_error"),
                ("max_terminal_error","max_terminal_error"),("average_cash","idle_cash")]:
        before=a[f+"_old" if f==g else f]
        after=a[g+"_new" if f==g else g]
        check(f"down_grid_max_abs_difference_{f}",0.,float(abs(before-after).max()),ATOL)
    for length,commission,legs,zero in ((1,40,8,0),(60,270,54,188)):
        record=rounding.query("method == 'down' and capital == 1000 and minimum == 5 and policy == 'replace' and duration == @length").iloc[0]
        for metric,expected in zip(("commission","legs","zero_steps"),(commission,legs,zero)):
            check(f"small_1000_min5_{length}d_{metric}",expected,record[metric])
    return pd.DataFrame(checked)
