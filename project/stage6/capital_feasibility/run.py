"""6.3.3-A single-tool feasibility. No live accounts, allocations, or strategy changes."""
from __future__ import annotations
from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING
from pathlib import Path
import argparse,hashlib,json,platform,sys
import numpy as np,pandas as pd

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"project/stage6/asset_research_b2"))
from costs_b23 import PRODUCTS as B23_PRODUCTS,fund_cycle

# Manager product summaries, published in 2026; channels and minimum remain unverified.
PRODUCTS=dict(B23_PRODUCTS)
PRODUCTS.update({
 "110026":dict(label="创业板ETF联接A",buy=.012,service=0,red=lambda d:.015 if d<7 else (.005 if d<30 else (.001 if d<180 else 0)),source="https://www.efunds.com.cn/Mobile/fund/110026.shtml"),
 "004744":dict(label="创业板ETF联接C",buy=0,service=.0025,red=lambda d:.015 if d<7 else 0,source="https://www.efunds.com.cn/Mobile/fund/004744.shtml")})

CAPITALS=(500,1000,1500,3000,5000,10000,30000,50000,100000,200000,500000)
WEIGHTS=(.05,.1,.15,.2,.25,.3,.5,1.)
DAYS=(6,7,29,30,90,180,365,730)
SOURCE={"511010":"project/results_stage5/portfolio_data/market/511010_unadjusted.csv","159915":"project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_159915_raw.csv","512890":"project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_512890_raw.csv"}
UNDERLYING={"511010":"bond_mid_gov","159915":"growth","512890":"dividend","007364":"bond_short_policy","007365":"bond_short_policy","000216":"gold","000217":"gold","050025":"us500","006075":"us500","110026":"growth","004744":"growth"}
D=lambda n:Decimal(str(n))

def etf_order(budget,price,commission_bp=3,floor=5,slip_bp=2):
 vals=[budget,price,commission_bp,floor,slip_bp]
 if not all(np.isfinite(float(v)) for v in vals) or budget<0 or price<=0 or min(commission_bp,floor,slip_bp)<0:raise ValueError("invalid input")
 B,P,r,m,s=map(D,vals); rate=r/D(10000); slip=s/D(10000); n=int((B/(P*100)).to_integral_value(rounding=ROUND_FLOOR))
 while n:
  value=P*100*n; fee=max(m,value*rate); slippage=value*slip
  if value+fee+slippage<=B:break
  n-=1
 if not n:return dict(lots=0,shares=0,notional=0.,commission=0.,slippage=0.,paid=0.,idle=float(B),sell_cost=0.,cycle_cost=0.)
 amount=P*100*n;fee=max(m,amount*rate);slippage=amount*slip;paid=amount+fee+slippage
 return dict(lots=n,shares=n*100,notional=float(amount),commission=float(fee),slippage=float(slippage),paid=float(paid),idle=float(B-paid),sell_cost=float(fee+slippage),cycle_cost=float(2*(fee+slippage)))

def first_lot(price,commission_bp=3,floor=5,slip_bp=2):
 if price<=0 or not np.isfinite(price):raise ValueError("invalid price")
 a=D(price)*100;r=D(commission_bp)/10000;s=D(slip_bp)/10000
 if min(commission_bp,floor,slip_bp)<0:raise ValueError("invalid cost")
 return float(a+max(D(floor),a*r)+a*s)

def economic_threshold(price,commission_bp,floor,slip_bp,threshold):
 if not all(np.isfinite(float(v)) for v in [price,commission_bp,floor,slip_bp,threshold]) or price<=0 or threshold<=0 or min(commission_bp,floor,slip_bp)<0:raise ValueError("invalid threshold inputs")
 unit=D(price)*100;r=D(commission_bp)/10000;s=D(slip_bp)/10000;t=D(threshold);m=D(floor)
 if t<2*(r+s):return None
 if t==2*(r+s):
  if m==0:return float(unit)
  if r==0:return None
  return float(unit*max(1,int((m/r/unit).to_integral_value(rounding=ROUND_CEILING))))
 lots=max(1,int((2*m/(t-2*s)/unit).to_integral_value(rounding=ROUND_CEILING))) if t>2*s else None
 if lots is None:return None
 value=unit*lots
 if 2*(max(m,value*r)+value*s)/value>t:return None
 return float(value)

def fund_scenario(budget,days,p,min_purchase=None,discount=1):
 if budget<0 or not np.isfinite(budget):raise ValueError("invalid budget")
 if budget==0:return dict(state="no_budget",invested=0.,cost=None,idle=0.)
 if any(p.get(k) is None for k in ("buy","red","service")):return dict(state="unknown_fee",invested=None,cost=None,idle=None)
 if min_purchase is None:return dict(state="unknown_minimum_or_channel",invested=None,cost=None,idle=None)
 if min_purchase<0:raise ValueError("invalid minimum")
 if budget<min_purchase:return dict(state="below_minimum",invested=0.,cost=0.,idle=budget)
 v=fund_cycle(budget,days,p["buy"],p["red"](days),p["service"],discount=discount);return dict(state="conditional_assumptions_not_admission",invested=v["invested"],cost=v["all_model_cost"],idle=0.)

def get_prices():
 d={}
 for code,path in SOURCE.items():
  df=pd.read_csv(ROOT/path); row=df.loc[df.date.eq("2026-12-04"),"close"]
  if len(row)!=1:raise ValueError("snapshot missing")
  d[code]=float(row.iloc[0])
 return d

def main(out):
 out.mkdir(parents=True,exist_ok=True)
 if any(out.iterdir()):raise ValueError("output must start empty")
 prices=get_prices();thresholds=[];rows=[]
 for code,price in prices.items():
  for multiplier in (.8,1.,1.2):
   p=price*multiplier
   for rate,floor,slip in [(1,0,0),(1,5,2),(3,5,2),(5,5,2),(10,5,2),(3,1,2),(3,5,5)]:
    C=first_lot(p,rate,floor,slip)
    for w in WEIGHTS:
     for tol in (.001,.002,.005,.01):thresholds.append(dict(asset_id=UNDERLYING[code],tool_id=code,price=p,price_multiplier=multiplier,commission_bp=rate,minimum_commission=floor,slip_bp=slip,weight=w,lot_notional=p*100,first_lot_cash=C,first_lot_total_capital=C/w,cycle_ratio_threshold=tol,economic_trade_notional=economic_threshold(p,rate,floor,slip,tol),assumption="roundtrip fixed price; excludes operating fees, spread and premium"))
     for P in CAPITALS:
      B=float(D(P)*D(w));v=etf_order(B,p,rate,floor,slip);amount=v["notional"];cost=v["cycle_cost"]
      rows.append(dict(asset_id=UNDERLYING[code],tool_id=code,tool_type="ETF",capital=P,weight=w,budget=B,price=p,price_multiplier=multiplier,commission_bp=rate,minimum_commission=floor,slip_bp=slip,minimum_lot=100,first_lot_cash=C,first_lot_total_capital=C/w,**v,budget_shortfall=B-amount,lot_indivisibility_idle=v["idle"],other_uninvested_assumed=0.,utilization=amount/B if B else None,idle_ratio=v["idle"]/B if B else None,buy_fee=v["commission"]+v["slippage"],cost_over_notional=cost/amount if amount else None,cost_over_budget=cost/B if B else None,cost_over_capital=cost/P if P else None,state="under_assumptions" if amount else "below_known_lot",source=SOURCE[code],caveat="independent cash budget; no actual account; fixed-price roundtrip; operating fee, spread and premium unmodeled"))
 pd.DataFrame(rows).to_csv(out/"etf_feasibility.csv.gz",index=False,compression="gzip")
 pd.DataFrame(thresholds).to_csv(out/"threshold_sensitivity.csv",index=False,encoding="utf-8-sig")
 fund=[]
 for code,p in PRODUCTS.items():
  for cap in CAPITALS:
   for w in WEIGHTS:
    for days in DAYS:
     for discount in (1.,.1):
      B=float(D(cap)*D(w));v=fund_scenario(B,days,p,None,discount);hyp=fund_cycle(B,days,p["buy"],p["red"](days),p["service"],discount)
      fund.append(dict(asset_id=UNDERLYING[code],tool_id=code,capital=cap,weight=w,budget=B,days=days,discount=discount,minimum_purchase="unknown",channel_minimum="unknown",actual_state=v["state"],conditional_net_investment=hyp["invested"],conditional_entry_fee=hyp["buy_cost"],conditional_exit_fee=hyp["sell_cost"],conditional_service_fee=hyp["hold_service"],conditional_modeled_cycle_cost=hyp["all_model_cost"],conditional_cost_over_net=hyp["all_model_cost"]/hyp["invested"],conditional_cost_over_budget=hyp["all_model_cost"]/B,conditional_cost_over_capital=hyp["all_model_cost"]/cap,conditional_utilization=hyp["invested"]/B,source=p["source"],caveat="hypothetical fee arithmetic only; minimum and channel unavailable; operation costs excluded"))
 pd.DataFrame(fund).to_csv(out/"fund_feasibility.csv.gz",index=False,compression="gzip")
 inputs=list(SOURCE.values())+["project/results_stage6/asset_research_b2/b2_3_tools.csv","project/results_stage6/asset_research_b2/b2_3_cost_feasibility.csv.gz","project/stage6/asset_research_b2/costs_b23.py","project/results_stage5/capital/capital_performance.csv"]
 manifest={"snapshot":"2026-12-04","python":platform.python_version(),"pandas":pd.__version__,"numpy":np.__version__,"inputs":[dict(path=f,sha256=hashlib.sha256((ROOT/f).read_bytes()).hexdigest()) for f in inputs],"code_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"etf_rows":len(rows),"fund_rows":len(fund),"threshold_rows":len(thresholds)}
 (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8");print("ETF",len(rows),"fund",len(fund),"threshold",len(thresholds))
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);main(p.parse_args().out)
