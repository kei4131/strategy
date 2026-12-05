"""Acquire dated historical research inputs, without touching project snapshots."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4

import akshare as ak
import pandas as pd
import requests

from tracker.config import SHANGHAI

from .config import CUTOFF


TENCENT = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
EASTMONEY = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
OHLCV = ["date", "open", "close", "high", "low", "volume"]


def public_json(url, params):
    for _ in range(3):
        try:
            r = requests.get(url, params=params, timeout=20)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as error:
            last_error = error
    raise last_error


def eastmoney(symbol, first, last):
    obj = public_json(EASTMONEY, {
        "secid": f"2.{symbol}", "klt": 101, "fqt": 0, "beg": first.replace("-", ""),
        "end": last.replace("-", ""), "lmt": 550,
        "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f52,f53,f54,f55,f56",
    })
    payload = obj.get("data")
    if not payload or payload["code"] != symbol:
        raise ValueError(f"Eastmoney returned no matching identifier for {symbol}")
    return pd.DataFrame([r.split(",") for r in payload["klines"]], columns=OHLCV)


def tencent_chunk(symbol, adjustment, first, last):
    obj = public_json(TENCENT, {"param": f"{symbol},day,{first},{last},640,{adjustment}"})
    data = obj.get("data")
    record = data.get(symbol, {}) if isinstance(data, dict) else {}
    mode = f"{adjustment}day" if adjustment else "day"
    bars = record.get(mode)
    if not bars and adjustment:
        # Tencent may label unchanged historical bars as plain day in an adjusted request.
        bars = record.get("day")
    if not bars:
        raise ValueError(f"Tencent returned no usable daily bars for {symbol} {first}–{last}")
    return pd.DataFrame([row[:6] for row in bars], columns=OHLCV)


def date_ranges(start, end, years):
    start, end = map(pd.Timestamp, (start, end))
    for year in range(start.year, end.year + 1, years):
        left = max(start, pd.Timestamp(f"{year}-01-01"))
        right = min(end, pd.Timestamp(f"{year + years - 1}-12-31"))
        yield left.date().isoformat(), right.date().isoformat()


def fetch_eastmoney(folder):
    def collect(period):
        try:
            return eastmoney("H30269", *period), None
        except Exception as error:
            return None, f"{period[0]}–{period[1]} {type(error).__name__}: {error}"

    spans = list(date_ranges("2013-12-19", CUTOFF, 2))
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(collect, spans))
    frames = [data for data, _ in results if data is not None]
    if frames:
        frame = pd.concat(frames).sort_values("date")
        if frame["date"].duplicated().any():
            raise ValueError("Eastmoney returned duplicate dates")
        frame.to_csv(folder / "em_H30269.csv", index=False)
    return {"provider": "东方财富", "symbol": "2.H30269", "errors": [error for _, error in results if error]}


def fetch_tradingview(folder):
    """Archive the public delayed chart if its server returns the requested symbol."""
    from websockets.sync.client import connect

    symbol = "SSE:H30269"
    endpoint = "wss://data.tradingview.com/socket.io/websocket?from=symbols%2FSSE-H30269%2F"
    session = "cs_" + uuid4().hex[:12]
    with connect(endpoint, origin="https://www.tradingview.com", open_timeout=10, close_timeout=3) as ws:
        def send(key, *args):
            message = json.dumps({"m": key, "p": args}, separators=(",", ":"))
            ws.send(f"~m~{len(message)}~m~{message}")

        send("set_auth_token", "unauthorized_user_token")
        send("chart_create_session", session, "")
        send("resolve_symbol", session, "symbol_1", "=" + json.dumps(
            {"symbol": symbol, "adjustment": "splits", "session": "regular"}, separators=(",", ":"),
        ))
        send("create_series", session, "s1", "s1", "symbol_1", "1D", 3300, "")
        deadline, matched = monotonic() + 20, False
        while monotonic() < deadline:
            reply = ws.recv(timeout=5)
            if "~h~" in reply and "{" not in reply:
                ws.send(reply)
                continue
            for part in re.split(r"~m~\d+~m~", reply):
                if not part.startswith("{"):
                    continue
                payload = json.loads(part)
                kind = payload.get("m")
                if kind == "symbol_resolved":
                    desc = payload["p"][2]
                    matched = symbol in (desc.get("pro_name"), desc.get("full_name"))
                if kind == "timescale_update" and matched:
                    bars = payload["p"][1].get("s1", {}).get("s", [])
                    if len(bars) >= 20:
                        frame = pd.DataFrame([r["v"][:6] for r in bars],
                                             columns=["time", "open", "high", "low", "close", "volume"])
                        frame["date"] = pd.to_datetime(frame.pop("time"), unit="s", utc=True).dt.tz_convert(
                            "Asia/Shanghai",
                        ).dt.strftime("%Y-%m-%d")
                        frame = frame.loc[frame["date"].le(CUTOFF)].sort_values("date")
                        if frame.empty or frame["date"].duplicated().any():
                            raise ValueError("TradingView returned empty or duplicate dates")
                        frame.to_csv(folder / "tv_H30269.csv", index=False)
                        return
    raise ValueError("TradingView did not return usable public H30269 bars")


def run(folder):
    folder.mkdir(parents=True, exist_ok=False)
    specs = {
        "cni_399006": ("国证指数", "399006", "2010-06-01", "", 2),
        "cni_399606": ("国证指数", "399606", "2010-06-01", "", 2),
        "csi_H30269": ("中证指数", "H30269", "2005-12-30", "", 1),
        "csi_H20269": ("中证指数", "H20269", "2005-12-30", "", 1),
        "tx_399006": ("腾讯行情", "sz399006", "2010-06-01", "", 2),
        "tx_159915": ("腾讯行情", "sz159915", "2014-01-02", "", 2),
        "tx_512890": ("腾讯行情", "sh512890", "2019-01-18", "", 2),
        "tx_159915_hfq": ("腾讯行情", "sz159915", "2019-01-18", "hfq", 2),
        "tx_512890_hfq": ("腾讯行情", "sh512890", "2019-01-18", "hfq", 2),
    }

    def retrieve(task):
        name, provider, symbol, adjustment, first, last = task
        try:
            if provider == "腾讯行情":
                table = tencent_chunk(symbol, adjustment, first, last)
            else:
                query = ak.index_hist_csindex if provider == "中证指数" else ak.index_hist_cni
                table = query(symbol, first.replace("-", ""), last.replace("-", "")).rename(columns={
                    "日期": "date", "收盘": "close", "收盘价": "close",
                    "开盘": "open", "开盘价": "open", "最高": "high", "最高价": "high",
                    "最低": "low", "最低价": "low",
                })
                if table.empty:
                    raise ValueError("Provider returned an empty segment")
                table = table[["date", "open", "high", "low", "close"]]
            table["date"] = pd.to_datetime(table["date"], errors="raise")
            return name, table.loc[table["date"].between(first, last)], None
        except Exception as error:
            return name, None, f"{first}–{last} {type(error).__name__}: {error}"

    tasks = [(name, provider, symbol, adjustment, first, last)
             for name, (provider, symbol, start, adjustment, span) in specs.items()
             for first, last in date_ranges(start, CUTOFF, span)]
    sources = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(retrieve, tasks))
    series = {
        name: [table for key, table, _ in responses if key == name and table is not None]
        for name in specs
    }
    errors = {name: [error for key, _, error in responses if key == name and error] for name in specs}
    for name, chunks in series.items():
        sources[name] = {"provider": specs[name][0], "symbol": specs[name][1], "errors": errors[name]}
        if chunks:
            merged = pd.concat(chunks).sort_values("date")
            if merged["date"].duplicated().any():
                raise ValueError(f"Duplicate quote dates from {name}")
            merged.to_csv(folder / f"{name}.csv", index=False, date_format="%Y-%m-%d")
    sources["em_H30269"] = fetch_eastmoney(folder)
    sources["tv_H30269"] = {"provider": "TradingView", "symbol": "SSE:H30269", "errors": []}
    try:
        fetch_tradingview(folder)
    except Exception as error:
        sources["tv_H30269"]["errors"].append(f"{type(error).__name__}: {error}")
    cal = ak.calendar_trade_date_hist_sina().rename(columns={"trade_date": "date"})
    cal.to_csv(folder / "calendar_full.csv", index=False)
    sources["calendar_full"] = {"provider": "新浪交易日历", "errors": []}
    for name, record in sources.items():
        path = folder / f"{name}.csv"
        if path.exists():
            frame = pd.read_csv(path, usecols=["date"])
            record.update(rows=len(frame), start=frame["date"].min(), end=frame["date"].max(),
                          sha256=sha256(path.read_bytes()).hexdigest())
        print(name, record, flush=True)
    (folder / "manifest.json").write_text(json.dumps({
        "acquired_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "end_date": CUTOFF, "akshare": ak.__version__, "sources": sources,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output-dir", type=Path, required=True)
    run(cli.parse_args().output_dir)


if __name__ == "__main__":
    main()
