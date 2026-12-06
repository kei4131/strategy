"""Bounded public retrieval. Store provider payloads only in an external local cache."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

import requests

CSI = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
TENCENT = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
BANK = "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
NAV = "https://fund.eastmoney.com/pingzhongdata/"
H15 = "https://fred.stlouisfed.org/graph/fredgraph.csv"


def batches():
    yield [("h00300.json", CSI, {"indexCode": "H00300", "startDate": "20190101", "endDate": "20261204"})]
    yield [("gold_monthly.xlsx", BANK, {})]
    yield [("fx_tail.csv", H15, {"id": "DEXCHUS", "cosd": "2026-11-20", "coed": "2026-12-04"})]
    yield [(f"{code}.js", NAV+f"{code}.js", {}) for code in
           ("007365","000216","000217","050025","006075","460300","006131")]
    for code in ("510300", "518880", "513500"):
        yield [(f"{code}_{year}.json", TENCENT, {"param": f"sh{code},day,{year}-01-01,{end},500,"})
               for year, end in ((2019,"2020-12-31"), (2021,"2022-12-31"),
                                 (2023,"2024-12-31"), (2025,"2026-12-04"))]


def get_batch(batch, cache):
    log = []
    for filename, endpoint, params in batch:
        started = datetime.now(timezone.utc).isoformat()
        row = {"file": filename, "endpoint": endpoint, "params": params, "utc_clock": started,
               "redistribution": "local only; no bulk provider data in public release"}
        try:
            if (cache/filename).exists():
                payload = (cache/filename).read_bytes()
                row["status"] = "cached"
            else:
                response = requests.get(endpoint, params=params, timeout=14,
                                        headers={"User-Agent": "research-data-check/1.0"})
                row["http"] = response.status_code
                response.raise_for_status()
                payload = response.content
                if filename.endswith(".json"):
                    q = response.json()
                    if not q.get("data"):
                        raise ValueError("no data")
                    if endpoint == TENCENT and "day" not in q["data"]["sh"+filename[:6]]:
                        raise ValueError("no unadjusted day prices")
                elif filename.endswith(".js") and b"Data_netWorthTrend" not in payload:
                    raise ValueError("NAV script schema missing")
                elif filename.endswith(".xlsx") and not payload.startswith(b"PK"):
                    raise ValueError("expected XLSX container")
                elif filename.endswith(".csv") and not payload.startswith(b"observation_date,DEXCHUS"):
                    raise ValueError("FX CSV schema mismatch")
                (cache/filename).write_bytes(payload)
                row["status"] = "downloaded"
            row["capture_file_mtime_utc"] = datetime.fromtimestamp(
                (cache/filename).stat().st_mtime, timezone.utc).isoformat()
            row["sha256"] = hashlib.sha256(payload).hexdigest()
        except (requests.RequestException, ValueError, KeyError) as err:
            row["status"], row["detail"] = "unavailable", str(err)
            log.append(row)
            # Respect throttling and access denial.
            if row.get("http") in (401, 403, 429):
                break
            continue
        log.append(row)
        if endpoint == TENCENT or endpoint.startswith(NAV):
            time.sleep(1)
    return log


def retrieve(cache):
    cache.mkdir(parents=True, exist_ok=True)
    groups = list(batches())
    with ThreadPoolExecutor(max_workers=4) as pool:
        first = list(pool.map(lambda group: get_batch(group, cache), groups[:3]))
    events = [row for group in first for row in group]
    events.extend(get_batch(groups[3],cache))
    # Tencent uses one sequential queue across symbols.
    events.extend(get_batch([item for group in groups[4:] for item in group], cache))
    seen = {r["file"] for r in events}
    for group in groups:
        for name, endpoint, params in group:
            if name not in seen:
                events.append(dict(file=name, endpoint=endpoint, params=params, status="not_attempted_after_block",
                                   redistribution="local only"))
    (cache/"retrieval.json").write_text(json.dumps(events, indent=2), encoding="utf8")
    print(json.dumps({k: sum(x["status"] == k for x in events) for k in
                      ("cached", "downloaded", "unavailable", "not_attempted_after_block")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    retrieve(parser.parse_args().cache)
