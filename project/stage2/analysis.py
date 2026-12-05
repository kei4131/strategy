"""Consistent risk metrics and prespecified historical robustness panels."""

from dataclasses import replace

import numpy as np
import pandas as pd

from src.config import EXECUTION, HOLDOUT_START, SESSIONS_PER_YEAR, STRATEGY
from src.indicator import calculate_percentiles
from src.signal import mark_candidates

from .engine import (
    FIXED_WEIGHTS, build_signal_schedule, initial_order, rotation_orders, run_experiments, simulate,
)


SEED_DATES = ("2019-01-18", "2020-01-01", "2021-01-01", "2023-01-01", "2024-01-01", "2025-01-01")
RISK_FREE_ANNUAL = 0.0


def drawdowns(daily):
    equity = daily["nav"].to_numpy()
    peaks = np.maximum.accumulate(np.r_[daily["prior_close_nav"].iloc[0], equity])[1:]
    return equity / peaks - 1


def metrics(daily):
    if daily.empty:
        raise ValueError("Empty reporting period")
    n = len(daily)
    start_nav, end_nav = daily["prior_close_nav"].iloc[0], daily["nav"].iloc[-1]
    gross = end_nav / start_nav
    years = n / SESSIONS_PER_YEAR
    annual = gross ** (1 / years) - 1
    dd = drawdowns(daily)
    mdd = float(dd.min())
    underwater, longest = 0, 0
    for drawdown in dd:
        underwater = underwater + 1 if drawdown < 0 else 0
        longest = max(longest, underwater)
    returns = daily["daily_return"]
    vol = float(returns.std(ddof=1))
    risk_free_daily = (1 + RISK_FREE_ANNUAL) ** (1 / SESSIONS_PER_YEAR) - 1
    return {
        "start": daily["date"].iloc[0].date().isoformat(),
        "end": daily["date"].iloc[-1].date().isoformat(),
        "sessions": n,
        "start_nav": start_nav,
        "ending_nav": end_nav,
        "total_return": gross - 1,
        "cagr": annual,
        "max_drawdown": mdd,
        "annual_volatility": vol * np.sqrt(SESSIONS_PER_YEAR),
        "sharpe": float((returns.mean() - risk_free_daily) / vol * np.sqrt(SESSIONS_PER_YEAR)) if vol > 0 else np.nan,
        "calmar": annual / abs(mdd) if mdd < 0 else np.nan,
        "annual_turnover": float(daily["turnover"].sum() / years),
        "executions": int(daily["executed"].sum()),
        "rebalances": int((daily["executed"] & ~daily["initial_entry"]).sum()),
        "transaction_cost": float(daily["cost"].sum()),
        "max_drawdown_duration_sessions": longest,
    }


def periods(experiments):
    rows, yearly = [], []
    for strategy, (daily, _) in experiments.items():
        dates = daily["date"]
        for label, mask in {
            "full": dates.notna(),
            "pre_holdout": dates < HOLDOUT_START,
            "holdout": dates >= HOLDOUT_START,
            "2023_2024": dates.ge(HOLDOUT_START) & dates.lt("2025-01-01"),
            "2025_end": dates.ge("2025-01-01"),
        }.items():
            rows.append({"strategy": strategy, "period": label, **metrics(daily.loc[mask])})
        for year, piece in daily.groupby(dates.dt.year):
            yearly.append({"strategy": strategy, "year": year, **metrics(piece)})
    return pd.DataFrame(rows), pd.DataFrame(yearly)


def stage_contributions(experiments):
    """Boundary is the rebalance open before fees, so the prior stage keeps overnight P&L."""
    rows = []
    for strategy in ("rotation_100", "rotation_75"):
        daily, trades = experiments[strategy]
        date0 = daily["date"].iloc[0]
        previous_date = date0
        previous_label = "cash"
        opening = float(daily["prior_close_nav"].iloc[0])
        total_profit = float(daily["nav"].iloc[-1] - opening)
        for row in trades.itertuples(index=False):
            if row.date > previous_date:
                rows.append({
                    "strategy": strategy, "entry_date": previous_date, "exit_date": row.date,
                    "exit_mark": "open_before_cost", "state": previous_label,
                    "start_nav": opening, "end_nav": row.pretrade_nav,
                })
            previous_label = row.reason
            previous_date, opening = row.date, row.pretrade_nav
        rows.append({
            "strategy": strategy, "entry_date": previous_date, "exit_date": daily["date"].iloc[-1],
            "exit_mark": "final_close", "state": previous_label,
            "start_nav": opening, "end_nav": float(daily["nav"].iloc[-1]),
        })
        for stage in (item for item in rows if item["strategy"] == strategy):
            pnl = stage["end_nav"] - stage["start_nav"]
            stage["profit_cny"] = pnl
            stage["stage_return"] = stage["end_nav"] / stage["start_nav"] - 1
            stage["share_of_total_profit"] = pnl / total_profit if total_profit else np.nan
        group = [row for row in rows if row["strategy"] == strategy]
        np.testing.assert_allclose(sum(x["profit_cny"] for x in group), total_profit)
        np.testing.assert_allclose(
            np.prod([1 + x["stage_return"] for x in group]),
            daily["nav"].iloc[-1] / daily["prior_close_nav"].iloc[0],
        )
    return pd.DataFrame(rows)


def starting_dates(candidates, market, base_schedule):
    common_entry = rotation_orders(base_schedule, 1.0)["date"].iloc[0]
    rows = []
    for start in sorted({common_entry, *pd.to_datetime(SEED_DATES)}):
        subset = market.loc[market["date"].ge(start)].reset_index(drop=True)
        reset_schedule = build_signal_schedule(candidates, subset)
        for key, (daily, trades) in run_experiments(subset, reset_schedule).items():
            entry = trades["date"].iloc[0] if not trades.empty else pd.NaT
            rows.append({
                "scenario": "fresh_start", "requested_start": start, "strategy": key,
                "first_execution": entry, "cash_wait_sessions": int(daily["cash_weight"].eq(1).sum()),
                **metrics(daily),
            })
    subset = market.loc[market["date"].ge(common_entry)].reset_index(drop=True)
    for key, weight in {**FIXED_WEIGHTS, "rotation_100": None, "rotation_75": None}.items():
        if weight is None:
            orders = rotation_orders(base_schedule, 1.0 if key == "rotation_100" else 0.75)
            orders = orders.loc[orders["date"].ge(common_entry)]
        else:
            orders = initial_order(subset, weight)
        daily, trades = simulate(subset, orders)
        rows.append({
            "scenario": "synchronized_first_execution", "requested_start": common_entry, "strategy": key,
            "first_execution": trades["date"].iloc[0], "cash_wait_sessions": 0, **metrics(daily),
        })
    return pd.DataFrame(rows)


def skipped_events(market, base_schedule):
    rows = []
    for key, weight in (("rotation_100", 1.0), ("rotation_75", 0.75)):
        orders = rotation_orders(base_schedule, weight)
        baseline, _ = simulate(market, orders)
        base = metrics(baseline)
        for i, event in enumerate(orders.itertuples(index=False)):
            remaining = orders.drop(i)
            remaining = remaining.loc[remaining["reason"].ne(remaining["reason"].shift())]
            daily, _ = simulate(market, remaining)
            result = metrics(daily)
            rows.append({
                "strategy": key, "omitted_execution": event.date, "omitted_state": event.reason,
                "delta_cagr": result["cagr"] - base["cagr"], "delta_ending_nav": result["ending_nav"] - base["ending_nav"],
                **result,
            })
    return pd.DataFrame(rows)


def sensitivity(indices, market, base_schedule):
    setups = [
        ("baseline", STRATEGY, EXECUTION, False),
        ("window_1000", replace(STRATEGY, window=1000), EXECUTION, False),
        ("window_1500", replace(STRATEGY, window=1500), EXECUTION, False),
        ("confirm_3", replace(STRATEGY, confirmation_days=3), EXECUTION, False),
        ("confirm_7", replace(STRATEGY, confirmation_days=7), EXECUTION, False),
        ("narrow", replace(STRATEGY, growth_all=.08, growth_recent=.12, dividend_all=.92, dividend_recent=.88), EXECUTION, False),
        ("wide", replace(STRATEGY, growth_all=.12, growth_recent=.18, dividend_all=.88, dividend_recent=.82), EXECUTION, False),
        ("includes_today", replace(STRATEGY, include_today=True), EXECUTION, False),
        ("zero_cost", STRATEGY, replace(EXECUTION, commission_bps=0, slippage_bps=0), False),
        ("double_cost", STRATEGY, replace(EXECUTION, commission_bps=6, slippage_bps=4), False),
        ("initial_50_50", STRATEGY, EXECUTION, True),
    ]
    rows = []
    for label, rules, execution, seed_equal in setups:
        if rules == STRATEGY:
            schedule = base_schedule
        else:
            ranks = calculate_percentiles(indices, rules.window, include_today=rules.include_today)
            schedule = build_signal_schedule(mark_candidates(ranks, rules), market)
        for key, weight in (("rotation_100", 1.0), ("rotation_75", 0.75)):
            orders = rotation_orders(schedule, weight)
            if seed_equal:
                orders = pd.concat([initial_order(market, 0.5, "experimental_seed"), orders], ignore_index=True)
            daily, _ = simulate(market, orders, execution)
            for period, sample in [("full", daily), ("holdout", daily.loc[daily["date"].ge(HOLDOUT_START)])]:
                rows.append({
                    "scenario": label, "strategy": key, "period": period, "window": rules.window,
                    "confirmation_days": rules.confirmation_days, "include_today": rules.include_today,
                    "growth_all": rules.growth_all, "growth_recent": rules.growth_recent,
                    "dividend_all": rules.dividend_all, "dividend_recent": rules.dividend_recent,
                    "one_way_cost_bps": 10_000 * execution.cost_rate, "initial_equal_weight": seed_equal,
                    **metrics(sample),
                })
    return pd.DataFrame(rows)
