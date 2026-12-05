"""Historical replay and clearly labeled artificial stress scenarios."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path
import shutil

import numpy as np
import pandas as pd

from src.config import EXECUTION, ETF_CODES
from src.indicator import calculate_percentiles
from src.market_data import CALENDAR_NAME
from src.signal import mark_candidates
from stage2.analysis import drawdowns, metrics
from stage2.engine import build_signal_schedule, rotation_orders, simulate
from tracker.config import SHANGHAI
from tracker.research import compute
from tracker.store import Store, read_json, write_json
from tracker.update import update


EVENT = pd.Timestamp("2024-01-10")


def recovery(daily):
    nav = daily["nav"].to_numpy()
    times = daily["date"].reset_index(drop=True)
    dd = drawdowns(daily)
    trough = int(np.argmin(dd))
    if dd[trough] >= 0:
        return dict(peak_date=None, trough_date=None, recovery_date=None,
                    sessions_trough_to_recovery=None, sessions_peak_to_recovery=None,
                    recovery_observed=False, observed_sessions_after_trough=None)
    history = np.r_[daily["prior_close_nav"].iloc[0], nav[:trough + 1]]
    peak = np.flatnonzero(history == history.max())[-1] - 1
    later = np.flatnonzero(nav[trough + 1:] >= history.max())
    regained = trough + 1 + int(later[0]) if len(later) else None
    return dict(
        peak_date=times.iloc[peak] if peak >= 0 else None, trough_date=times.iloc[trough],
        recovery_date=times.iloc[regained] if regained is not None else None,
        sessions_trough_to_recovery=regained - trough if regained is not None else None,
        sessions_peak_to_recovery=regained - peak if regained is not None else None,
        recovery_observed=regained is not None, observed_sessions_after_trough=len(times) - trough - 1,
    )


def delay_orders(orders, market, sessions):
    delayed = []
    used_months = set()
    last = -1
    dates = pd.DatetimeIndex(market["date"])
    months = dates.to_period("M")
    possible = market["tradable"].to_numpy(bool)
    for _, order in orders.iterrows():
        first = max(dates.get_loc(order["date"]) + sessions, last + 1)
        for i in range(first, len(dates)):
            if possible[i] and months[i] not in used_months:
                row = order.copy()
                row["date"] = dates[i]
                delayed.append(row)
                last = i
                used_months.add(months[i])
                break
    return pd.DataFrame(delayed, columns=orders.columns)


def shock_market(market, loss, assets, *, event=EVENT):
    stressed = market.copy()
    for name in assets:
        stressed.loc[stressed["date"].gt(event), f"{name}_open"] *= 1 - loss
        stressed.loc[stressed["date"].ge(event), f"{name}_close"] *= 1 - loss
    return stressed


def halt_at_event(market, asset):
    altered = market.copy()
    i = altered.index[altered["date"].eq(EVENT)][0]
    altered.loc[i, "tradable"] = False
    mark = altered.loc[i - 1, f"{asset}_close"]
    altered.loc[i, [f"{asset}_open", f"{asset}_close"]] = mark
    return altered


def stress_cases(indices, market, baseline):
    current_rank = mark_candidates(calculate_percentiles(indices))
    schedule = build_signal_schedule(current_rank, market)
    displaced = {}
    for factor in (.65, 1.35):
        modified = indices.copy()
        modified.loc[modified["date"].between("2023-01-03", "2024-12-31"), "ratio"] *= factor
        displaced[factor] = build_signal_schedule(mark_candidates(calculate_percentiles(modified)), market)
    rows, paths, order_details = [], [], []
    for strategy, tilt in (("rotation_75", .75), ("rotation_100", 1.0)):
        frozen_daily, frozen_trades = baseline[strategy]
        orders = rotation_orders(schedule, tilt)
        baseline_nav = frozen_daily["nav"].iloc[-1]

        def append(case, kind, daily, trade, behavior):
            rows.append({
                "scenario": case, "category": kind, "strategy": strategy, "system_behavior": behavior,
                "delta_ending_nav_vs_frozen": daily["nav"].iloc[-1] - baseline_nav,
                **metrics(daily), **recovery(daily),
            })
            paths.append(daily[["date", "nav"]].assign(scenario=case, strategy=strategy, drawdown=drawdowns(daily)))
            order_details.append(trade.assign(scenario=case, strategy=strategy))

        append("baseline", "historical_path", frozen_daily, frozen_trades, "验证的历史输入和固定规则")
        append("observed_halts", "historical_path", frozen_daily, frozen_trades,
               "2021-02-08 与 2021-10-22 沿用停牌 ETF 前收估值，两日均无模拟成交")
        for delay in (1, 5, 10, 20):
            planned = delay_orders(orders, market, delay)
            daily, trades = simulate(market, planned)
            append(f"delay_{delay}", "historical_replay", daily, trades,
                   f"相对原定成交日多等 {delay} 个市场交易日，再检查两只可交易和成交月限额")
        for bps in (10, 20, 50):
            daily, trades = simulate(market, orders, replace(EXECUTION, commission_bps=bps, slippage_bps=0))
            append(f"cost_{bps}bps", "historical_replay", daily, trades, f"每边 {bps} bp，价格与目标不变")
        for loss in (.10, .20, .30):
            daily, trades = simulate(shock_market(market, loss, ("growth",)), orders)
            append(f"target_drop_{loss:.0%}", "artificial_price", daily, trades,
                   "2024-01-10 目标偏向创业板后的当日收盘一次性下移，后续同倍率")
            repeated = market
            for order in orders.itertuples(index=False):
                repeated = shock_market(repeated, loss, (order.reason,), event=order.date)
            daily, trades = simulate(repeated, orders)
            append(f"each_target_drop_{loss:.0%}", "artificial_price", daily, trades,
                   "每一笔原成交后对当时的目标 ETF 施加额外下跌，沿用原信号")
        daily, trades = simulate(shock_market(market, .20, ("growth", "dividend")), orders)
        append("both_drop_20%", "artificial_price", daily, trades, "2024-01-10 盘中两只 ETF 同时下移 20%")
        for factor, artificial in displaced.items():
            daily, trades = simulate(market, rotation_orders(artificial, tilt))
            append(f"persistent_ratio_x{factor}", "artificial_signal", daily, trades,
                   "2023-01-03 至 2024 年末持续乘倍率后逐日重算分位数；ETF 价格保留")
        halted = halt_at_event(market, "growth")
        delayed = delay_orders(orders, halted, 0)
        daily, trades = simulate(halted, delayed)
        append("hypothetical_halt_at_fill", "artificial_availability", daily, trades,
               "2024-01-10 创业板 ETF 停牌假设，仅其使用前收估值，目标延至两只可交易的会话")
        for i, original in orders.iterrows():
            remaining = orders.drop(i)
            remaining = remaining.loc[remaining["reason"].ne(remaining["reason"].shift())]
            daily, trades = simulate(market, remaining)
            append(f"omit_{original['date']:%Y-%m-%d}", "historical_replay", daily, trades,
                   f"忽略 {original['signal_date']:%Y-%m-%d} 信号，保留其余原事件与方向，去掉重复方向")
    return pd.DataFrame(rows), pd.concat(paths, ignore_index=True), pd.concat(order_details, ignore_index=True)


def observed_windows(baseline):
    periods = {
        "2020_first_quarter": ("2020-01-23", "2020-04-30"),
        "2022_first_four_months": ("2022-01-04", "2022-04-29"),
        "2024_national_day": ("2024-09-24", "2024-10-31"),
    }
    rows = []
    for strategy, (daily, _) in baseline.items():
        for label, (start, end) in periods.items():
            piece = daily.loc[daily["date"].between(start, end)]
            rows.append(dict(strategy=strategy, window=label, **metrics(piece), **recovery(piece)))
    return pd.DataFrame(rows)


class Outage:
    def calendar(self, destination):
        raise TimeoutError("第四阶段人工演练：公开行情连续超时")


class MissingQuote:
    def __init__(self, frozen):
        self.frozen = frozen

    def calendar(self, destination):
        shutil.copyfile(self.frozen / CALENDAR_NAME, destination / CALENDAR_NAME)

    def batch(self, start, end, destination):
        for code in ("399006", "H30269"):
            rows = pd.read_csv(self.frozen / f"{code}.csv")
            if code == "H30269":
                rows = rows.rename(columns={"date": "日期", "close": "收盘"})
            rows.to_csv(destination / f"{code}.csv", index=False)
        for code in ETF_CODES.values():
            path = self.frozen / f"etf_{code}_raw.csv"
            rows = pd.read_csv(path)
            if code == "512890":
                rows = rows.loc[rows["date"].ne(start)]
            rows.to_csv(destination / path.name, index=False)
            actions = f"etf_{code}_actions.csv"
            shutil.copyfile(self.frozen / actions, destination / actions)


def system_stresses(root: Path, seed: Path, frozen: Path):
    samples, logs = [], []
    latest_root = root / "outages"
    latest_root.mkdir()
    # Clone the approved runtime, leaving the actual tracker pointer undisturbed.
    manifest = read_json(frozen.parent / "manifest.json")
    write_json(latest_root / "CURRENT.json", {key: manifest[key] for key in ("id", "end_date", "updated_at")})
    shutil.copytree(frozen.parent, latest_root / "snapshots" / frozen.parent.name)
    latest = Store(latest_root, seed)
    before = (latest.root / "CURRENT.json").read_bytes()
    old_latest = compute(latest.active())
    staged = [
        update(latest, Outage(), now=datetime(2026, 12, day, 20, tzinfo=SHANGHAI))
        for day in range(7, 12)
    ]
    assert all(x["status"] == "error" for x in staged)
    assert (latest.root / "CURRENT.json").read_bytes() == before
    missing_store = Store(root / "missing", seed)
    old_seed = compute(missing_store.active())
    missing = update(missing_store, MissingQuote(frozen),
                     now=datetime(2026, 12, 4, 21, tzinfo=SHANGHAI))
    assert missing["status"] == "error" and "512890" in missing["message"]
    assert missing_store.active().id == "stage2"
    for scenario, store, previous, entries in (
        ("five_outages", latest, old_latest, staged), ("missing_512890", missing_store, old_seed, [missing]),
    ):
        active = store.active()
        research = compute(active)
        for strategy in ("rotation_75", "rotation_100"):
            daily = research.portfolios[strategy][0]
            before_nav = previous.portfolios[strategy][0]["nav"]
            np.testing.assert_array_equal(daily["nav"], before_nav)
            samples.append(dict(scenario=scenario, strategy=strategy, active_data_date=active.end_date,
                                blocked_requests=len(entries), delta_ending_nav_same_snapshot=daily["nav"].iloc[-1] - before_nav.iloc[-1],
                                **metrics(daily), **recovery(daily)))
        logs.extend({"scenario": scenario, **record} for record in entries)
    return pd.DataFrame(samples), logs
