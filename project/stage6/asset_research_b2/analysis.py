"""Descriptive statistics with common date-interval pairing; no strategy backtest."""
from pathlib import Path
import numpy as np
import pandas as pd
from recheck import REPO, OUT, RAW, fund_series, stats, continuous, aggregate_to_dates

def measure(r,anchor):
    cum,mdd=stats(r); w=(1+r).cumprod(); high=np.maximum.accumulate(np.r_[1.,w.to_numpy()])[1:]; dd=w/high-1
    trough=int(np.argmin(dd)); peak=float(high[trough]); later=np.flatnonzero(w.to_numpy()[trough:]>=peak-1e-12)
    rec=int(later[0]) if len(later) else None
    yrs=(r.index[-1]-anchor).days/365.2425
    month=(1+r).groupby(r.index.to_period("M")).prod()-1; year=(1+r).groupby(r.index.to_period("Y")).prod()-1
    return dict(n=len(r),first=str(r.index[0].date()),last=str(r.index[-1].date()),cumulative=cum,cagr=(1+cum)**(1/yrs)-1,vol=r.std()*np.sqrt(252),mdd=mdd,recovery_sessions=rec,recovery_status="recovered" if rec is not None else "right_censored",worst_day=r.min(),worst_full_month=month.iloc[1:-1].min(),worst_full_year=year.iloc[1:-1].min())

def main():
    series={}
    for c in ["007364","270048","159338"]:
        r,e,n=fund_series(c); series[c]=r
    x=pd.read_csv(REPO/"project/results_stage5/portfolio_risk/asset_returns.csv.gz",parse_dates=["date"])
    carry=x[(x.scope=="etf_main")&(x.kind=="carry")].set_index("date").sort_index()
    for a in ["growth","dividend","bond"]: series[a]=carry[a].dropna()
    rows=[]; roll=[]
    for name,r in series.items():
        first=pd.read_csv(RAW/f"{name}_unit.csv",parse_dates=["date"]).date.min() if name in ["007364","270048","159338"] else pd.Timestamp("2019-01-18")
        rows.append(dict(asset=name,scope="full",basis="fund NAV with cash reinvestment" if name[0].isdigit() else "prior ETF market economic carry",**measure(r,first)))
        for window in [20,60,252]:
            v=(1+r).rolling(window).apply(np.prod,raw=True).dropna()-1
            roll.append(dict(asset=name,window_observations=window,n=len(v),p05=v.quantile(.05),median=v.median(),p95=v.quantile(.95)))
    start=pd.Timestamp("2024-10-15"); end=pd.Timestamp("2026-12-04")
    for name,r in series.items():
        rr=continuous(r,start,end)
        rows.append(dict(asset=name,scope="same_calendar_2024-10-15",basis="continuous native observations; no truncation at other asset missing dates",**measure(rr,start)))
    pd.DataFrame(rows).to_csv(OUT/"supplemental_statistics.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(roll).to_csv(OUT/"supplemental_rolling.csv",index=False,encoding="utf-8-sig")
    corr=[]
    for a in series:
      for b in series:
        if a>=b: continue
        # Require same start and end dates of native returns; no merging across mismatched market intervals.
        def intervals(r):
            t=r.index.to_series(); return pd.DataFrame({"r":r,"start":t.shift(1)})
        q=intervals(series[a]).join(intervals(series[b]),how="inner",lsuffix="_a",rsuffix="_b").dropna()
        q=q[(q.start_a==q.start_b)&(q.index>=start)]
        corr.append(dict(asset_a=a,asset_b=b,n=len(q),pearson=q.r_a.corr(q.r_b),spearman=q.r_a.rank().corr(q.r_b.rank()),note="same endpoint and preceding native observation; ETF carry includes possible stale valuation"))
    pd.DataFrame(corr).to_csv(OUT/"supplemental_correlations.csv",index=False,encoding="utf-8-sig")
    print("statistics",len(rows),"correlations",len(corr))
if __name__=="__main__": main()
