"""B2-1: reusable slow source acquisition; existing files are immutable cache."""
import argparse,hashlib,json,time
from datetime import datetime
from io import StringIO
from pathlib import Path
import requests,pandas as pd,akshare as ak

def main():
 p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True);log=[]
 jobs=[("fred_SP500.csv","fred","SP500"),("fred_NASDAQ100.csv","fred","NASDAQ100"),("fred_DEXCHUS.csv","fred","DEXCHUS"),("sge_au9999.csv","sge","Au99.99"),("sina_sh000300.csv","sina","sh000300"),("sina_sh000905.csv","sina","sh000905"),("sina_sh000510.csv","sina","sh000510")]
 for filename,provider,symbol in jobs:
  dest=args.out/filename
  if dest.exists(): log.append(dict(file=filename,status="cached",sha256=hashlib.sha256(dest.read_bytes()).hexdigest()));continue
  try:
   if provider=="fred":
    for attempt in range(3):
     response=requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv",params={"id":symbol},timeout=25)
     if response.status_code<500 or attempt==2: break
     time.sleep(2**(attempt+1))
    if response.status_code==429: raise RuntimeError("rate limited: stopped")
    response.raise_for_status();x=pd.read_csv(StringIO(response.text));d="observation_date"
   elif provider=="sge": x=ak.spot_hist_sge(symbol=symbol);d="date"
   else: x=ak.index_zh_daily_sina(symbol=symbol);d="date"
   dates=pd.to_datetime(x[d]);x=x[dates.between("2010-01-01","2026-12-04")]; x.to_csv(dest,index=False,encoding="utf-8-sig")
   log.append(dict(file=filename,status="downloaded",rows=len(x),sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),checked=datetime.now().isoformat(),provider=provider))
  except Exception as e:
   log.append(dict(file=filename,status="error",error=repr(e)));print(filename,repr(e))
   if "rate" in str(e).lower() or "429" in str(e):break
  time.sleep(2)
 logfile=args.out/("fetch_log_"+datetime.now().strftime("%Y%m%d%H%M%S")+".json");logfile.write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding="utf8");print("items",len(log))
if __name__=="__main__":main()
