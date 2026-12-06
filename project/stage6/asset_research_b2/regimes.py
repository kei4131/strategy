"""Predefined regime descriptions only; not independent-event inference."""
from pathlib import Path
import pandas as pd
import numpy as np
from recheck import REPO,OUT,fund_series

def main():
 x=pd.read_csv(REPO/"project/results_stage5/portfolio_risk/asset_returns.csv.gz",parse_dates=["date"])
 x=x[(x.scope=="etf_main")&(x.kind=="carry")].set_index("date").sort_index()
 for c in ["007364","270048","159338"]: x[c]=fund_series(c)[0]
 y=pd.read_csv(REPO/"project/results_stage6/cash_bond/raw/chinabond_gov_yield_2018_2026.csv",parse_dates=["date"]).set_index("date")
 x=x.join(y.gov_10y_pct)
 eq=(x.growth+x.dividend)/2
 x["eq20"]=(1+eq).rolling(20,min_periods=20).apply(np.prod,raw=True)-1
 x["bond20"]=(1+x.bond).rolling(20,min_periods=20).apply(np.prod,raw=True)-1
 x["dy60"]=x.gov_10y_pct-x.gov_10y_pct.shift(60)
 cond={"equity20_le_minus15pct":x.eq20<=-.15,"equity20_le_minus10_and_bond20_le_minus2":(x.eq20<=-.10)&(x.bond20<=-.02),"yield_60obs_up_25bp":x.dy60>=.25,"yield_60obs_down_25bp":x.dy60<=-.25,"both_equities_down_day":(x.growth<0)&(x.dividend<0)}
 rows=[]
 for label,mask in cond.items():
  idx=np.flatnonzero(mask.to_numpy()); clusters=0; last=-100000
  for i in idx:
   if i>last+1:clusters+=1
   last=i
  for asset in ["growth","dividend","bond","007364","270048","159338"]:
   r=x.loc[mask,asset].dropna()
   rows.append(dict(regime=label,asset=asset,matched_dates=len(r),regime_dates=len(idx),consecutive_condition_clusters=clusters,first=str(r.index.min().date()) if len(r) else "",last=str(r.index.max().date()) if len(r) else "",mean_daily_return=r.mean(),warning="same-day descriptive conditional selection; rolling 20/60 observations on domestic ETF carry calendar; no independence claim"))
 pd.DataFrame(rows).to_csv(OUT/"supplemental_regimes.csv",index=False,encoding="utf-8-sig")
 print("regime rows",len(rows))
if __name__=="__main__":main()
