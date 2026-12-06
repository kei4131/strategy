"""B2-2 descriptive research using frozen B2-1 inputs."""
from pathlib import Path
import numpy as np,pandas as pd
from quality_b21 import ROOT,OUT,RAW,pair_exact_intervals
import sys
sys.path.insert(0,str(ROOT/"project/stage6/cash_bond"))
from run import fund_returns,DIV_006646

def validate_dates(d):
 d=pd.to_datetime(d)
 if d.isna().any() or d.duplicated().any() or not d.is_monotonic_increasing:raise ValueError("invalid input chronology")
 return d

def level_returns(path,code,col,date,basis,market):
 x=pd.read_csv(path);d=validate_dates(x[date]);v=pd.to_numeric(x[col],errors="coerce");ok=v.notna()&np.isfinite(v)&(v>0);d=d[ok];v=v[ok];
 return pd.DataFrame(dict(start=d.shift(1),end=d,v=v.pct_change(fill_method=None),basis=basis,market=market,valuation_time="close" if market=="CN" else "different_time")).iloc[1:].reset_index(drop=True)

def calc(f,start=None):
 if start is not None:f=f[f.start>=pd.Timestamp(start)]
 if len(f)<3:return None
 if f.v.isna().any() or not np.isfinite(f.v).all():raise ValueError("nonfinite return")
 r=f.v.to_numpy();w=np.cumprod(1+r);peak=np.maximum.accumulate(np.r_[1,w])[1:];dd=w/peak-1;t=int(np.argmin(dd));recovery=np.flatnonzero(w[t:]>=peak[t]-1e-12);n=(f.end.iloc[-1]-f.start.iloc[0]).days/365.2425
 monthly=pd.Series(r,index=pd.DatetimeIndex(f.end)).groupby(pd.DatetimeIndex(f.end).to_period("M")).apply(lambda x:(1+x).prod()-1).iloc[1:-1]
 yearly=pd.Series(r,index=pd.DatetimeIndex(f.end)).groupby(pd.DatetimeIndex(f.end).to_period("Y")).apply(lambda x:(1+x).prod()-1).iloc[1:-1]
 return dict(worst_day=min(r),worst_complete_month=monthly.min() if len(monthly) else None,worst_complete_year=yearly.min() if len(yearly) else None,start=f.start.iloc[0].date(),end=f.end.iloc[-1].date(),observations=len(f),cumulative=w[-1]-1,cagr=w[-1]**(1/n)-1,vol=np.std(r,ddof=1)*np.sqrt(252),mdd=dd[t],recovery_obs=int(recovery[0]) if len(recovery) else None,recovery_status="recovered" if len(recovery) else "right_censored")

def main():
 datasets={}
 for n,fn in [("沪深300","sina_sh000300.csv"),("中证500","sina_sh000905.csv"),("中证A500","sina_sh000510.csv"),("人民币黄金","sge_au9999.csv")]:datasets[n]=level_returns(RAW/fn,n,"close","date","price_index","CN")
 datasets["人民币黄金"]["valuation_time"]="unknown_SGE_session"
 for n,fn in [("标普500","SP500"),("纳斯达克100","NASDAQ100")]:datasets[n]=level_returns(RAW/f"fred_{fn}.csv",n,fn,"observation_date","price_index","US")
 z=pd.read_csv(ROOT/"project/results_stage5/portfolio_risk/asset_returns.csv.gz",parse_dates=["date"]);z=z[(z.scope=="etf_main")&(z.kind=="carry")];validate_dates(z.date)
 for n,c in [("创业板ETF","growth"),("红利低波ETF","dividend"),("国债ETF511010","bond")]:
  datasets[n]=pd.DataFrame(dict(start=z.date.shift(),end=z.date,v=z[c],basis="economic_return",market="CN",valuation_time="close")).iloc[1:].reset_index(drop=True)
 bd=pd.read_csv(ROOT/"project/results_stage5/portfolio_data/market/511520_diagnostic_returns.csv",parse_dates=["date"]);validate_dates(bd.date)
 datasets["511520"]=pd.DataFrame(dict(start=bd.date.shift(),end=bd.date,v=bd.cash_adjusted_return,basis="economic_return",market="CN",valuation_time="close")).iloc[1:].reset_index(drop=True)
 nav=pd.read_csv(ROOT/"project/results_stage6/cash_bond/raw/006646_unit_nav_eastmoney.csv",parse_dates=["date"]);validate_dates(nav.date);ss=nav.set_index("date").unit_nav;rr=fund_returns(ss,DIV_006646)
 datasets["006646"]=pd.DataFrame(dict(start=nav.date.shift(),end=nav.date,v=rr.reindex(nav.date).to_numpy(),basis="fund_nav_verified_annual",market="CN",valuation_time="close")).iloc[1:].reset_index(drop=True)
 v=pd.read_csv(OUT/"b2_1_provisional_nav_returns.csv.gz",dtype={"code":str},parse_dates=["date"])
 for code in ["007364","270048","518880","159338","513500","513100","511580"]:
  raw=pd.read_csv(RAW/f"{code}_unit.csv",parse_dates=["date"]);validate_dates(raw.date);xx=v[v.code==code].copy();validate_dates(xx.date)
  starts=raw.set_index("date").index.to_series().shift(1);xx["start"]=xx.date.map(starts);datasets[code]=pd.DataFrame(dict(start=xx.start,end=xx.date,v=xx.economic_return,basis="fund_nav",market="CN" if code not in ["513500","513100"] else "QDII",valuation_time="close" if code not in ["513500","513100"] else "unknown" )).reset_index(drop=True)
  if code=="511580": datasets[code]=datasets[code][datasets[code].start>=pd.Timestamp("2024-12-31")].reset_index(drop=True)
 rows=[];rolling=[]
 for name,f in datasets.items():
  f=f.dropna(subset=["start","v"]);datasets[name]=f
  for period in [20,60,252]:
   if len(f)<period:continue
   ser=f.v.rolling(period,min_periods=period).apply(lambda v:np.prod(1+v)-1,raw=True).dropna()
   dd=f.v.rolling(period,min_periods=period).apply(lambda v:np.min(np.cumprod(1+v)/np.maximum.accumulate(np.r_[1.,np.cumprod(1+v)])[1:]-1),raw=True).dropna()
   rolling.append(dict(asset=name,window_observations=period,count=len(ser),return_p05=ser.quantile(.05),return_median=ser.median(),return_p95=ser.quantile(.95),mdd_p05=dd.quantile(.05),mdd_median=dd.median(),basis=f.basis.iloc[0]))
  for scope,start in ([("post_2024_report_2024_12_31",None)] if name=="511580" else [("full",None),("start_2024_10_15_actual_end_varies","2024-10-15")]):
   x=calc(f,start)
   if x:rows.append(dict(asset=name,scope=scope,basis=f.basis.iloc[0],grade="C_price" if f.basis.iloc[0]=="price_index" else ("A_reviewed" if f.basis.iloc[0]=="economic_return" else "B_provisional_NAV"),**x))
 pd.DataFrame(rows).to_csv(OUT/"b2_2_basic_statistics.csv",index=False,encoding="utf-8-sig")
 pd.DataFrame(rolling).to_csv(OUT/"b2_2_rolling.csv",index=False,encoding="utf-8-sig")
 names=["沪深300","中证500","中证A500","创业板ETF","红利低波ETF","国债ETF511010","人民币黄金","007364","006646","511520","270048","518880","159338"]
 corr=[]; rolling_corr=[]
 for i,a in enumerate(names):
  for b in names[i+1:]:
   x=pair_exact_intervals(datasets[a],datasets[b]);x=x[x.start>=pd.Timestamp("2024-10-15")]
   if len(x)<3:continue
   for win in [60,120,252]:
    v=x.v_a.rolling(win).corr(x.v_b).dropna()
    if len(v):rolling_corr.append(dict(a=a,b=b,window_observations=win,n=len(v),median=v.median(),p05=v.quantile(.05),p95=v.quantile(.95),caveat="same labeled domestic interval; stale valuations and mixed bases"))
   corr.append(dict(a=a,b=b,n=len(x),start=x.start.min(),end=x.end.max(),pearson=x.v_a.corr(x.v_b),spearman=x.v_a.rank().corr(x.v_b.rank()),basis_a=x.basis_a.iloc[0],basis_b=x.basis_b.iloc[0],caveat="same date labels, not verified synchronized information time; carry may be stale, mixed price/NAV basis; exploratory"))
 pd.DataFrame(corr).to_csv(OUT/"b2_2_correlations.csv",index=False,encoding="utf-8-sig")
 pd.DataFrame(rolling_corr).to_csv(OUT/"b2_2_rolling_correlations.csv",index=False,encoding="utf-8-sig")
 cross=[]
 for cn in ["沪深300","创业板ETF","红利低波ETF"]:
  for us in ["标普500","纳斯达克100"]:
   a=datasets[cn][["end","v"]].set_index("end").rename(columns={"v":"cn"}); b=datasets[us][["end","v"]].set_index("end").rename(columns={"v":"us"})
   for lag in [0,1]:
    q=a.join(b.assign(us=b.us.shift(lag)),how="inner").dropna();q=q[q.index>=pd.Timestamp("2024-10-15")]
    cross.append(dict(domestic=cn,foreign=us,us_previous_observation_lag=lag,n=len(q),start=q.index.min(),end=q.index.max(),pearson=q.cn.corr(q.us),method="date labels only; lag refers to previous US observation; markets asynchronous and intervals may differ; not strict pairing"))
 pd.DataFrame(cross).to_csv(OUT/"b2_2_cross_market_descriptive.csv",index=False,encoding="utf-8-sig")
 print("statistics",len(rows),"pairs",len(corr))
if __name__=="__main__":main()
