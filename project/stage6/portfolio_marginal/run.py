"""Execute the preregistered B2 families and publish aggregate evidence only."""
import argparse
from dataclasses import asdict
import importlib.metadata as packages
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from stage6.asset_research_b2.quality_b21 import nav_returns

from . import protocol as pr
from .charts import chart
from .data import Data, ROOT, PB, FROZEN, FROZEN_BOOK, digest
from .engine import (ideal_book, returns_path, eligible_intervals, metrics, fixed_covariance)
from .replay import replay


def write(frame,path):
    opts={"compression":{"method":"gzip","mtime":0,"compresslevel":3}} if path.suffix==".gz" else {}
    frame.to_csv(path,index=False,encoding="utf-8-sig",lineterminator="\n",**opts)


class Results:
    def __init__(self):
        self.statistics={}
        self.annual=[]
        self.risk=[]
        self.paths={}
        self.aliases=[]

    def add(self,id_,family,panel,mode,frequency,calendar,parts, *, first_execution=False):
        book, values, pnl=parts[:3]
        valid=eligible_intervals(book.index,calendar,frequency)
        if first_execution:
            valid[0]=True  # opening to closing of initial funded day
        s,y,r=metrics(book,values,pnl,valid,frequency,calendar)
        s["positions"]=int(values.drop(columns=["C"],errors="ignore").gt(1e-7).any().sum())
        self.statistics[id_]=dict(id=id_,family=family,panel=panel,mechanism=mode,**s)
        self.annual.extend(dict(id=id_,**row) for row in y)
        self.risk.extend(dict(id=id_,**row) for row in r)
        self.paths[id_]=(book,values,pnl)

    def alias(self, id_, effective, layer):
        self.aliases.append(dict(id=id_,effective_id=effective,layer=layer))
        if id_!=effective:
            self.statistics[id_]=dict(self.statistics[effective],id=id_)


def references(d,out):
    for k,s in ((k,pr.L1[k]) for k in pr.ASSETS[:-1]):
        level=d.points(s).dropna()
        f=level.to_frame(k)
        out.add("REF_"+s,"reference","L1_full","M1","daily",d.calendar,ideal_book(f,[1.],"M1"))
    for k,s in pr.L3.items():
        level=d.points(s).dropna()
        raw=d.tracked("project/results_stage6/multi_asset_data/action_details.csv",
                      parse_dates=["date"]).query("series == @s").set_index("date")
        rr=nav_returns(level,raw.cash.astype(float),raw.split.astype(float))
        wealth=(1+rr.reindex(level.index).fillna(0)).cumprod()
        # At verified exchange halts the consecutive observed endpoint compounds the
        # full economic move. Risk metrics only use actually adjacent CN sessions.
        out.add("REF_"+s,"reference","L3_economic_full","M1","daily",d.calendar,
                ideal_book(wealth.to_frame(k),[1.],"M1"))
    for k,s in pr.CONDITIONAL.items():
        values=returns_path(d.increments(s)) if s.startswith("NAV_") else d.points(s).dropna()
        c=d.us_calendar if s.startswith("SP500") else d.calendar
        out.add("REF_"+k,"reference_conditional","L2_conditional" if s.startswith("NAV_") else
                "L1_price_"+d.metadata.at[s,"currency"],"M1","daily",c,ideal_book(values.to_frame(k),[1.],"M1"))


def overseas(d,private):
    records=[]
    for mode in ("date_label","lagged_prior_us_session","weekly_common_observation_clock"):
        f=pd.read_csv(d.private/(mode+".csv"),parse_dates=["date","us_date","fx_date","close_utc",
                                                          "us_close_utc","fx_noon_utc"])
        total=len(f)
        # A foreign closing anchor enters the panel at most once, before calculating returns.
        labelled=f.dropna(subset=["us_date"])
        q=labelled.sort_values("close_utc").drop_duplicates("us_date",keep="first").copy()
        discarded=len(labelled)-len(q)
        fields=["date","us_date","fx_date","fx_noon_utc","close_utc","us_close_utc","cn_level","us_value","fx"]
        both=q[fields].add_suffix("_end").join(q[fields].shift().add_suffix("_start"))
        for key in ("date","us_date"):
            both[key+"_calendar_days"]=(both[key+"_end"]-both[key+"_start"]).dt.days
        both["unequal_calendar_days"]=both.date_calendar_days.ne(both.us_date_calendar_days)
        both["known_synchronous"]=False
        both["cn_return"]=both.cn_level_end/both.cn_level_start-1
        both["usd_return"]=both.us_value_end/both.us_value_start-1
        both["cny_price_return"]=(both.us_value_end*both.fx_end)/(both.us_value_start*both.fx_start)-1
        write(both.reset_index(drop=True),private/(mode+"_intervals.csv.gz"))
        for basis in ("usd_return","cny_price_return"):
            valid=both.dropna(subset=["cn_return",basis])
            records.append(dict(mode=mode,basis=basis,anchor_rows=total,duplicate_foreign_anchors=discarded,
                eligible=len(valid),missing_operand=len(both)-1-len(valid),
                unequal_calendar_spans=int(valid.unequal_calendar_days.sum()),known_synchronized=0,
                first_cn_start=valid.date_start.min(),last_cn_end=valid.date_end.max(),
                first_us_start=valid.us_date_start.min(),last_us_end=valid.us_date_end.max(),
                pearson=valid.cn_return.corr(valid[basis]),spearman=valid.cn_return.rank().corr(valid[basis].rank())))
    return records


def pairs(out):
    _, requested=pr.design()
    requested.extend((rid,c,"rotation_for_static_sleeve") for rid in ("R2","R3","R4")
                     for c in (rid+"_D75",rid+"_G75",rid+"_EQ"))
    requested.extend((rid,c,"allocation_comparison") for rid in ("R1","R2","R3","R4")
                     for c in ("R0","R1") if c!=rid)
    rows=[]
    for a,b,cause in requested:
        x,y=out.statistics[a],out.statistics[b]
        for f in ("start","end","n","risk_n","panel","frequency"):
            if x[f]!=y[f]:
                raise ValueError(f"Invalid pair {a}/{b}: {f}")
        cols=("cagr","vol","mdd","underwater_days","sharpe","risk_hhi","turnover",
              "commission","slippage","positions","trades","maintenance")
        rows.append(dict(candidate=a,baseline=b,reason=cause,panel=x["panel"],start=x["start"],end=x["end"],
                         **{"delta_"+k:x[k]-y[k] for k in cols},
                         delta_fees=x["commission"]+x["slippage"]-y["commission"]-y["slippage"]))
    return rows


def reconciliation(output,panels,legal):
    """Independent valuation, risk and shape checks without the simulation loop."""
    checks=[]
    def compare(name,x,y,tol):
        error=float(np.max(np.abs(np.asarray(x)-np.asarray(y))))
        if error>tol:
            raise ValueError(f"Independent check failed for {name}: {error}")
        checks.append(dict(check=name,error=error,tolerance=tol))
    for id_ in ("E11_M1","E11_M2","gold_label_GQ1_B10_AU_M1","gold_label_GQ1_B10_C_M1"):
        t=legal[id_]
        z=panels[t.panel]
        w=np.asarray(t.weights[:z.shape[1]])
        resets=np.r_[0,np.flatnonzero(z.index.year[:-1]!=z.index.year[1:])+2] if t.mechanism=="M2" else np.array([0])
        resets=resets[resets<len(z)]
        gross=(z.to_numpy()[None,:,:]/z.to_numpy()[resets,None,:])@w
        prediction=np.empty(len(z))
        wealth=pr.CAPITAL
        for j,i in enumerate(resets):
            end=resets[j+1] if j+1<len(resets) else len(z)-1
            prediction[i:end+1]=wealth*gross[j,i:end+1]
            wealth=prediction[end]
        book=output.paths[id_][0]
        compare(id_+"_nav",prediction,book.nav,1e-8)
        compare(id_+"_mdd",np.min(prediction/np.maximum.accumulate(prediction)-1),
                output.statistics[id_]["mdd"],1e-12)
        if t.panel=="domestic":
            compare(id_+"_vol",np.std(prediction[1:]/prediction[:-1]-1,ddof=1)*np.sqrt(252),
                    output.statistics[id_]["vol"],1e-12)
    z=panels["domestic"].pct_change().iloc[1:]
    w=np.array([.375,.375,.25,0,0])
    var, risk=fixed_covariance(z,w)
    compare("fixed_weight_variance",var,np.var(z.to_numpy()@w,ddof=1),1e-14)
    compare("fixed_weight_contributions",risk.sum(),1.,1e-12)
    return checks


def grouping(panels,calendar):
    rows=[]
    for panel,s in panels.items():
        eligible=eligible_intervals(s.index,calendar,"weekly" if panel=="gold_week" else "daily")
        returns=s.pct_change().iloc[eligible]
        cs=returns.cov()
        corr=returns.corr()
        for a in s:
            for b in s:
                rows.append(dict(panel=panel,asset_a=a,asset_b=b,start=s.index[0],end=s.index[-1],
                    n=len(returns),covariance=cs.at[a,b],correlation=corr.at[a,b]))
    return rows


def write_paths(results,private):
    for family in {s["family"] for s in results.statistics.values()}:
        frames=[]
        for id_,(book,values,pnl) in results.paths.items():
            if results.statistics[id_]["family"]!=family:
                continue
            data=book.join(values.add_prefix("value_")).join(pnl.add_prefix("pnl_"))
            data.insert(0,"interval_start",data.index.to_series().shift())
            data.insert(0,"id",id_)
            frames.append(data.rename_axis("date").reset_index())
        if frames:
            write(pd.concat(frames,ignore_index=True),private/(family+"_paths.csv.gz"))


def rotation_phases(results, dates):
    rows=[]
    for a in ("R2","R3","R4"):
        base=next(x["effective_id"] for x in results.aliases if x["id"]==a+"_EQ")
        own, comp=results.paths[a][0].nav,results.paths[base][0].nav
        change=np.log(own/comp).diff().fillna(np.log(own.iloc[0]/comp.iloc[0]))
        for i,(first,last) in enumerate(zip([pd.Timestamp(pr.ETF_START),*dates],
                                             [*dates,own.index[-1]+pd.Timedelta(days=1)],strict=True)):
            delta=change.loc[(change.index>=first)&(change.index<last)]
            rows.append(dict(id=a,control=base,period=i,start=delta.index[0],end=delta.index[-1],
                             n=len(delta),log_relative_change=delta.sum()))
    return rows


def complexity(d,results):
    table=d.tracked("project/results_stage6/portfolio_feasibility/tool_evidence.csv",dtype={"code":str})
    table=table.set_index("code")
    rows=[]
    tools={"D":"512890","G":"159915","W":"510300","B":"511010","A":"518880"}
    weights={t.id:dict(zip(pr.ASSETS,t.weights,strict=True)) for t in pr.design()[0]}
    chosen=["E05_M1","E11_M2","Q1_B50_M1","gold_label_GQ2_P10_AU_M1","R0","R1","R2","R3","R4"]
    for id_ in chosen:
        s=results.statistics[id_]
        active=([k for k,w in weights[id_].items() if w>0] if id_ in weights else
                ["D","B"] if id_=="R0" else ["D","G","B"])
        codes=[tools[k] for k in active if k in tools]
        for code in codes:
            entry=table.loc[code] if code in table.index else {}
            price=entry.get("price",np.nan)
            rows.append(dict(id=id_,tool=code,underlying_assets=len(codes),candidate_tools=len(codes),
                modeled_channels=1,fees_rules=2 if id_.startswith("R") else 0,instruments_with_unknown_channels=True,
                trades=s["trades"],maintenance=s["maintenance"],asof=entry.get("quote_asof"),
                archived_price=price,illustrative_100_unit_amount=price*100,
                evidence=entry.get("evidence","not_verified_in_this_mapping"),constraint=entry.get("constraints")))
    return rows


def main(cache,raw,private,public):
    if private.resolve()==ROOT or ROOT in private.resolve().parents:
        raise ValueError("Keep private daily paths outside the repository")
    for path in (private,public):
        path.mkdir(parents=True,exist_ok=True)
        if any(path.iterdir()):
            raise ValueError(f"Use an empty result directory: {path.name}")
    d=Data(cache,raw)
    results=Results()
    references(d,results)
    dom=d.panel()
    gold=d.panel(True)
    week=gold.groupby(gold.index.to_period("W-FRI")).tail(1)
    panels={"domestic":dom,"gold_label":gold,"gold_week":week}
    trials,_=pr.design()
    legal={x.id:x for x in trials}
    seen={}
    for t in trials:
        key=pr.key(t)
        if key not in seen:
            z=panels[t.panel]
            unit="weekly" if t.panel=="gold_week" else "daily"
            results.add(t.id,t.family,t.panel,t.mechanism,unit,d.calendar,
                        ideal_book(z,t.weights[:z.shape[1]],t.mechanism))
            seen[key]=t.id
        results.alias(t.id,seen[key],"L1_conditional_price" if t.family=="gold" else "L1")
        results.statistics[t.id].update(family=t.family,mechanism=t.mechanism)
    data, mapping, audits, common, rotation=replay(d)
    for id_,p in data.values():
        results.add(id_,"etf","L4_full","M1","daily",d.calendar,p,first_execution=True)
    for id_,effective in mapping.items():
        results.alias(id_,effective,"L4")
    for k,p in common.items():
        results.add("REF_L4_"+k,"reference","L4_common","M1","daily",d.calendar,p,first_execution=True)
    eq,div=results.paths["R1"][0],results.paths["R0"][0]
    mixed=results.paths["R3"][0]
    rec=results.paths["R2"][0]
    predicted=rec.nav + (eq.nav-div.nav)/2
    error=float(np.max(abs(mixed.nav-predicted)))
    if error>1e-8:
        raise ValueError("R3 independent sleeve arithmetic mismatch")
    audits.append(dict(check="R3=R2+(R1-R0)/2",error=error,tolerance=1e-8))
    audits.extend(reconciliation(results,panels,legal))
    write(pd.DataFrame(audits),public/"independent_checks.csv")
    write(pd.DataFrame(results.statistics.values()),public/"performance.csv")
    write(pd.DataFrame(results.aliases),public/"experiment_aliases.csv")
    write(pd.DataFrame(results.annual),public/"annual_returns.csv")
    write(pd.DataFrame(results.risk),public/"attribution.csv")
    write(pd.DataFrame(pairs(results)),public/"paired_margins.csv")
    etf_pair=pd.concat({k:d.increments(s).set_index(["start","end"]).v for k,s in pr.L3.items()},
                       axis=1,join="inner").sort_index()
    etf_pair=etf_pair.loc[etf_pair.index.get_level_values("start")>=pr.ETF_COMMON]
    stat=grouping(panels,d.calendar)
    for a in etf_pair:
        for b in etf_pair:
            stat.append(dict(panel="L3_common_economic_returns",asset_a=a,asset_b=b,n=len(etf_pair),
                 start=etf_pair.index.get_level_values("start").min(),end=etf_pair.index.get_level_values("end").max(),
                 covariance=etf_pair[a].cov(etf_pair[b]),correlation=etf_pair[a].corr(etf_pair[b])))
    write(pd.DataFrame(stat),public/"asset_covariance.csv")
    write(pd.DataFrame(overseas(d,private)),public/"overseas_description.csv")
    write(pd.DataFrame([dict(branch=k,reason=v) for k,v in pr.PAUSED.items()]),public/"limited_branches.csv")
    write(d.metadata.loc[list(pr.L1.values())+list(pr.L3.values())+list(pr.CONDITIONAL.values())].reset_index(),
          public/"admission.csv")
    valid_years=d.tracked("project/results_stage6/asset_research_b2/b2_1_official_annual_audit.csv",dtype={"code":str})
    write(valid_years.loc[valid_years.code.eq("007364")],public/"policy_verified_years.csv")
    scheduled=rotation.trades.groupby(["date","reason"],dropna=False).agg(order_count=("asset","size"),
                                notional_per_100k_equivalent=("notional","sum")).reset_index()
    write(scheduled,public/"rotation_events.csv")
    write(pd.DataFrame(rotation_phases(results,scheduled.date.tolist())),public/"rotation_phases.csv")
    write(pd.DataFrame(complexity(d,results)),public/"complexity.csv")
    blocks=[]
    for id_,(book,vals,pnl) in results.paths.items():
        if results.statistics[id_]["family"]!="gold":
            continue
        for start,end in pr.GOLD_BLOCKS:
            period=pnl.loc[start:end]
            blocks.append(dict(id=id_,start=start,end=end,n=len(period),
                               portfolio_pnl=period.sum().sum(),gold_pnl=period.A.sum()))
    write(pd.DataFrame(blocks),public/"gold_period_contributions.csv")
    write_paths(results,private)
    trades_out=[]
    actions_out=[]
    for id_,p in data.values():
        trades_out.append(p[3].assign(b2_case=id_))
        actions_out.append(p[4].assign(b2_case=id_))
    write(pd.concat(trades_out,ignore_index=True),private/"etf_trades.csv.gz")
    write(pd.concat(actions_out,ignore_index=True),private/"etf_actions.csv.gz")
    chart(results.statistics,public)
    spec=ROOT/"06-第六阶段/6.3.4-B2/参数与实验清单.json"
    d.hashes[spec.relative_to(ROOT).as_posix()]=digest(spec)
    d.hashes[(spec.parent/"正式预登记.md").relative_to(ROOT).as_posix()]=digest(spec.parent/"正式预登记.md")
    code={p.name:digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    code_deps={}
    for name,module in sys.modules.copy().items():
        if name.startswith(("src.","stage2.","stage4.","stage5.","stage6.asset_research_b2.")):
            source=getattr(module,"__file__",None)
            if source and ROOT in Path(source).resolve().parents and source.endswith(".py"):
                path=Path(source).resolve()
                code_deps[path.relative_to(ROOT).as_posix()]=digest(path)
    manifest=dict(reviewed_baseline=pr.BASE,cutoff=pr.CUTOFF,reused_etf_commit=FROZEN_BOOK,
                  planned=pr.size(),canonical_paths=len(results.paths),aliases=len(results.aliases),
                  frozen_count=d.freeze_count,versions={p:packages.version(p) for p in ("pandas","numpy","matplotlib")},
                  python=sys.version.split()[0],inputs=d.hashes,code=code,code_dependencies=code_deps,
                  public_outputs={p.name:digest(p) for p in sorted(public.iterdir()) if p.suffix in {".csv",".png"}},
                  private_outputs={p.name:digest(p) for p in sorted(private.glob("*.csv.gz"))})
    (public/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(f"Verified {d.freeze_count} frozen files; wrote {len(results.paths)} paths (incl. {len(pr.REUSED)} reused archival groups); {len(pairs(results))} paired rows")
    print("All scenario-level independent reconciliations passed.")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("cache","raw","private","public"):
        p.add_argument("--"+name,type=Path,required=True)
    args=p.parse_args()
    main(args.cache,args.raw,args.private,args.public)
