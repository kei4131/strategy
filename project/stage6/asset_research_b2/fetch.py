"""Download public unit and cumulative NAV, distributions; use fresh output dir."""
import argparse,hashlib,json
from datetime import datetime
from pathlib import Path
import akshare as ak
import pandas as pd

def main():
 p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);p.add_argument("--cutoff",default="2026-12-04");args=p.parse_args()
 args.out.mkdir(parents=True,exist_ok=True)
 if any(args.out.iterdir()): raise ValueError("output must be empty")
 log=[]
 for code in ["007364","511580","270048","510300","510500","159338","518880","513500","513100"]:
  for typ,name in [("单位净值走势","unit"),("累计净值走势","cum"),("分红送配详情","distribution")]:
   try:
    x=ak.fund_open_fund_info_em(symbol=code,indicator=typ)
    if name!="distribution":
     x.columns=["date","value"]+(["daily_growth_pct"] if len(x.columns)==3 else []);x=x[pd.to_datetime(x.date)<=pd.Timestamp(args.cutoff)]
    elif len(x):
     x.columns=["year","record_date","ex_date","distribution_per_10","pay_date"];x=x[pd.to_datetime(x.ex_date,errors="coerce")<=pd.Timestamp(args.cutoff)]
    else: x=pd.DataFrame(columns=["year","record_date","ex_date","distribution_per_10","pay_date"])
    f=args.out/f"{code}_{name}.csv";x.to_csv(f,index=False,encoding="utf-8-sig")
    log.append(dict(code=code,kind=name,rows=len(x),sha256=hashlib.sha256(f.read_bytes()).hexdigest(),source="AKShare fund_open_fund_info_em / Eastmoney",checked=datetime.now().isoformat(),version=ak.__version__))
   except Exception as e: log.append(dict(code=code,kind=name,error=repr(e)))
 (args.out/"retrieval.json").write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding="utf8")
 print("success",sum("rows" in x for x in log),"failed",sum("error" in x for x in log))
if __name__=="__main__":main()
