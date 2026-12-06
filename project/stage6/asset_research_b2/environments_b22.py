"""Pre-specified conditions; exploratory, overlapping windows are not independent."""
import numpy as np,pandas as pd
from quality_b21 import ROOT,OUT,RAW

def main():
 z=pd.read_csv(ROOT/"project/results_stage5/portfolio_risk/asset_returns.csv.gz",parse_dates=["date"]);z=z[(z.scope=="etf_main")&(z.kind=="carry")].set_index("date")[["growth","dividend","bond"]]
 y=pd.read_csv(ROOT/"project/results_stage6/cash_bond/raw/chinabond_gov_yield_2018_2026.csv",parse_dates=["date"]).set_index("date");z=z.join(y.gov_10y_pct)
 gold=pd.read_csv(RAW/"sge_au9999.csv",parse_dates=["date"]).set_index("date").close;z["gold"]=gold.pct_change(fill_method=None)
 fx=pd.read_csv(RAW/"fred_DEXCHUS.csv",parse_dates=["observation_date"]).set_index("observation_date").DEXCHUS;fx=pd.to_numeric(fx,errors="coerce");z["fx"]=fx
 us=pd.read_csv(RAW/"fred_SP500.csv",parse_dates=["observation_date"]).set_index("observation_date").SP500;us=pd.to_numeric(us,errors="coerce");us=us.dropna();us20=us/us.shift(20)-1;z["us20"]=us20
 e=(z.growth+z.dividend)/2; eq=(1+e).rolling(20,min_periods=20).apply(np.prod,raw=True)-1;bond=(1+z.bond).rolling(20,min_periods=20).apply(np.prod,raw=True)-1
 change=z.gov_10y_pct-z.gov_10y_pct.shift(60);gold20=(1+z.gold).rolling(20,min_periods=20).apply(np.prod,raw=True)-1;fx20=z.fx/z.fx.shift(20)-1
 masks={"original_equity20_le_minus15":(eq<=-.15,20,"original"),"original_equity20_le_minus10_bond20_le_minus2":((eq<=-.1)&(bond<=-.02),20,"original"),"yield60_up_25bp":(change>=.25,60,"original"),"yield60_down_25bp":(change<=-.25,60,"original"),"US20_le_minus10_label_only":(z.us20<=-.1,20,"exploratory"),"gold20_le_minus10_label_only":(gold20<=-.1,20,"exploratory"),"fx20_abs_change_ge2pct":(fx20.abs()>=.02,20,"exploratory")}
 rows=[];dates=[]
 for label,(mask,window,kind) in masks.items():
  selected=np.flatnonzero(mask.to_numpy());last=-window;nonoverlap=0
  for i in selected:
   new=i>=last+window
   if new:nonoverlap+=1;last=i
   dates.append(dict(condition=label,date=z.index[i].date(),selected_nonoverlap=new))
  for asset in ["growth","dividend","bond","gold"]:
   values=z.loc[mask,asset].dropna();rows.append(dict(condition=label,asset=asset,kind=kind,condition_dates=len(selected),nonoverlap_windows=nonoverlap,matched=len(values),first=values.index.min().date() if len(values) else None,last=values.index.max().date() if len(values) else None,mean_same_label_daily_return=values.mean(),note="description only; overlapping windows; nonoverlap greedy trading-grid; USD/FX/SGE asynchronous; constituent selection mechanical"))
 pd.DataFrame(rows).to_csv(OUT/"b2_2_environment.csv",index=False,encoding="utf-8-sig");pd.DataFrame(dates).to_csv(OUT/"b2_2_environment_dates.csv",index=False,encoding="utf-8-sig");print("conditions",len(masks))
if __name__=="__main__":main()
