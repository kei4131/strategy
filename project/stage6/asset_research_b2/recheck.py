"""Independent B1 continuous-path audit; all frozen inputs read only."""
from pathlib import Path
import re
import numpy as np
import pandas as pd

REPO=Path(__file__).resolve().parents[3]
OUT=REPO / "project/results_stage6/asset_research_b2"
RAW=OUT / "raw"

def stats(r):
    r=r.dropna().astype(float)
    wealth=(1+r).cumprod()
    peak=np.maximum.accumulate(np.r_[1.,wealth.to_numpy()])[1:]
    return float(wealth.iloc[-1]-1),float((wealth/peak-1).min())

def continuous(frame,start,end):
    f=frame[(frame.index>pd.Timestamp(start)) & (frame.index<=pd.Timestamp(end))]
    if f.isna().any(): raise ValueError("missing return in continuous path")
    return f

def aggregate_to_dates(returns, dates):
    dates=pd.DatetimeIndex(dates).sort_values()
    if dates.has_duplicates or len(dates)<2: raise ValueError("invalid boundaries")
    result=[]
    for a,b in zip(dates[:-1],dates[1:]):
        interval=returns.loc[(returns.index>a)&(returns.index<=b)]
        if interval.empty or interval.isna().any(): result.append(float("nan"))
        else: result.append(float((1+interval).prod()-1))
    return pd.Series(result,index=dates[1:])

def fund_series(code):
    u=pd.read_csv(RAW/f"{code}_unit.csv",parse_dates=["date"]).set_index("date")["value"]
    c=pd.read_csv(RAW/f"{code}_cum.csv",parse_dates=["date"]).set_index("date")["value"]
    d=pd.read_csv(RAW/f"{code}_distribution.csv",parse_dates=["ex_date"])
    d["cash"]=d.distribution_per_10.str.extract(r"([0-9]+\.[0-9]+)").astype(float)/10
    if d.cash.isna().any() or not set(d.ex_date).issubset(set(u.index)): raise ValueError("unresolved distribution")
    cash=d.groupby("ex_date").cash.sum().reindex(u.index,fill_value=0)
    error=float((u.iloc[-1]+cash.sum())-c.iloc[-1])
    if abs(error)>.0002: raise ValueError(f"cumulative NAV mismatch {code}: {error}")
    return ((u+cash)/u.shift(1)-1).dropna(),error,len(d)

def main():
    x=pd.read_csv(REPO/"project/results_stage5/portfolio_risk/asset_returns.csv.gz",parse_dates=["date"])
    carry=x[(x.scope=="etf_main") & (x.kind=="carry")].set_index("date").sort_index()
    strict=x[(x.scope=="etf_main") & (x.kind=="strict") & (x.interval_sessions==1)].set_index("date").sort_index()
    b1=pd.read_csv(REPO/"project/results_stage6/cash_bond/basic_statistics.csv")
    rows=[]; omitted=[]
    for start in ["2019-01-18","2022-10-25"]:
        for name,col in [("growth","growth"),("dividend","dividend"),("511010","bond")]:
            original=b1[(b1.asset==name)&(b1.scope=="common_from_"+start)].iloc[0]
            r=continuous(carry[col],start,"2026-12-04")
            cum,mdd=stats(r)
            yr=(pd.Timestamp("2026-12-04")-pd.Timestamp(start)).days/365.2425
            rows.append(dict(asset=name,start=start,end="2026-12-04",old_count=int(original.n),continuous_count=len(r),old_cumulative=original.cumulative,new_cumulative=cum,old_cagr=original.cagr,new_cagr=(1+cum)**(1/yr)-1,old_mdd=original.max_drawdown,new_mdd=mdd))
            dates=strict[["growth","dividend"]].dropna().index
            for date,val in r.loc[~r.index.isin(dates)].items(): omitted.append(dict(asset=name,date=date.date(),economic_return=val,start=start))
    pd.DataFrame(rows).to_csv(OUT/"b1_continuity_comparison.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(omitted).to_csv(OUT/"b1_omitted_dates.csv",index=False,encoding="utf-8-sig")
    fund=[]
    for code in ["007364","270048"]:
        r,error,n=fund_series(code); cum,mdd=stats(r); days=(r.index.max()-pd.to_datetime(pd.read_csv(RAW/f"{code}_unit.csv").date.iloc[0])).days
        fund.append(dict(code=code,start=str(r.index.min().date()),end=str(r.index.max().date()),n=len(r),cash_actions=n,cumulative=cum,cagr=(1+cum)**(365.2425/days)-1,vol=r.std()*252**.5,mdd=mdd,cum_nav_check_error=error,status="third_party_NAV_and_distribution; independent_manager_confirmation_pending"))
    pd.DataFrame(fund).to_csv(OUT/"supplemental_fund_statistics.csv",index=False,encoding="utf-8-sig")
    print(pd.DataFrame(rows).to_string(index=False)); print(pd.DataFrame(fund).to_string(index=False))

if __name__=="__main__": main()
