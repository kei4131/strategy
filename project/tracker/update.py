"""Fetch, validate and atomically activate only complete market snapshots."""

from datetime import datetime, timedelta
import shutil
import subprocess
import sys
from uuid import uuid4

from filelock import FileLock, Timeout
import numpy as np
import pandas as pd

from src.config import ETF_CODES, ETF_SUSPENSIONS, ROOT, START_DATE
from src.market_data import (
    CALENDAR_NAME, PRICE_COLUMNS, REPAIR_NAME, date_strings, load_calendar, load_dated_csv,
    load_etf_market, load_indices,
)

from .config import FINAL_BAR_AFTER, MAX_NEW_CLOSE_MOVE, NETWORK_TIMEOUT_SECONDS, SHANGHAI
from .store import Store, timestamp


INDEX_FILES = {"399006.csv": {"date": "date", "close": "close"}, "H30269.csv": {"日期": "date", "收盘": "close"}}


class PublicProvider:
    @staticmethod
    def _run(mode, destination, *args):
        try:
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-B", "-m", "tracker.provider", mode, str(destination), *args],
                cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace",
                timeout=NETWORK_TIMEOUT_SECONDS, check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError(f"{mode} 行情请求超过 {NETWORK_TIMEOUT_SECONDS} 秒") from error
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"行情子进程退出码 {result.returncode}")

    def calendar(self, destination):
        self._run("calendar", destination)

    def batch(self, start, end, destination):
        self._run("batch", destination, "--first", start, "--last", end)


def latest_closed_date(now=None):
    local = datetime.now(SHANGHAI) if now is None else now.astimezone(SHANGHAI)
    return local.date() if local.time() >= FINAL_BAR_AFTER else local.date() - timedelta(days=1)


def read_batch(path, columns, start, end):
    frame = pd.read_csv(path).loc[:, list(columns)].rename(columns=columns)
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="raise")
    if frame["date"].isna().any():
        raise ValueError(f"{path.name} 含空日期")
    frame = frame.loc[frame["date"].between(start, end)]
    if frame["date"].duplicated().any():
        raise ValueError(f"{path.name} 含重复日期")
    return frame.sort_values("date").set_index("date")


def append_part(incoming, existing_path, old_end, target_path):
    existing = load_dated_csv(existing_path).loc[:old_end]
    if incoming.empty:
        joined = existing
    elif existing.empty:
        joined = incoming
    else:
        joined = pd.concat([existing, incoming])
    joined.to_csv(target_path, encoding="utf-8-sig", date_format="%Y-%m-%d")


def compare_actions(source, original, old_end, name):
    old = original.loc[:old_end]
    refreshed = source.loc[:old_end]
    if not old.index.equals(refreshed.index) or not np.allclose(old.to_numpy(float), refreshed.to_numpy(float)):
        raise ValueError(f"{name} 的已归档公司行动存在修订，需要核验")


def validate_calendar(fresh, prior, covered_through, as_of):
    if fresh.empty or fresh[-1] < as_of:
        raise ValueError("交易日历未覆盖请求日期")
    known = prior[(prior >= START_DATE) & (prior <= covered_through)]
    refreshed = fresh[(fresh >= START_DATE) & (fresh <= covered_through)]
    if not known.equals(refreshed):
        raise ValueError("新交易日历与已归档交易日不一致")
    return fresh[(fresh > covered_through) & (fresh <= as_of)]


def check_new_dates(incoming, expected, name):
    missing = expected.difference(incoming.index)
    extra = incoming.index.difference(expected)
    if len(missing) or len(extra):
        raise ValueError(f"{name} 日期不完整。缺失 {date_strings(missing)}，多余 {date_strings(extra)}")


def prepare_bundle(raw_dir, pending, snapshot, calendar, required):
    first, end = required[0], required[-1]
    old_end = pd.Timestamp(snapshot.end_date)
    notes = {"added_sessions": date_strings(required), "added_rows": {}, "ignored_index_dates": []}
    for filename, columns in INDEX_FILES.items():
        incoming = read_batch(raw_dir / filename, columns, first, end)
        if filename == "H30269.csv":
            notes["ignored_index_dates"] = date_strings(incoming.index.difference(required))
            incoming = incoming.loc[incoming.index.intersection(required)]
        check_new_dates(incoming, required, filename)
        append_part(incoming, snapshot.data_dir / filename, old_end, pending / filename)
        notes["added_rows"][filename] = len(incoming)

    ohlcv = {name: name for name in ["date", *PRICE_COLUMNS, "volume"]}
    for code in ETF_CODES.values():
        filename = f"etf_{code}_raw.csv"
        incoming = read_batch(raw_dir / filename, ohlcv, first, end)
        known_halts = pd.DatetimeIndex(ETF_SUSPENSIONS.get(code, ()))
        check_new_dates(incoming, required.difference(known_halts), filename)
        append_part(incoming, snapshot.data_dir / filename, old_end, pending / filename)
        notes["added_rows"][filename] = len(incoming)

        filename = f"etf_{code}_actions.csv"
        refreshed = load_dated_csv(raw_dir / filename)
        original = load_dated_csv(snapshot.data_dir / filename)
        compare_actions(refreshed, original, old_end, filename)
        append_part(refreshed.loc[first:end], snapshot.data_dir / filename, old_end, pending / filename)

    for filename in (CALENDAR_NAME, REPAIR_NAME):
        source = raw_dir if filename == CALENDAR_NAME else snapshot.data_dir
        shutil.copyfile(source / filename, pending / filename)

    _, index_audit = load_indices(pending, calendar, end_date=end)
    _, etf_audit = load_etf_market(calendar, pending, end_date=end)
    groups = {**index_audit["index_large_daily_moves"], **{
        code: detail["adjusted_large_daily_moves"] for code, detail in etf_audit.items()
    }}
    warnings = {
        label: {day: move for day, move in moves.items() if day > snapshot.end_date}
        for label, moves in groups.items()
    }
    notes["warnings"] = {label: moves for label, moves in warnings.items() if moves}
    for label, moves in notes["warnings"].items():
        for day, move in moves.items():
            if label != "ratio" and abs(move) > MAX_NEW_CLOSE_MOVE:
                raise ValueError(f"{label} {day} 单日收益变动 {move:+.2%}，需要核验")
    return notes


def update(store=None, provider=None, *, as_of=None, now=None):
    store = store if store is not None else Store()
    provider = provider if provider is not None else PublicProvider()
    attempt_id = uuid4().hex
    started_at = timestamp()
    raw = store.prepare(attempt_id)
    result = {"id": attempt_id, "started_at": started_at}
    try:
        with FileLock(store.root / "update.lock", timeout=0):
            current = store.active()
            result.update(previous_date=current.end_date, data_date=current.end_date)
            closed = pd.Timestamp(latest_closed_date(now))
            limit = pd.Timestamp(as_of) if as_of is not None else closed
            if limit > closed or limit != limit.normalize():
                raise ValueError("所选日期尚未达到完整日线的收盘确认时间")
            result["requested_date"] = limit.date().isoformat()
            if limit <= pd.Timestamp(current.end_date):
                result.update(status="unchanged", message="当前快照已覆盖请求日期")
            else:
                provider.calendar(raw)
                cal = load_calendar(raw)
                required = validate_calendar(cal, load_calendar(current.data_dir),
                                             pd.Timestamp(current.end_date), limit)
                if required.empty:
                    result.update(status="unchanged", message="所选区间无新增交易日")
                else:
                    first, end = date_strings([required[0], required[-1]])
                    provider.batch(first, end, raw)
                    pending = raw / "candidate" / "data"
                    pending.mkdir(parents=True)
                    diagnostics = prepare_bundle(raw, pending, current, cal, required)
                    active = store.publish(pending, attempt_id, end, diagnostics)
                    result.update(status="updated", data_date=active.end_date, snapshot=active.id,
                                  message=f"已通过校验并追加 {len(required)} 个交易日", diagnostics=diagnostics)
    except Timeout:
        result.update(status="busy", message="另一个数据更新正在运行")
    except Exception as error:
        result.update(status="error", message=f"{type(error).__name__}: {error}")
    result["finished_at"] = timestamp()
    store.log(result)
    return result
