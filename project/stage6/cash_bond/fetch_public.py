"""Fetch public, cutoff-limited raw series for the 6.3.2-B1 study only."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import time

import akshare as ak
import pandas as pd


def fetch(out: Path) -> None:
    if out.exists() and any(out.iterdir()):
        raise ValueError("raw output directory must be empty; keep prior snapshots immutable")
    out.mkdir(parents=True, exist_ok=True)
    log: list[dict] = []
    frames: list[pd.DataFrame] = []
    for year in range(2018, 2027):
        start = f"{year}0101"
        end = f"{year}1231" if year < 2026 else "20261204"
        try:
            df = ak.bond_china_yield(start, end)
            rows = len(df)
            gov = df.loc[df.iloc[:, 0].astype(str).eq("中债国债收益率曲线")].copy()
            gov = gov.rename(columns={"日期": "date", "1年": "gov_1y_pct", "5年": "gov_5y_pct", "10年": "gov_10y_pct"})
            gov = gov[["date", "gov_1y_pct", "gov_5y_pct", "gov_10y_pct"]]
            frames.append(gov)
            log.append(dict(dataset="chinabond_government_yield", start=start, end=end, raw_rows=rows, selected_rows=len(gov), status="ok"))
        except Exception as exc:
            log.append(dict(dataset="chinabond_government_yield", start=start, end=end, status="error", reason=repr(exc)))
        time.sleep(0.3)
    if frames:
        result = pd.concat(frames, ignore_index=True)
        result["date"] = pd.to_datetime(result.date)
        result = result.drop_duplicates("date", keep="first").sort_values("date")
        result = result.loc[result.date.le(pd.Timestamp("2026-12-04"))]
        result.to_csv(out / "chinabond_gov_yield_2018_2026.csv", index=False, encoding="utf-8-sig")
    for code in ("006646",):
        try:
            df = ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势")
            df = df.iloc[:, :2].copy()
            df.columns = ["date", "unit_nav"]
            df["date"] = pd.to_datetime(df.date)
            df = df.loc[df.date.le(pd.Timestamp("2026-12-04"))].sort_values("date")
            df.to_csv(out / f"{code}_unit_nav_eastmoney.csv", index=False, encoding="utf-8-sig")
            log.append(dict(dataset=f"{code}_unit_nav_eastmoney", status="ok", selected_rows=len(df), first=str(df.date.min().date()), last=str(df.date.max().date())))
        except Exception as exc:
            log.append(dict(dataset=f"{code}_unit_nav_eastmoney", status="error", reason=repr(exc)))
    (out / "retrieval.json").write_text(json.dumps({"queried_at": datetime.now().astimezone().isoformat(), "akshare": ak.__version__, "records": log, "urls": {"yields": "https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery", "fund_nav": "https://fund.eastmoney.com/pingzhongdata/006646.js"}}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(log, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    fetch(parser.parse_args().out)
