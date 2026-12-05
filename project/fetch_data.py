import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import akshare as ak
import pandas as pd
import requests

from src.config import DATA_DIR, END_DATE, ETF_CODES, START_DATE
from src.market_data import CALENDAR_NAME, PRICE_COLUMNS, REPAIR_NAME, load_dated_csv


FUND_PAGES = "https://fundf10.eastmoney.com/fhsp_{code}.html"
ETF_SYMBOLS = {"159915": "sz159915", "512890": "sh512890"}
SPLIT_EFFECTIVE_DATES = {("512890", "2021-10-22"): "2021-10-25"}
TENCENT_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"


def index_snapshot():
    growth = ak.index_zh_daily_sina(symbol="sz399006")[["date", "close"]]
    dividend = ak.index_hist_csindex(
        symbol="H30269", start_date=START_DATE.replace("-", ""), end_date=END_DATE.replace("-", "")
    )[["日期", "收盘"]].set_axis(["date", "close"], axis=1)
    return {"399006.csv": growth, "H30269.csv": dividend}


def fund_actions(code, *, end_date=END_DATE, source_html=None):
    page = requests.get(FUND_PAGES.format(code=code), timeout=20)
    page.raise_for_status()
    if source_html is not None:
        source_html.write_bytes(page.content)
    tables = pd.read_html(StringIO(page.content.decode("utf-8")))
    dividends = next(t for t in tables if {"除息日", "每10份分红"} <= set(t.columns))
    splits = next(t for t in tables if {"拆分折算日", "拆分折算比例"} <= set(t.columns))
    actions = {}
    for date, payout in dividends[["除息日", "每10份分红"]].itertuples(index=False, name=None):
        if str(date).startswith("暂无分红信息"):
            continue
        date = pd.Timestamp(date).strftime("%Y-%m-%d")
        if START_DATE <= date <= end_date:
            row = actions.setdefault(date, [0.0, 1.0])
            row[0] += float(str(payout).strip().removesuffix("元").strip()) / 10
    for date, ratio in splits[["拆分折算日", "拆分折算比例"]].itertuples(index=False, name=None):
        if str(date).startswith("暂无"):
            continue
        date = pd.Timestamp(date).strftime("%Y-%m-%d")
        if START_DATE <= date <= end_date:
            effective = SPLIT_EFFECTIVE_DATES.get((code, date))
            if effective is None:
                raise ValueError(f"{code}: verify the first quote on the new share basis for {date}")
            if effective > end_date:
                continue
            old, new = str(ratio).split(":")
            row = actions.setdefault(effective, [0.0, 1.0])
            row[1] *= float(new) / float(old)
    rows = [(date, *actions[date]) for date in sorted(actions)]
    return pd.DataFrame(rows, columns=["date", "dividend_per_old_share", "shares_per_old_share"])


def etf_snapshot():
    calendar = ak.calendar_trade_date_hist_sina().rename(columns={"trade_date": "date"})
    calendar["date"] = pd.to_datetime(calendar["date"])
    frames = {CALENDAR_NAME: calendar.loc[calendar["date"].ge(START_DATE)]}
    for code in ETF_CODES.values():
        raw = ak.fund_etf_hist_sina(ETF_SYMBOLS[code])
        raw["date"] = pd.to_datetime(raw["date"])
        raw = raw.loc[raw["date"].between(START_DATE, END_DATE), ["date", *PRICE_COLUMNS, "volume"]]
        frames[f"etf_{code}_raw.csv"] = raw
        frames[f"etf_{code}_actions.csv"] = fund_actions(code)
    return frames


def tencent_supplement(data_dir):
    raw = load_dated_csv(data_dir / "etf_159915_raw.csv")
    rows = []
    symbol = ETF_SYMBOLS["159915"]
    for day in raw.index[raw["volume"].eq(0)]:
        date = day.strftime("%Y-%m-%d")
        end = (day + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        response = requests.get(
            TENCENT_URL, params={"param": f"{symbol},day,{date},{end},10,"}, timeout=20
        )
        response.raise_for_status()
        bars = response.json()["data"][symbol]["day"]
        match = [bar for bar in bars if bar[0] == date]
        if len(match) != 1:
            raise ValueError(f"Tencent did not supply a unique unadjusted bar for {date}")
        _, opening, closing, high, low, volume = match[0][:6]
        rows.append((date, opening, high, low, closing, float(volume) * 100))
    return {REPAIR_NAME: pd.DataFrame(rows, columns=["date", *PRICE_COLUMNS, "volume"])}


def main():
    parser = argparse.ArgumentParser(description="Download immutable snapshots of public market data")
    parser.add_argument("kind", choices=["index", "etf", "etf-repair"])
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    if args.kind == "index":
        filenames = ["399006.csv", "H30269.csv"]
    elif args.kind == "etf":
        filenames = [CALENDAR_NAME] + [
            f"etf_{code}_{kind}.csv" for code in ETF_CODES.values() for kind in ("raw", "actions")
        ]
    else:
        filenames = [REPAIR_NAME]
    manifest = args.data_dir / f"{args.kind}_snapshot.json"
    existing = [path for path in [manifest, *(args.data_dir / f for f in filenames)] if path.exists()]
    if existing:
        raise FileExistsError(f"Use a new --data-dir. Existing snapshot files: {existing}")
    if args.kind == "index":
        frames = index_snapshot()
        sources = {"399006": "AKShare index_zh_daily_sina", "H30269": "AKShare index_hist_csindex"}
    elif args.kind == "etf":
        frames = etf_snapshot()
        sources = {
            "quotes": "AKShare fund_etf_hist_sina",
            "calendar": "AKShare calendar_trade_date_hist_sina",
            "actions": FUND_PAGES,
        }
    else:
        frames = tencent_supplement(args.data_dir)
        sources = {"quotes": TENCENT_URL, "volume": "Tencent lots converted to shares"}
    if any(
        frame.empty for name, frame in frames.items()
        if not name.endswith("_actions.csv") and name != REPAIR_NAME
    ):
        raise ValueError("Received an empty market data response")
    args.data_dir.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for filename, frame in frames.items():
        path = args.data_dir / filename
        frame.to_csv(path, mode="x", index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        hashes[filename] = sha256(path.read_bytes()).hexdigest()
        print(f"{path.name}: {len(frame)} rows")
    with manifest.open("x", encoding="utf-8") as file:
        json.dump({
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "akshare_version": ak.__version__,
            "window_end": END_DATE,
            "sources": sources,
            "sha256": hashes,
        }, file, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
