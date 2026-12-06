"""Same-date USD index to CNY descriptive level; no stale FX filling."""
from quality_b21 import RAW,OUT
import pandas as pd

def main():
 fx=pd.read_csv(RAW/"fred_DEXCHUS.csv",parse_dates=["observation_date"]).rename(columns={"DEXCHUS":"cny_per_usd"})
 fx.cny_per_usd=pd.to_numeric(fx.cny_per_usd,errors="coerce")
 result=[]
 for name in ["SP500","NASDAQ100"]:
  z=pd.read_csv(RAW/f"fred_{name}.csv",parse_dates=["observation_date"]).rename(columns={name:"usd_level"});z.usd_level=pd.to_numeric(z.usd_level,errors="coerce")
  x=z.merge(fx,on="observation_date",how="inner").dropna(subset=["usd_level","cny_per_usd"]);x["cny_level"]=x.usd_level*x.cny_per_usd;x["asset"]=name;x["basis"]="price index times New York noon FX, date matched; not synchronized close, not total return";result.append(x)
 out=pd.concat(result,ignore_index=True);out.to_csv(OUT/"b2_1_us_price_cny_level.csv",index=False,encoding="utf-8-sig");print("rows",len(out))
if __name__=="__main__":main()
