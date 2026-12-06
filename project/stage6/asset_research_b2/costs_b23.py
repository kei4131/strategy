"""B2-3 artificial cost accounting. No trading, no historical NAV double charge."""
import math
import pandas as pd
from pathlib import Path
from costs import CAPITALS,DAYS,etf
from quality_b21 import ROOT,OUT

DAYS=[6,7,29,30,90,180,364,365,729,730,1094,1095]
FRACTIONS=[.1,.2,.3,.5,1.]
PRODUCTS={
 "000216":dict(label="黄金联接A",buy=.006,service=0,red=lambda d:.015 if d<7 else (.001 if d<365 else 0),source="https://huaan.com.cn/news/2026-08-11/239455_1.shtml"),
 "000217":dict(label="黄金联接C",buy=0,service=.0035,red=lambda d:.015 if d<7 else (.001 if d<30 else 0),source="https://huaan.com.cn/news/2026-08-11/239455_1.shtml"),
 "050025":dict(label="标普联接A",buy=.012,service=0,red=lambda d:.015 if d<7 else (.005 if d<730 else (.0025 if d<1095 else 0)),source="https://www.bosera.com/column/infoDetail.do?classid=0002000200020005&infoid=2976356"),
 "006075":dict(label="标普联接C",buy=0,service=.0035,red=lambda d:.015 if d<7 else 0,source="https://www.bosera.com/column/infoDetail.do?classid=0002000200020005&infoid=2976356"),
 "007364":dict(label="1-3年政金债A",buy=.004,service=0,red=lambda d:.015 if d<7 else 0,source="https://www.efunds.com.cn/Mobile/fund/007364.shtml"),
 "007365":dict(label="1-3年政金债C",buy=0,service=.001,red=lambda d:.015 if d<7 else 0,source="https://www.efunds.com.cn/Mobile/fund/007365.shtml") }

def fund_cycle(budget,days,buy_rate,red_rate,service_rate,discount=1,nav_includes_fees=False):
 if budget<=0 or days<0 or any(not (0<=x<=1) for x in [buy_rate,red_rate,service_rate,discount]):raise ValueError("invalid inputs")
 net=budget/(1+buy_rate*discount);buy=budget-net
 # Isolate incremental sales fee against an artificial constant pre-service NAV.
 service=0. if nav_includes_fees else net*(1-math.exp(-service_rate*days/365.))
 sell=(net-service)*red_rate;return dict(paid=budget,notional=net,invested=net,buy_cost=buy,hold_service=service,sell_cost=sell,spread_slip=0.,idle=0.,explicit_cost=buy+sell,all_model_cost=buy+service+sell,fee_mode="NAV already net; no service charge" if nav_includes_fees else "constant pre-service NAV; service modeled separately")

def model():
 f=pd.read_csv(ROOT/"project/results_stage5/portfolio_data/market/511010_unadjusted.csv");price=float(f.loc[f.date.eq("2026-12-04"),"close"].iloc[0])
 prices={"511010":price}
 for code in ["159915","512890"]:
  f=pd.read_csv(ROOT/f"project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_{code}_raw.csv");prices[code]=float(f.loc[f.date.eq("2026-12-04"),"close"].iloc[0])
 rows=[]
 for cap in CAPITALS:
  for frac in FRACTIONS:
   budget=cap*frac
   for days in DAYS:
    for code,p in PRODUCTS.items():
     for discount in [1.,.1]:
      v=fund_cycle(budget,days,p['buy'],p['red'](days),p['service'],discount)
      rows.append(dict(code=code,label=p['label'],capital=cap,fraction=frac,budget=budget,days=days,discount=discount,fee_scenario="standard" if discount==1 else "hypothetical_10pct_of_standard",source=p['source'],**v))
    f=pd.read_csv(ROOT/"project/results_stage5/portfolio_data/market/511010_unadjusted.csv");price=float(f.loc[f.date.eq("2026-12-04"),"close"].iloc[0])
    for etf_code,etf_price in prices.items():
     for bp,floor in [(1,0),(3,5),(5,5),(10,5)]:
      v=etf(budget,etf_price,commission_bp=bp,slippage_bp=2,floor=floor)
      rows.append(dict(code=etf_code,label="ETF历史收盘快照",capital=cap,fraction=frac,budget=budget,days=days,discount=None,fee_scenario=f"{bp}bp_floor{floor}_slip2bp",source=("project/results_stage5/portfolio_data/market/511010_unadjusted.csv" if etf_code=="511010" else "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_"+etf_code+"_raw.csv"),quote_price=etf_price,paid=budget-v['idle_cash'],notional=v['notional'],invested=v['net_investment'],buy_cost=v['buy_cost'],hold_service=None,sell_cost=v['sell_cost'],spread_slip=v['slippage'],idle=v['idle_cash'],explicit_cost=v['total'],all_model_cost=v['total'],fee_mode="holding fee unknown; NAV not separately debited"))
 df=pd.DataFrame(rows)
 base={'000216':.006,'000217':.006,'050025':.008,'006075':.008,'007364':.002,'007365':.002}
 service={'000216':0.,'000217':.0035,'050025':0.,'006075':.0035,'007364':0.,'007365':.001}
 df['operating_fee_proxy']=float('nan');df['total_cost_proxy']=float('nan')
 for code,annual in base.items():
  mask=df.code.eq(code);net=df.loc[mask,'invested'];days=df.loc[mask,'days'];g=annual+service[code];loss=net*(1-(-g*days/365).map(math.exp));red_rates=days.map(PRODUCTS[code]['red']);df.loc[mask,'operating_fee_proxy']=loss;df.loc[mask,'total_cost_proxy']=df.loc[mask,'buy_cost']+loss+(net-loss)*red_rates
 df['operating_proxy_note']='hypothetical flat annual fee; ETF-link holdings may be exempt at link level and incur underlying fees; actual effective rate unknown'
 df['proxy_over_budget']=df.total_cost_proxy/df.budget;df['proxy_over_net']=df.total_cost_proxy/df.invested.where(df.invested>0);df['proxy_over_capital']=df.total_cost_proxy/df.capital;df['cost_over_budget']=df.all_model_cost/df.budget;df['cost_over_net']=df.all_model_cost/df.invested.where(df.invested>0);df['cost_over_capital']=df.all_model_cost/df.capital;df['allocation_error_over_capital']=(df.budget-df.invested)/df.capital;df['limitations']='only modeled commission/entry/redemption/slippage and incremental service; excludes management/custody, premium, taxes, real price movement and channel limits; not full investment cost';df['participation']=df.invested.gt(0).map({True:'theoretical_amount_only_channel_minimum_unverified',False:'cannot_buy_one_lot'});df.to_csv(OUT/"b2_3_cost_feasibility.csv.gz",index=False,encoding="utf-8-sig",compression="gzip");print("scenarios",len(df))
if __name__=="__main__":model()
