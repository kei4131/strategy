"""Execute the preregistered 5.4.3 portfolio risk diagnostics."""
import argparse
import json
from importlib.metadata import version
from pathlib import Path
import platform
from time import perf_counter

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.portfolio_base.engine import ALLOCATIONS
from .phases import actual_exposures, drawdown_attribution, stages, style_diagnostic
from .pnl import (MODULE, REVIEW, SCOPES, asset_returns, digest,
                  load, module_returns, reconcile, scoped)
from .stats import (ASSET_PAIRS, MODULE_PAIRS, actual_covariance, conditions, correlations,
                    equirisk, merged_bond, rolling_covariance, static_covariance, summarize_returns)

PREREG="715ae0bdb0142adcd1fd07e27170ba7d97ea750b"
CSV_GZ={"correlation_rolling","risk_rolling","pnl_daily","pnl_execution_clock_by_module","point_in_time_scalers",
        "asset_returns","conditional_risk"}

def save(out,name,data):
    path=out/(name+(".csv.gz" if name in CSV_GZ else ".csv"))
    opts={"compression":{"method":"gzip","mtime":0}} if name in CSV_GZ else {}
    data.to_csv(path,index=False,encoding="utf-8-sig",lineterminator="\n",**opts)

def write_json(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8",newline="\n")

def tables(frames):
    return pd.concat(frames,ignore_index=True) if frames else pd.DataFrame()

def retain(result,days):
    return {k:result[k].loc[days] for k in ("r","bottom","module","exposures")}

def matching_etf_theory(left,right):
    a,b=left.index,right.index
    prev_a=pd.Series(a,index=a).shift()
    prev_b=pd.Series(b,index=b).shift()
    shared=a.intersection(b)
    prev_match=prev_a.loc[shared].eq(prev_b.loc[shared])
    complete=left.loc[shared].notna().all(axis=1)&right.loc[shared].notna().all(axis=1)
    return pd.DataFrame({"prev_etf":prev_a.loc[shared],"prev_theory":prev_b.loc[shared],
          "same_prior_session":prev_match,"complete_assets_both":complete,
          "analysis_included":prev_match&complete},index=shared)

def static_rows(r,obs,modules,group,scope):
    rot,red,bond=ALLOCATIONS[group]
    asset=obs.assign(cash=0.)
    base=asset.dropna().index
    mr=modules.loc[base]
    ar=asset.loc[base]
    exposures=r["exposures"].mean()
    module_est=r["weights"].mean()
    holding=pd.Series({"growth":exposures.growth_weight,"dividend":exposures.dividend_weight,
               "bond":exposures.bond_weight,"cash":exposures.cash_weight+exposures.receivable_weight})
    definitions=[("asset","nominal",ar,pd.Series(dict(growth=0.,dividend=red,bond=bond,cash=rot))),
                 ("asset","actual_mean",ar,holding),
                 ("module","nominal",mr,pd.Series(dict(zip(MODULE,(rot,red,bond),strict=True)))),
                 ("module","actual_mean",mr,module_est)]
    frames=[]
    for level,kind,series,w in definitions:
        if abs(w.sum()-1)>1e-9:
            raise AssertionError("Static inputs should include all capital")
        frames.append(static_covariance(series,w).assign(level=level,assumed_weight=kind,scope=scope,group=group))
    return frames

def build_study(archive):
    lists={}
    def push(k,v):
        lists.setdefault(k,[]).append(v)
    def push_records(k,rows):
        push(k,pd.DataFrame.from_records(rows))
    assets={scope:asset_returns(archive,scope) for scope in SCOPES}
    matched=matching_etf_theory(assets["etf_main"]["strict"],assets["theory_main"]["strict"])
    match_days=matched.index[matched.analysis_included]
    push("paired_layer_dates",matched.rename_axis("date").reset_index())
    for scope in SCOPES:
        market=assets[scope]
        observed=market["strict"]
        module=module_returns(archive,scope)
        sched=scoped(archive.schedule,scope)
        for kind,series,pairs in (("strict",observed,ASSET_PAIRS),("carry",market["carry"],ASSET_PAIRS),
                                   ("endpoint",market["endpoint"],ASSET_PAIRS),("module",module,MODULE_PAIRS)):
            rows,curves,summary=correlations(series,pairs,meta=dict(scope=scope,kind=kind))
            push_records("correlation_summary",rows)
            for curve in curves:
                push("correlation_rolling",curve)
            push_records("correlation_rolling_summary",summary)
            push("asset_returns",series.assign(scope=scope,kind=kind,
                 interval_sessions=market["endpoint_sessions"] if kind=="endpoint" else 1)
                 .rename_axis("date").reset_index())
        group_results={}
        for group in ALLOCATIONS:
            result=reconcile(archive,scope,group)
            group_results[group]=result
            meta=dict(scope=scope,group=group)
            r=result["r"]
            bottom=result["bottom"]
            merged=merged_bond(bottom)
            push("ledger_market_value_checks",result["marks"])
            push_records("ledger_residual_summary",[{**meta,"n":len(r),"residual_max_abs_rmb":result["engine_residual"],
                  "residual_mean_abs_share":bottom.residual.abs().mean(),
                  "residual_max_abs_share":bottom.residual.abs().max(),
                  "module_return_max_error":abs(r-result["module"].sum(axis=1)).max(),
                  "bottom_return_max_error":abs(r-bottom.sum(axis=1)).max()}])
            d=pd.concat({"bottom":bottom,"module":result["module"],"pnl":result["old"]+result["new"]},axis=1)
            d.columns=[a+"_"+b for a,b in d.columns]
            push("pnl_daily",d.assign(**meta,nav=result["nav"],prior_nav=result["prior"],r=r)
                    .rename_axis("date").reset_index())
            push("pnl_execution_clock_by_module",result["legs"].rename_axis(["clock","date"]).reset_index().assign(**meta))
            for table in static_rows(result,observed,module,group,scope):
                push("static_risk",table)
            for name,matrix in (("bottom_economic",merged),("bottom_detailed",bottom),("module",result["module"]),
                                 ("equity_exposure_style_diagnostic",style_diagnostic(archive,scope,result))):
                for slice_,days in (("full",r.index),("before_entry",r.index[r.index<sched.index[0]]),
                                    ("after_entry",r.index[r.index>sched.index[0]])):
                    calc=actual_covariance(matrix.loc[days],r.loc[days])
                    push("actual_risk",calc.assign(**meta,level=name,slice=slice_))
                if name in {"bottom_economic","module"}:
                    push("risk_rolling",rolling_covariance(matrix,r).assign(**meta,level=name))
            out,links,risks=conditions(observed,module,result,group,scope)
            push_records("conditional_returns",out)
            if group=="A":
                push_records("conditional_correlation",links)
            for risk in risks:
                push("conditional_risk",risk)
            stages_,risk_,corr_,expo_,key=stages(scope,group,result,group_results["A"],observed,sched)
            push_records("phase_results",stages_)
            for dframe in risk_:
                push("phase_risk",dframe)
            if group=="A":
                push_records("phase_correlation",corr_)
            push_records("exposure_waiting",expo_)
            push_records("drop_key_phase",[key])
            push_records("drawdown_pnl",drawdown_attribution(result,scope,group))
            if scope in {"etf_main","theory_main"}:
                label="matched_"+scope
                if group=="A":
                    for kind,source,pairs in (("asset",observed,ASSET_PAIRS),("module",module,MODULE_PAIRS)):
                        entries,_,_=correlations(source.loc[match_days],pairs,
                                      meta=dict(scope=label,kind=kind),rolling=False)
                        push_records("matched_correlation",entries)
                clip=retain(result,match_days)
                c,corr,rc=conditions(observed.loc[match_days],module,clip,group,label)
                push_records("matched_condition",c)
                if group=="A":
                    push_records("matched_condition_correlation",corr)
                for rf in rc:
                    push("matched_condition_risk",rf)
                push_records("matched_path_stats",[{**meta,"sample":label,"first":match_days[0],
                    "last":match_days[-1],**summarize_returns(clip["r"]),**actual_exposures(result,match_days)}])
                for name,matrix in (("bottom_economic",merged),("module",result["module"])):
                    push("matched_dynamic_risk",actual_covariance(matrix.loc[match_days],r.loc[match_days])
                              .assign(**meta,sample=label,level=name))
        paths=pd.DataFrame({k:v["r"] for k,v in group_results.items()})
        perf,scales=equirisk(paths)
        push("equal_risk",perf.assign(scope=scope))
        scaled=scales*paths
        for group in ALLOCATIONS:
            s=scales[group]
            push("point_in_time_scalers",pd.DataFrame(dict(date=s.index,scope=scope,group=group,
                known_through=pd.Series(s.index,index=s.index).shift(1), multiplier=s,increment_return=scaled[group],
                diagnostic_nav=(1+scaled[group]).cumprod(),original_return=paths[group])))
        print(scope,"valuation sessions",len(paths),"common valid asset returns",len(observed.dropna()))
    summary={k:tables(v) for k,v in lists.items()}
    a=summary["conditional_returns"]
    s=a[a.scope.isin(("same_period_511010","same_period_511520"))]
    c=summary["actual_risk"]
    c=c[c.scope.isin(s.scope.unique())&c.slice.eq("full")&c.level.eq("bottom_economic")]
    d=summary["drawdown_pnl"]
    d=d[d.scope.isin(s.scope.unique())]
    compare=archive.performance[archive.performance.scenario.isin(s.scope.unique())].set_index(["scenario","group"])
    for group in ALLOCATIONS:
        assert np.array_equal(summary["pnl_daily"].query("scope=='same_period_511010' and group==@group").date,
                              summary["pnl_daily"].query("scope=='same_period_511520' and group==@group").date)
    summary["bond_synchronized"]=s.merge(c[c.component.eq("bond")][["scope","group","relative"]],
         on=["scope","group"],validate="many_to_one").rename(columns={"relative":"bond_full_variance_share"})
    summary["bond_synchronized_drawdown"]=d.merge(compare.mdd.rename("parent_mdd"),
         left_on=["scope","group"],right_index=True,validate="many_to_one")
    return summary

def run(out,prereg):
    if prereg!=PREREG:
        raise ValueError("This release requires its verified preregistration commit")
    tick=perf_counter()
    archive=load()
    summary=build_study(archive)
    for k,t in sorted(summary.items()):
        save(out,k,t)
    write_json(out/"manifest.json",dict(version="5.4.3-v1",review_baseline=REVIEW,preregistration=PREREG,
        frozen_strategy="rotation-75-stage3-frozen-v1",data_cutoff="2026-12-04",scopes=SCOPES,
        windows=[60,120,252],point_in_time_window=120,drawdown_label=-.10,tail_quantile=.10,
        original_stage_542_output_sha256=archive.protected,
        data_and_config_sha256={f:digest(ROOT/f) for f in ("results_stage4/frozen_baseline.json",
            "results_stage5/portfolio_base/manifest.json","results_stage5/portfolio_data/market/511010_cash_actions.csv",
            "results_stage5/portfolio_data/market/511520_cash_actions.csv")},
        python=platform.python_version(),dependencies={k:version(k) for k in ("pandas","numpy","scipy","matplotlib")},
        output_sha256={f.name:digest(f) for f in sorted(out.iterdir())},
        output_rows={k:len(v) for k,v in summary.items()}))
    print(f"5.4.3 exported {len(summary)} validated tables in {perf_counter()-tick:.1f}s")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--preregistration",required=True)
    a=p.parse_args()
    if a.out.exists() and any(a.out.iterdir()):
        p.error("Use an empty output directory")
    a.out.mkdir(parents=True,exist_ok=True)
    run(a.out,a.preregistration)

if __name__=="__main__":
    main()
