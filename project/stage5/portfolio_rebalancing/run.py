"""Run the fixed A/B, C, and D research grids and export exact daily ledgers."""
import argparse
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version
from itertools import product
import json
from pathlib import Path
import platform
from time import perf_counter

import numpy as np
import pandas as pd

from .allocator import LOT
from .analysis import (funding_repair, independent_replay, phase_pnl, relative, risk_result, summary)
from .inputs import ALLOCATIONS, CAPITALS, FAMILY, REVIEW, STUDY_ROOT, checked_inputs
from .ledger import Case, play

PREREG="62660084598f49098a7dc6071d3b689e617592b1"

def make_cases(tapes):
    for layer in ("economic","theory"):
        for group in ALLOCATIONS:
            for rule in FAMILY:
                for mode in (("none",) if rule=="R0" else ("stock_bond","full")):
                    yield "ideal",Case(f"{layer}_{group}_{rule}_{mode}",group,layer,rule=rule,mode=mode)
    for group in ALLOCATIONS:
        yield "raw_fractional",Case(f"raw_fractional_{group}",group,"raw")
    for rule in ("R3","R4"):
        yield "netting",Case(f"economic_C_{rule}_net","C",rule=rule,mode="full",net=True)
    for cap,g,rule,minimum,method in product(CAPITALS,"ACE",("R0","R3","R4"),(0,1,5),("down","min_error")):
        mode="none" if rule=="R0" else "full"
        yield "integer",Case(f"integer_{cap}_{g}_{rule}_{minimum}_{method}",g,"raw",cap,rule,mode,minimum,method)
    first=tapes["raw"].opens[0,3]
    barrier=first*LOT+max(5.,first*LOT*.0003)+first*LOT*.0002
    for cap,g,y in product([c for c in CAPITALS if c/2<barrier],"ACE",(0.,.02)):
        yield "cash_diagnostic",Case(f"substitute_{cap}_{g}_{y:.2f}",g,"raw",cap,
               minimum=5.,rounding="down",substitute=True,interest=y)
    for cap,g,minimum in product((10000,30000),"ACE",(0,5)):
        yield "flow_control",Case(f"control_{cap}_{g}_{minimum}",g,"raw",cap,minimum=minimum,rounding="down")
        yield "flow_control",Case(f"control_{cap}_{g}_{minimum}_monthly_threshold",g,"raw",cap,mode="full",
                                 minimum=minimum,rounding="down",funding="D2")
    for cap,g,amount,mode,minimum in product((10000,30000),"ACE",(500,1000),("D0","D1","D2"),(0,5)):
        yield "flow",Case(f"funded_{cap}_{g}_{amount}_{mode}_{minimum}",g,"raw",cap,
               mode="full" if mode=="D2" else "none",minimum=minimum,rounding="down",deposit=amount,funding=mode)

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def write(out,name,frame,compress=False):
    kw={"compression":{"method":"gzip","mtime":0}} if compress else {}
    frame.to_csv(out/(name+(".csv.gz" if compress else ".csv")),index=False,encoding="utf-8-sig",lineterminator="\n",**kw)

def dump(out,name,obj):
    (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8",newline="\n")

def key_bucket(family,case):
    if family=="ideal":
        return "daily_ideal_"+case.basis
    if family in {"integer","cash_diagnostic"}:
        return "daily_lot_"+str(case.capital)
    return "daily_"+family

def frame_or_empty(frames):
    return pd.concat(frames,ignore_index=True) if frames else pd.DataFrame()

def daily_decode(path,case):
    with np.load(path,allow_pickle=False) as z:
        i=np.flatnonzero(z["case"]==case)
        if len(i)!=1:
            raise KeyError(case)
        dates=z["dates"][i[0]].astype("datetime64[D]")
        return pd.DataFrame(z["values"][i[0]],columns=z["columns"],index=pd.DatetimeIndex(dates,name="date"))

def approved_natural(ok,case,f,earlier):
    prior=earlier.loc[earlier.scenario.eq("etf_main" if case.basis=="economic" else "theory_main")&
                      earlier.group.eq(case.group)].set_index("date")
    assert f.index.equals(prior.index)
    pairs=[("nav","nav"),("growth_weight","growth_weight"),("bond_weight","bond_weight"),
           ("equity_actual","equity_weight"),("cash_weight","cash_weight")]
    rows=[]
    for new,old in pairs:
        actual=f[new].to_numpy()
        expected=prior[old].to_numpy()
        gap=float(np.max(abs(actual-expected)))
        np.testing.assert_allclose(actual,expected,atol=1e-7,rtol=1e-11)
        rows.append(dict(case=case.name,field=new,max_abs_error=gap,n=len(prior),passed=True))
    np.testing.assert_allclose(f.fees,prior.commission+prior.slippage,atol=1e-7,rtol=0)
    rows.append(dict(case=case.name,field="cost",max_abs_error=float(abs(f.fees-prior.commission-prior.slippage).max()),
                     n=len(prior),passed=True))
    ok.extend(rows)

def execute_grid(tapes,out):
    cases=list(make_cases(tapes))
    earlier=pd.concat([pd.read_csv(STUDY_ROOT/f,parse_dates=["date"])
                       for f in ("etf_daily.csv.gz","theory_daily.csv.gz")],ignore_index=True)
    compat=[]
    pay=[]
    risk=[]
    rolling=[]
    checks=[]
    logs={"trades":[],"targets":[],"cash_entries":[]}
    buckets={}
    rows=[]
    daily_refs={}
    comparisons={}
    starts={}
    key_results=[]
    for j,(family,case) in enumerate(cases,1):
        tape=tapes[case.basis]
        study=play(tape,case)
        f=study.daily
        row=summary(study,case)|asdict(case)|dict(family=family,case_id=case.name,bucket=key_bucket(family,case))
        rows.append(row)
        if family=="ideal" and case.rule=="R0":
            approved_natural(compat,case,f,earlier)
            daily_refs[(case.basis,case.group)]=f
        if family in {"ideal","netting"}:
            risk_case,rolling_case=risk_result(f,case.capital,family=="ideal")
            risk.append(risk_case.assign(case=case.name))
            if family=="ideal":
                rolling.append(rolling_case.assign(case=case.name))
            row|=relative(f,daily_refs[(case.basis,case.group)])
            pnl=phase_pnl(f,case)
            key_start=pd.Timestamp("2024-01-31" if case.basis=="theory" else "2024-01-10")
            when=pd.Timestamp("2026-05-13")
            boundary=[v for v in study.trades if v["event"]=="external" and v["asset"]!="511010" and v["quantity"]<0
                      and (key_start<v["date"]<=when if case.basis=="theory" else key_start<=v["date"]<when)]
            key_results.append(dict(case=case.name,basis=case.basis,group=case.group,rule=case.rule,mode=case.mode,
                   absolute_pnl=pnl,external_equity_sell_notional=sum(t["gross"] for t in boundary),
                   external_equity_sell_legs=len(boundary)))
        if family=="raw_fractional":
            ref=daily_refs[("economic",case.group)]
            comparisons[case.group]=f
            row|=relative(f,ref)
        if family in {"integer","cash_diagnostic"}:
            row|=relative(f,comparisons[case.group])
            if family=="integer" and case.capital in (1000,10000,30000,100000):
                calc,_=risk_result(f,case.capital,False)
                risk.append(calc.assign(case=case.name))
        if family=="flow":
            changes=funding_repair(study)
            if not changes.empty:
                pay.append(changes.assign(case=case.name))
        if family in {"flow_control","integer","ideal","raw_fractional","cash_diagnostic","flow","netting"}:
            for title,value in zip(logs,(study.trades,study.targets,study.cash_events),strict=True):
                if value:
                    logs[title].append(pd.DataFrame(value).assign(case=case.name))
        if case.name in ("economic_C_R3_full","integer_30000_C_R4_5_min_error","funded_30000_E_1000_D2_5"):
            checks.append(independent_replay(tape,case,study))
        if case.name in ("economic_C_R0_none","economic_C_R3_full","economic_C_R4_full","economic_E_R0_none",
                          "integer_10000_C_R0_5_down","integer_30000_C_R4_5_min_error","funded_30000_E_1000_D2_5"):
            starts[case.name]=f.rename_axis("date").reset_index()
        bucket=buckets.setdefault(row["bucket"],[])
        bucket.append((case.name,tape.dates.to_numpy(dtype="datetime64[D]").astype("int32"),f))
        if j==len(cases) or j%50==0:
            print(f"Committed scenario design evaluated: {j}/{len(cases)}",flush=True)
    for key,studies in buckets.items():
        np.savez_compressed(out/(key+".npz"),case=np.array([x[0] for x in studies]),
          dates=np.stack([x[1] for x in studies]),columns=np.array(studies[0][2].columns.to_list()),
          values=np.stack([x[2].to_numpy(float) for x in studies]))
    outstats=pd.DataFrame(rows)
    benchmark=outstats.query("family=='flow_control'")[["name","funding","capital","group","minimum","twr","xirr",
              "average_module_abs_error","sell_count","external_sell_count","fees","ending_assets","net_investment_pnl"]].copy()
    benchmark["control_rule"]=benchmark.pop("funding").fillna("R0")
    funded=outstats.query("family=='flow'").copy()
    funded["control_rule"]=funded.funding.where(funded.funding.eq("D2"),"R0")
    outstats_flow=funded.merge(benchmark,on=["capital","group","minimum","control_rule"],
                                 suffixes=("","_without_funding"),validate="many_to_one")
    for name in ("twr","xirr","average_module_abs_error","sell_count","external_sell_count","fees","net_investment_pnl"):
        outstats_flow["delta_"+name]=outstats_flow[name]-outstats_flow[name+"_without_funding"]
    stages=pd.DataFrame(key_results)
    # Same regime A is the non-rotating comparison. Net diagnostic has the same A comparator.
    no_rotation=stages[stages.group.eq("A")][["basis","rule","mode","absolute_pnl"]].rename(
                           columns={"absolute_pnl":"counterpart_A_pnl"})
    stages=stages.merge(no_rotation,on=["basis","rule","mode"],validate="many_to_one")
    stages["pnl_vs_A"]=stages.absolute_pnl-stages.counterpart_A_pnl
    one=tapes["raw"].opens[0,3]*LOT
    threshold=[dict(commission_floor=f,price_per_share=one/LOT,gross_one_lot=one,
        slippage=one*.0002,commission=max(f,one*.0003),cash_needed=one+max(f,one*.0003)+one*.0002,
        initial_capital_needed=(one+max(f,one*.0003)+one*.0002)*2) for f in (0,1,5)]
    for name,frame in {"cases":outstats,"phase_rebalance":stages,"funding_vs_control":outstats_flow,
        "bond_one_lot":pd.DataFrame(threshold),"approved_r0_reproduction":pd.DataFrame(compat),
        "independent_replays":frame_or_empty(checks),"risk_contribution":frame_or_empty(risk)}.items():
        write(out,name,frame)
    for name,value in logs.items():
        write(out,name,frame_or_empty(value),compress=True)
    write(out,"funding_repair",frame_or_empty(pay),compress=True)
    write(out,"risk_rolling",frame_or_empty(rolling),compress=True)
    write(out,"daily_examples",frame_or_empty([z.assign(case=k) for k,z in starts.items()]),compress=True)
    return outstats.family.value_counts().to_dict()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--preregistration",required=True)
    args=parser.parse_args()
    if args.preregistration!=PREREG:
        parser.error("The verified preregistration commit is required")
    out=args.out
    if out.exists() and any(out.iterdir()):
        parser.error("Use an empty output directory")
    out.mkdir(parents=True,exist_ok=True)
    tick=perf_counter()
    tapes,freeze,base,risk=checked_inputs()
    counts=execute_grid(tapes,out)
    dump(out,"manifest.json",dict(version="5.4.4-v1",frozen=freeze["strategy_version"],cutoff="2026-12-04",
        review_baseline=REVIEW,preregistration=PREREG,counts=counts,weights=ALLOCATIONS,
        inputs_542=base,inputs_543=risk,frozen_input_hashes=freeze["frozen_input_files"],
        implementation_sha256={p.name:digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
        dependencies={k:version(k) for k in ("numpy","pandas","scipy","matplotlib")},
        python=platform.python_version(),sha256={p.name:digest(p) for p in sorted(out.iterdir())}))
    print(f"5.4.4 validated {sum(counts.values())} cases in {perf_counter()-tick:.1f}s",flush=True)

if __name__=="__main__":
    main()
