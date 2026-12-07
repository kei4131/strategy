"""B3 uses reviewed paths, computes matched robustness and publishes aggregate results."""
import argparse
from importlib.metadata import version
import json
from pathlib import Path as FilePath

import numpy as np
import pandas as pd

from stage6.portfolio_marginal import protocol as b2
from stage6.portfolio_marginal.engine import ideal_book
from . import protocol as p
from .evidence import feasibility, execution, real_portfolio
from .paths import Inputs, ROOT, PUB, make_path, require_pair, endpoint_digest, digest
from .presentation import tables as evidence_tables, figure
from .statistics import concentration, drawdowns, sample, signed_risk, slice_positions, rolling_positions, positive_rate
from .scenarios import pressures, duration_loss, historic_states, correlations, shock


def write(root,name,rows):
    frame=rows if isinstance(rows,pd.DataFrame) else pd.DataFrame(rows)
    options={"compression":{"method":"gzip","mtime":0,"compresslevel":3}} if name.endswith(".gz") else {}
    frame.to_csv(root/name,index=False,encoding="utf-8-sig",lineterminator="\n",**options)


def registered_weights():
    trials,_=b2.design()
    weights={t.id:dict(zip(b2.ASSETS,t.weights,strict=True)) for t in trials}
    weights.update({k:dict(zip(("C","D","G","B"),v,strict=True)) for k,v in b2.REPLAY_IDS.items()})
    weights.update({"REF_GOV_WEALTH":{"B":1.},"REF_L4_B":{"B":1.}})
    return weights


def audit_pairs(cases):
    accepted=[]
    details=[]
    for a,b,kind in p.comparisons():
        try:
            require_pair(cases[a],cases[b])
            status="accepted"
            accepted.append((a,b,kind))
        except ValueError as error:
            status=str(error)
        q=cases[a]
        details.append(dict(candidate=a,baseline=b,kind=kind,intervals=len(q.nav),
            eligible=int(q.risk.sum()),signature=repr(q.signature),initial_capital=q.initial,
            exact_endpoint_mask_sha=endpoint_digest(q),baseline_endpoint_mask_sha=endpoint_digest(cases[b]),
            status=status))
    return accepted,details


def indicator_audit(source,cases,weights):
    rows=[]
    episodes=[]
    for id_,q in cases.items():
        summary,parts,mean=sample(q,np.arange(len(q.nav)),rich=True,calendar=source.calendar)
        stat=concentration(q.values,q.nav,list(weights[id_].values()),np.array(list(parts.values())))
        old=source.performance.loc[id_]
        np.testing.assert_allclose([stat["mean_hhi"],stat["mean_effective"],summary["mdd"]],
                                    [old.hhi,old.effective,old.mdd],atol=1e-11,rtol=0)
        rows.append(dict(id=id_,initial_basis="waiting_cash_separate_assigned_budget" if q.signature[0]=="L4_full"
           else "target_asset_weights",b2_hhi=old.hhi,b2_effective=old.effective,b2_deep_days=old.underwater_days,
           **(summary | stat)))
        dd,ep=drawdowns(np.r_[q.initial,q.nav],q.dates.insert(0,q.dates[0]),source.calendar)
        episodes.extend(dict(id=id_,**x) for x in ep)
    check=source.tracked(PUB+"independent_checks.csv")
    counts={"published_csv_rows":len(check),"archived_reuse":int(check.check.str.startswith("5.4.2:").sum()),
            "independent_nav":int(check.check.str.endswith("_nav").sum()),
            "other_sleeve_arithmetic":int(check.check.str.startswith("R3=").sum()),
            "risk_indicators":int(check.check.str.endswith(("_mdd","_vol")).sum()),
            "other_consistency":int(check.check.str.startswith("fixed_weight").sum())}
    if sum(v for k,v in counts.items() if k!="published_csv_rows")!=counts["published_csv_rows"]:
        raise ValueError("B2 checks do not reconcile")
    return rows,episodes,counts


def compare(a,b):
    return {f"delta_{key}":a[key]-b[key] for key in ("cumulative","cagr","vol","mdd","risk_hhi")}


def fixed_periods(cases, pairs, calendar):
    rows=[]
    allocations=[]
    fixed=list(p.PERIODS)
    years=[(str(y),f"{y}-01-01",f"{y}-12-31") for y in range(2019,2027)]
    factors={}
    for label,begin,end in fixed+years:
        for a,b,kind in pairs:
            x,y=cases[a],cases[b]
            window=slice_positions(x.dates,begin,end)
            if len(window)<2:
                continue
            for q in (x,y):
                key=(q.id,label)
                if key not in factors:
                    s,risk,mean=sample(q,window,rich=True,calendar=calendar)
                    factors[key]=s
                    if (label,begin,end) in fixed:
                        for name,value in risk.items():
                            allocations.append(dict(period=label,id=q.id,asset=name,risk_share=value,
                                mean_weight=mean.get(name),pnl=q.pnl[name].iloc[window].sum(),
                                start=s["start"],end=s["end"]))
            s,t=factors[(a,label)],factors[(b,label)]
            expected=calendar[(calendar>=begin)&(calendar<=end)]
            full=(label.isdigit() and pd.Timestamp(end)<=pd.Timestamp(p.CUTOFF) and
                  len(expected)>0 and x.dates[window[0]]<=expected[0] and x.dates[window[-1]]>=expected[-1]
                  and window[0]>0)
            rows.append(dict(candidate=a,baseline=b,kind=kind,period=label,
                period_type="calendar_year" if label.isdigit() else "fixed_phase",full_year=full,
                method="carry_existing",start=s["start"],end=s["end"],risk_n=s["risk_intervals"],
                cagr=s["cagr"],base_cagr=t["cagr"],vol=s["vol"],base_vol=t["vol"],mdd=s["mdd"],base_mdd=t["mdd"],
                candidate_risk_hhi=s["risk_hhi"],baseline_risk_hhi=t["risk_hhi"],**compare(s,t)))
    return rows,allocations


def reinitialize(data,cases,weights):
    panels={"domestic":data.source.panel(),"gold_label":data.source.panel(True)}
    rows=[]
    for id_ in p.REINIT:
        q=cases[id_+"_M1"]
        levels=panels[q.signature[0]]
        for name,first,last in p.PERIODS[1:]:
            hits=slice_positions(q.dates,first,last)
            if not len(hits) or hits[0]==0:
                raise ValueError("No prior valuation anchor for reinitialization")
            lo,hi=hits[0]-1,hits[-1]+1
            use=levels.iloc[lo:hi]
            book,values,pnl=ideal_book(use,[weights[q.id][k] for k in use],"M1")
            f=pd.DataFrame(dict(date=book.index,interval_start=book.index.to_series().shift(),nav=book.nav))
            f=f.join(values.add_prefix("value_")).join(pnl.add_prefix("pnl_")).reset_index(drop=True)
            re=make_path(q.id,f,q.signature[1],q.signature[0],"M1",data.calendar)
            s=sample(re,np.arange(1,len(re.nav)))
            t=sample(q,hits)
            np.testing.assert_equal([s["start"],s["end"]],[t["start"],t["end"]])
            rows.append(dict(id=q.id,period=name,start=s["start"],end=s["end"],method="reinitialized_once",
                             reinit_cagr=s["cagr"],carry_cagr=t["cagr"],reinit_mdd=s["mdd"],carry_mdd=t["mdd"],
                             **compare(s,t)))
    return rows


def rolling(cases,pairs):
    records=[]
    cache={}
    for a,b,kind in pairs:
        if kind=="gold_week":
            continue
        for n in p.WINDOWS:
            for lo,hi in rolling_positions(cases[a].risk,n):
                for k in (a,b):
                    if (k,lo,hi) not in cache:
                        cache[k,lo,hi]=sample(cases[k],np.arange(lo,hi+1))
                s,t=cache[a,lo,hi],cache[b,lo,hi]
                records.append(dict(candidate=a,baseline=b,kind=kind,window=n,start=s["start"],end=s["end"],**compare(s,t)))
    result=pd.DataFrame(records)
    out=[]
    for (a,b,k,n),f in result.groupby(["candidate","baseline","kind","window"]):
        g=f.delta_cagr
        lo,hi=f.loc[g.idxmin()],f.loc[g.idxmax()]
        triple=((g>1e-12)&f.delta_vol.lt(-1e-12)&f.delta_mdd.gt(1e-12)).mean()
        out.append(dict(candidate=a,baseline=b,kind=k,window=n,n=len(f),return_wins=positive_rate(g),
            vol_improves=positive_rate(f.delta_vol,negative=True),mdd_improves=positive_rate(f.delta_mdd),
            risk_hhi_improves=positive_rate(f.delta_risk_hhi,negative=True),joint_improves=triple,
            cagr_p10=g.quantile(.1),cagr_p50=g.median(),cagr_p90=g.quantile(.9),
            worst_cagr=g.min(),worst_start=lo.start,worst_end=lo.end,
            best_cagr=g.max(),best_start=hi.start,best_end=hi.end))
    return result,pd.DataFrame(out)


def rotation_analysis(source,cases):
    t=source.tracked(PUB+"rotation_events.csv",parse_dates=["date"])
    dates=list(t.date)
    total=[]
    phases=[]
    baselines={"R2":"R2_EQ","R3":"R1","R4":"R4_EQ"}
    comparisons=[(a,b) for a,b in baselines.items()]+[(a,b) for a,b,_ in p.comparisons()
                 if a in baselines and b.startswith(a+"_")]
    for a,b in dict.fromkeys(comparisons):
        x,y=cases[a],cases[b]
        require_pair(x,y)
        pos=x.dates.get_loc(dates[0])
        for name,lo in (("full",0),("rebased_after_common_close",pos+1)):
            s=sample(x,np.arange(lo,len(x.nav)))
            q=sample(y,np.arange(lo,len(y.nav)))
            total.append(dict(candidate=a,baseline=b,method=name,start=s["start"],end=s["end"],
                candidate_cagr=s["cagr"],base_cagr=q["cagr"],candidate_mdd=s["mdd"],base_mdd=q["mdd"],**compare(s,q)))
        log=np.log(x.nav/y.nav)
        delta=np.diff(np.r_[0.,log])
        bounds=[0,*x.dates.get_indexer(dates),len(delta)]
        values=[float(delta[i:j].sum()) for i,j in zip(bounds[:-1],bounds[1:],strict=True)]
        full=sum(values)
        absden=sum(abs(z) for z in values)
        np.testing.assert_allclose(full,log[-1],atol=1e-14,rtol=0)
        for i,(k,j) in enumerate(zip(bounds[:-1],bounds[1:],strict=True)):
            v=values[i]
            phases.append(dict(candidate=a,baseline=b,phase=i,start=x.dates[k],end=x.dates[j-1],
                log_relative_contribution=v,direction="positive" if v>0 else "negative",
                share_of_net=v/full if full else np.nan,share_of_abs=abs(v)/absden if absden else np.nan,
                full_log_relative=full,omitting_phase_log_relative=full-v,
                interpretation="attribution_only_nontradable"))
    return total,phases


def gold_concentration(attribution):
    z=pd.DataFrame(attribution)
    gold=z.loc[z.id.str.contains(r"gold_.*_AU_")&z.asset.eq("A")].copy()
    gold["full_pnl"]=gold.groupby("id").pnl.transform("sum")
    gold["direction"]=np.where(gold.pnl>0,"positive",np.where(gold.pnl<0,"negative","zero"))
    gold["max_contribution_period"]=gold.pnl.eq(gold.groupby("id").pnl.transform("max"))
    gold["share_of_net"]=gold.pnl/gold.full_pnl.replace(0,np.nan)
    gold["pnl_omitting_period"]=gold.full_pnl-gold.pnl
    gold["omission_scope"]="attribution only, no stitched history or CAGR"
    return gold


def independent(cases,checks,pressure,phases,feas,indicators,calendar,rotation_prior):
    entries=[]
    def compare_values(label,a,b,tol=1e-10):
        error=float(abs(a-b))
        if error>tol or not np.isfinite(error):
            raise ValueError(f"Independent check failed: {label}: {error}")
        entries.append(dict(check=label,max_abs_difference=error,tolerance=tol))
    q=cases["Q1_B50_M1"]
    lo,hi=650,901
    independent_return=q.nav[hi]/q.nav[lo-1]-1
    compare_values("252_session_bond_return_from_endpoints",sample(q,np.arange(lo,hi+1))["cumulative"],independent_return)
    c=cases["Q1_C50_M1"]
    s0,s1=sample(q,np.arange(len(q.nav))),sample(c,np.arange(len(c.nav)))
    manual=(q.nav[-1]/q.initial)**(365.25/(q.dates[-1]-q.dates[0]).days)-(c.nav[-1]/c.initial)**(
        365.25/(c.dates[-1]-c.dates[0]).days)
    compare_values("Q1_B50_cash_delta_independent_CAGR",s0["cagr"]-s1["cagr"],manual)
    row=pressure.query("scenario=='P4' and id=='Q1_B50_M1' and weights_at=='target'").iloc[0]
    compare_values("Q1_P4_manual_weighted_shock",row.return_shock,(-.30-.08)/2)
    compare_values("hypothetical_5_duration_100bp",duration_loss(5,100),-.05)
    g=cases["gold_label_GQ1_B10_AU_M1"]
    compare_values("gold_M1_total_PnL_equals_change_in_gold_value",g.pnl.A.sum(),g.values.A.iloc[-1]-10000,1e-7)
    r=cases["R2"]
    matched=cases["R2_EQ"]
    rows=pd.DataFrame(phases).query("candidate=='R2' and baseline=='R2_EQ'")
    compare_values("R2_log_phase_adds_to_terminal_log_relative",rows.log_relative_contribution.sum(),np.log(r.nav[-1]/matched.nav[-1]))
    for q in rotation_prior.itertuples():
        if q.id=="R2":
            value=rows.loc[rows.phase.eq(q.period),"log_relative_contribution"].item()
            compare_values(f"B2_R2_phase_{q.period}",value,q.log_relative_change)
    a=next(s for s in indicators if s["id"]=="Q1_B50_M1")
    compare_values("annual_mean_hhi_matches_B2",a["mean_hhi"],a["b2_hhi"])
    dates=pd.date_range("2020-01-01",periods=8)
    values=[100,85,100,99,98,97,96,100]
    m,_=drawdowns(values,dates,dates)
    compare_values("manual_deepest_water_period",m["deep_days"],2)
    compare_values("manual_longest_water_period",m["longest_underwater_days"],5)
    w=list(rolling_positions(np.ones(55,dtype=bool),10,step=21))
    compare_values("manual_rolling_window_count",len(w),3)
    compare_values("manual_rolling_last_endpoint",w[-1][1],52)
    t=feas.query("scenario_id=='S-core-30000-T3-etf-min_error'")
    compare_values("6.3.3_B_30000_capacity_reference",t.l1_error.item(),.0318,5e-5)
    entries.append(dict(check="B2_CSV_rows_18_and_5_archive",max_abs_difference=abs(checks["published_csv_rows"]-18)+abs(
        checks["archived_reuse"]-5),tolerance=0))
    if entries[-1]["max_abs_difference"]:
        raise ValueError("Incorrect B2 independent check count")
    return entries


def run(cache,b1,b2_private,public,private):
    for dest in (public,private):
        if dest.resolve()==ROOT or ROOT in dest.resolve().parents:
            raise ValueError("Run into fresh output folders outside the repository")
        dest.mkdir(parents=True,exist_ok=True)
        if any(dest.iterdir()):
            raise ValueError("Output directory is not empty")
    d=Inputs(cache,b1,b2_private)
    cases=d.load(p.ids())
    w=registered_weights()
    pairs,pair_rows=audit_pairs(cases)
    corrected,episodes,counts=indicator_audit(d,cases,w)
    fixed,attribution=fixed_periods(cases,pairs,d.calendar)
    reinit=reinitialize(d,cases,w)
    windows,rolling_summary=rolling(cases,pairs)
    bond=pressures(cases,w)
    duration=[dict(duration_years=n,yield_shock_bps=b,price_change=duration_loss(n,b),evidence="artificial")
              for n in p.DURATIONS for b in p.RATE_SHOCK_BPS]
    states,examples=historic_states(d,cases)
    corr=correlations(d,cases)
    corr_summary=(corr.groupby(["asset_a","asset_b","window"]).agg(n=("correlation","count"),
          min_corr=("correlation","min"),median_corr=("correlation","median"),max_corr=("correlation","max"),
          corr_p10=("correlation",lambda x:x.quantile(.1)),corr_p90=("correlation",lambda x:x.quantile(.9)),
          positive_fraction=("correlation",positive_rate),stress_median=("stress_correlation","median"),
          stress_window_n=("stress_correlation","count"),median_rel_vol=("relative_vol","median")).reset_index())
    rot,phases=rotation_analysis(d,cases)
    prov=d.tracked(PUB+"rotation_phases.csv")
    feas,tools=feasibility(d)
    delay,errors=execution(d)
    real,flow,fault=real_portfolio(d)
    extremes_src="project/results_stage5/portfolio_stress/historical/events.csv"
    extremes=d.tracked(extremes_src).query("scope=='etf_main'").assign(source=extremes_src)
    overseas=d.tracked(PUB+"overseas_description.csv").assign(study_use="reused_descriptive")
    checks=independent(cases,counts,bond,phases,feas,corrected,d.calendar,prov)
    function_map,cards=evidence_tables()
    known=set(cases)|{"overseas_reuse.csv","paused_branches.csv"}
    assert all(key in known for row in cards.traceable_examples for key in row.split(","))
    tables=[
        ("pair_audit.csv",pair_rows),("corrected_indicators.csv",corrected),("fixed_periods.csv",fixed),
        ("period_attribution.csv",attribution),("reinitialized_periods.csv",reinit),("rolling_summary.csv",rolling_summary),
        ("market_states.csv",states),("joint_down_examples.csv",examples),("correlation_summary.csv",corr_summary),
        ("historical_stress_examples.csv",extremes),("artificial_pressure.csv",bond),("duration_sensitivity.csv",duration),
        ("gold_concentration.csv",gold_concentration(attribution)),("rotation_common_entry.csv",rot),
        ("rotation_phases.csv",phases),("capital_feasibility.csv",feas),("tool_constraints.csv",tools),
        ("execution_reuse.csv",delay),("signal_error_reuse.csv",errors),("real_portfolio_execution.csv",real),
        ("funding_reuse.csv",flow),("fault_reuse.csv",fault),("overseas_reuse.csv",overseas),
        ("independent_checks.csv",checks),("b2_independent_count_correction.csv",[counts]),
        ("asset_function_evidence.csv",function_map),("candidate_library.csv",cards),
        ("paused_branches.csv",[dict(branch=k,reason=v) for k,v in p.PAUSED.items()]),
    ]
    for name,rows in tables:
        write(public,name,rows)
    figure(rolling_summary,bond,rot,public)
    for name,rows in [("window_details.csv.gz",windows),("rolling_correlations.csv.gz",corr),
                      ("underwater_episodes.csv.gz",episodes)]:
        write(private,name,rows)
    (public/"manifest.json").write_text(json.dumps(dict(review=p.BASE,cutoff=p.CUTOFF,frozen_count=d.freeze_count,
        selected=len(cases),unique_reused=len({d.aliases.get(k,k) for k in cases}),pairs=len(pairs),windows=len(windows),
        pre_registered=p.estimated(),checks=len(checks),
        versions={k:version(k) for k in ("pandas","numpy","matplotlib")},inputs=d.hashes,
        code={f.name:digest(f) for f in sorted(FilePath(__file__).parent.glob("*.py"))},
        public_outputs={f.name:digest(f) for f in sorted(public.iterdir()) if f.suffix in {".csv",".png"}},
        private_outputs={f.name:digest(f) for f in sorted(private.iterdir())}),ensure_ascii=False,indent=2)+"\n",
        encoding="utf8")
    print(f"Verified protected files: {d.freeze_count}; IDs: {len(cases)}; accepted pairs: {len(pairs)}; "
          f"valid rolling windows: {len(windows)}; independent checks: {len(checks)}")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    for k in ("cache","b1","b2","public","private"):
        cli.add_argument("--"+k,type=FilePath,required=True)
    a=cli.parse_args()
    run(a.cache,a.b1,a.b2,a.public,a.private)
