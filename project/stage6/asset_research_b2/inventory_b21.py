"""B2-1 input inventory; count explicit missing values, not inferred holidays."""
from pathlib import Path
import hashlib,json
import pandas as pd
from quality_b21 import OUT,RAW,ROOT

def main():
 specs=[("沪深300","000300","sina_sh000300.csv","date","close","Sina price index","not investable index; prehistory not audited"),("中证500","000905","sina_sh000905.csv","date","close","Sina price index","not investable index; prehistory not audited"),("中证A500","000510","sina_sh000510.csv","date","close","Sina price index","pre-2024-09-23 backcast; not investable index"),("美元权益","SP500","fred_SP500.csv","observation_date","SP500","FRED S&P 500 price index","USD price only, no dividends"),("美元权益","NASDAQ100","fred_NASDAQ100.csv","observation_date","NASDAQ100","FRED Nasdaq100 price index","USD price only, no dividends"),("外汇","DEXCHUS","fred_DEXCHUS.csv","observation_date","DEXCHUS","US Federal Reserve/FRED","CNY per USD; New York noon; US holidays"),("黄金","Au99.99","sge_au9999.csv","date","close","SGE via AKShare","CNY/gram domestic spot quote; session timing requires verification")]
 rows=[]
 for cat,code,file,dc,vc,source,lim in specs:
  path=RAW/file;x=pd.read_csv(path); d=pd.to_datetime(x[dc],errors="coerce");v=pd.to_numeric(x[vc],errors="coerce"); valid=d.notna()&v.notna()&(v>0);
  rows.append(dict(category=cat,code=code,path=str(path.relative_to(ROOT)),source=source,basis=lim,first=d[valid].min().date(),last=d[valid].max().date(),rows=len(x),valid_rows=int(valid.sum()),explicit_missing=int(v.isna().sum()),duplicate_dates=int(d.duplicated().sum()),extreme_abs_return_gt_15pct=int(v[valid].pct_change().abs().gt(.15).sum()),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),status="仅可用于价格或净值描述；逐日独立核验不足",checked="2026-12-06",missing_rule="explicit blank only; no inferred holiday or interpolated quote"))
 for code in ["510300","510500","159338","518880","513500","513100","511580","007364","270048"]:
  path=RAW/f"{code}_unit.csv";x=pd.read_csv(path);d=pd.to_datetime(x.date);v=pd.to_numeric(x.value,errors="coerce");valid=d.notna()&v.notna()&(v>0)
  rows.append(dict(category="基金净值",code=code,path=str(path.relative_to(ROOT)),source="Eastmoney via AKShare",basis="raw NAV; actions in b2_1_corporate_actions.csv; not market transaction price",first=d[valid].min().date(),last=d[valid].max().date(),rows=len(x),valid_rows=int(valid.sum()),explicit_missing=int(v.isna().sum()),duplicate_dates=int(d.duplicated().sum()),extreme_abs_return_gt_15pct="see corrected fund quality",sha256=hashlib.sha256(path.read_bytes()).hexdigest(),status="已独立核验部分年度；其余日期内部一致性检查，独立核验不足" if code in ["007364","270048","518880","159338","513500","513100","511580","510300","510500"] else "存在未解决公司行动问题",checked="2026-12-06",missing_rule="calendar gaps unclassified; no interpolation"))
 pd.DataFrame(rows).to_csv(OUT/"b2_1_data_quality.csv",index=False,encoding="utf-8-sig")
 manifest=[]
 for path in sorted(RAW.glob("*")):
  if path.is_file():manifest.append(dict(path=str(path.relative_to(ROOT)),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
 (OUT/"b2_1_raw_hash_manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf8")
 print("inventory",len(rows),"hashed",len(manifest))
if __name__=="__main__": main()
