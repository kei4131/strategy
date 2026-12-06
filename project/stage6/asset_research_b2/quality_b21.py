"""B2-1: NAV corporate actions and evidence flags; local inputs only."""
from pathlib import Path
import hashlib,json
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/"project/results_stage6/asset_research_b2"
RAW=OUT/"raw"
CUTOFF=pd.Timestamp("2026-12-04")
SPLITS={"510300":{"2012-05-11":.37094933},"510500":{"2015-04-14":.28032483,"2022-08-26":1.1454},"518880":{"2013-07-24":.37761358},"513500":{"2022-03-29":2.},"513100":{"2022-01-13":5.},"511580":{"2022-12-07":.00999953}}
SOURCE={"510300":"https://epaper.stcn.com/paper/zqsb/html/2012-05/23/content_372824.htm","510500":"https://www.sse.com.cn/disclosure/fund/announcement/c/2015-04-15/510500_20150415_2.pdf","518880":"https://wap.huaan.com.cn/upload2010/2019/03/30/c4597251-a40f-32bd-a047-f0ed97805a07.pdf","513500":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2022-03-30/513500_20220330_2_VODYJTry.pdf","513100":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2022-01-04/513100_20220104_1_0U96WMU8.pdf","511580":"https://vip.stock.finance.sina.com.cn/q/go.php/vInvestConsult/kind/jyts/index.phtml?tradedate=2022-12-07"}

def nav_returns(nav,cash,split,*,input_basis="raw_unit_nav"):
 if input_basis!="raw_unit_nav": raise ValueError("refuse double adjustment")
 if nav.index.has_duplicates or not nav.index.is_monotonic_increasing or not np.isfinite(nav.to_numpy()).all() or (nav<=0).any(): raise ValueError("invalid nav")
 if cash.index.has_duplicates or split.index.has_duplicates or not np.isfinite(cash.to_numpy()).all() or not np.isfinite(split.to_numpy()).all(): raise ValueError("invalid or duplicate action")
 if not cash.index.isin(nav.index).all() or not split.index.isin(nav.index).all(): raise ValueError("unmatched event date")
 c=cash.reindex(nav.index,fill_value=0); f=split.reindex(nav.index,fill_value=1)
 if (f<=0).any() or (c<0).any():raise ValueError("invalid action")
 return ((nav*f+c)/nav.shift(1)-1).iloc[1:]

def pair_exact_intervals(a,b):
 required={"start","end","v","basis","market","valuation_time"}
 def validate(x):
  if not isinstance(x,pd.DataFrame) or not required.issubset(x.columns): raise ValueError("explicit interval metadata required")
  if x[list(required)].isna().any().any(): raise ValueError("missing interval metadata")
  if not x.basis.isin({"return","price_index","fund_nav","fund_nav_verified_annual","economic_return"}).all(): raise ValueError("incompatible or unknown return basis")
  if not np.isfinite(pd.to_numeric(x.v,errors="coerce")).all(): raise ValueError("nonfinite returns")
  start=pd.to_datetime(x.start);end=pd.to_datetime(x.end)
  if not end.is_monotonic_increasing or end.duplicated().any() or (start>=end).any(): raise ValueError("invalid intervals")
  return x
 a=validate(a);b=validate(b)
 z=a.merge(b,on=["start","end"],suffixes=("_a","_b"),validate="one_to_one")
 return z[(z.market_a==z.market_b)&(z.valuation_time_a==z.valuation_time_b)]

def fx_convert(local,fx):
 if (local<=0).any() or (fx<=0).any():raise ValueError("nonpositive")
 return local.mul(fx,fill_value=None).dropna()

def segment_returns(r,change_date,segment):
 date=pd.Timestamp(change_date)
 if segment=="pre": return r.loc[r.index<date]
 if segment=="post": return r.loc[r.index>date]
 raise ValueError("must specify pre or post; transition return excluded")

def main():
 actions=[];aud=[];series=[]
 for code in ["510300","510500","159338","518880","513500","513100","511580","007364","270048"]:
  u=pd.read_csv(RAW/f"{code}_unit.csv",parse_dates=["date"]).set_index("date")["value"]; cp=RAW/f"{code}_cum.csv"; cum=pd.read_csv(cp,parse_dates=["date"]).set_index("date")["value"];
  if cum.index.has_duplicates or not cum.index.is_monotonic_increasing or not np.isfinite(cum.to_numpy()).all():raise ValueError("invalid cumulative NAV chronology")
  file=RAW/f"{code}_distribution.csv";d=pd.read_csv(file) if file.exists() else pd.DataFrame()
  cash={}
  if len(d):
   d.ex_date=pd.to_datetime(d.ex_date);
   if d.ex_date.duplicated().any(): raise ValueError("duplicate distribution date requires review")
   values=d.distribution_per_10.str.extract(r"([0-9]+\.[0-9]+)")[0].astype(float)/10
   for (_,v),c in zip(d.iterrows(),values):
    cash[v.ex_date]=cash.get(v.ex_date,0)+c
    known={("007364","2024-10-15"):(.0087,"https://cdn.efunds.com.cn/owch/data/bulletin/20241012/%E6%98%93%E6%96%B9%E8%BE%BE%E4%B8%AD%E5%80%BA1-3%E5%B9%B4%E6%94%BF%E7%AD%96%E6%80%A7%E9%87%91%E8%9E%8D%E5%80%BA%E6%8C%87%E6%95%B0%E8%AF%81%E5%88%B8%E6%8A%95%E8%B5%84%E5%9F%BA%E9%87%91%E5%88%86%E7%BA%A2%E5%85%AC%E5%91%8A.pdf"),("270048","2024-01-11"):(.0109,"https://www.gffunds.com.cn/jjgg/zdsj/202401/t20240110_389457.shtml")}
    key=(code,str(v.ex_date.date())); item=known.get(key)
    if item and abs(c-item[0])>1e-9: raise ValueError("official cash distribution mismatch")
    actions.append(dict(code=code,date=v.ex_date.date(),type="cash_ex_date",cash_per_old_share=c,split_factor=1,source=item[1] if item else "Eastmoney distribution; manager verification pending",verification="official_spot_check" if item else "third_party",pay_date=v.pay_date))
  splits={pd.Timestamp(k):v for k,v in SPLITS.get(code,{}).items()}
  for dt,fac in splits.items():
   source=SOURCE[code];status="official" if code not in ["511580"] and not(code=="510500" and dt==pd.Timestamp("2022-08-26")) else "third_party_precise_ratio"
   if code=="510500" and dt==pd.Timestamp("2022-08-26"):source="https://fundf10.eastmoney.com/fhsp_510500.html"
   actions.append(dict(code=code,date=dt.date(),type="split_or_conversion",cash_per_old_share=0,split_factor=fac,source=source,verification=status,pay_date=""))
  if code=="511580":
   actions.append(dict(code=code,date="2024-07-16",type="suspension",cash_per_old_share=0,split_factor=1,source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2024-07-16/511580_20240716_89NC.pdf",verification="official",pay_date=""))
   actions.append(dict(code=code,date="2024-07-17",type="mandate_change",cash_per_old_share=0,split_factor=1,source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2024-07-17/511580_20240717_BUOM.pdf",verification="official",pay_date=""))
   actions.append(dict(code=code,date="2024-07-24",type="reopening",cash_per_old_share=0,split_factor=1,source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2024-07-24/511580_20240724_PKR0.pdf",verification="official",pay_date=""))
  r=nav_returns(u,pd.Series(cash,dtype=float,index=pd.DatetimeIndex(list(cash.keys()))),pd.Series(splits,dtype=float,index=pd.DatetimeIndex(list(splits.keys()))))
  # cumulative NAV means non-reinvested distributions on initial share after conversions, not reinvested wealth
  units=1.;dist=0.; rec=[]
  for dt,v in u.items():
   dist+=units*cash.get(dt,0);units*=splits.get(dt,1.);rec.append(units*v+dist)
  model=pd.Series(rec,index=u.index); joined=pd.concat([model,cum],axis=1,join="inner").dropna(); diff=(joined.iloc[:,0]-joined.iloc[:,1]).abs()
  for dt,v in r.items():series.append(dict(code=code,date=dt.date(),economic_return=v,basis="unit_nav_plus_cash_and_split_assumed_exdate_reinvestment",segment="pre_change" if code=="511580" and dt<pd.Timestamp("2024-07-16") else ("transition_exclude" if code=="511580" and dt<pd.Timestamp("2024-07-24") else ("post_reopening_holdings_not_verified" if code=="511580" else "unchanged_or_not_assessed")),status="provisional_not_verified_for_formal_comparison"))
  aud.append(dict(code=code,first=u.index.min().date(),last=u.index.max().date(),observations=len(u),duplicate_dates=int(u.index.duplicated().sum()),missing_values=int(u.isna().sum()),extreme_returns_over_15pct=int(r.abs().gt(.15).sum()),splits=len(splits),dividends=len(cash),cum_model_max_abs_diff=diff.max(),cum_model_last_diff=diff.iloc[-1],independent_review="corporate split partially official; daily NAV and full dividend independently unverified",quality="internal_consistency_only"))
 pd.DataFrame(actions).to_csv(OUT/"b2_1_corporate_actions.csv",index=False,encoding="utf-8-sig")
 pd.DataFrame(aud).to_csv(OUT/"b2_1_fund_quality.csv",index=False,encoding="utf-8-sig")
 pd.DataFrame(series).to_csv(OUT/"b2_1_provisional_nav_returns.csv.gz",index=False,compression="gzip")
 # Manager-published annual returns, rounded to 0.01 percentage points.
 annual=[]; data=pd.DataFrame(series);data["date"]=pd.to_datetime(data.date)
 expected={"007364":{2020:.0301,2021:.0365,2022:.0264,2023:.0276,2024:.0383,2025:.0113},"270048":{2024:.0557},"518880":{2024:.2745},"159338":{2025:.2519},"513500":{2024:.2530},"513100":{2025:.1699},"511580":{2025:.0091},"510300":{2025:.2082},"510500":{2025:.3263}}
 urls={"007364":"https://www.efunds.com.cn/Mobile/fund/007364.shtml","270048":"https://www.gffunds.com.cn/jjgg/dqgg/202501/P020250121320357116375.pdf","518880":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-03-31/518880_20250331_1BBG.pdf","159338":"https://static.cninfo.com.cn/finalpage/2026-03-30/1225039425.PDF","513500":"https://vip.stock.finance.sina.com.cn/fund/go.php/vAkFundInfo_JJGKXX/q/4558667.phtml","513100":"https://stockmc.xueqiu.com/202603/513100_20260330_KRHK.pdf","511580":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/511580_20260331_MHQN.pdf","510300":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-24/510300_20261124_2XJH.pdf","510500":"https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/510500_20260331_Q394.pdf"}
 for c,years in expected.items():
  for year,published in years.items():
   q=data[(data.code==c)&(data.date.dt.year==year)].economic_return
   value=float((1+q).prod()-1); delta=value-published
   annual.append(dict(code=c,year=year,manager_reported=published,reconstructed=value,difference=delta,tolerance=.00015,passed=abs(delta)<=.00015,source=urls[c],verification="independent annual total, not daily or each dividend"))
 pd.DataFrame(annual).to_csv(OUT/"b2_1_official_annual_audit.csv",index=False,encoding="utf-8-sig")
 if not all(x["passed"] for x in annual): raise ValueError("manager annual reconciliation failed")

if __name__=="__main__":main()
