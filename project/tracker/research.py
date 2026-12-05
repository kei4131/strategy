"""Fixed research state and chart-ready historical portfolios."""

from dataclasses import dataclass

import pandas as pd

from src.config import CASH, ETF_SUSPENSIONS, GROWTH_TILT_WEIGHT, NO_SIGNAL
from src.indicator import calculate_percentiles
from src.market_data import load_calendar, load_etf_market, load_indices
from src.signal import mark_candidates
from stage2.analysis import drawdowns, metrics
from stage2.engine import build_signal_schedule, run_experiments

from .store import Snapshot


WEIGHT_COLS = ["growth_weight", "dividend_weight", "cash_weight"]


@dataclass
class Research:
    indicators: pd.DataFrame
    schedule: pd.DataFrame
    portfolios: dict
    state: dict
    index_audit: dict
    etf_audit: dict


def latest_state(indicators, schedule, portfolios):
    last = indicators.iloc[-1]
    plan = schedule.iloc[-1]
    daily, trades = portfolios["rotation_75"]
    weights = daily.iloc[-1][WEIGHT_COLS].tolist()
    target = {
        "growth": (GROWTH_TILT_WEIGHT, 1 - GROWTH_TILT_WEIGHT, 0),
        "dividend": (1 - GROWTH_TILT_WEIGHT, GROWTH_TILT_WEIGHT, 0),
        CASH: (0, 0, 1),
    }[plan.target_on_close]
    pending = schedule.loc[
        schedule["signal"].ne(NO_SIGNAL) & (
            schedule["planned_execution_date"].gt(last.date) | schedule["planned_execution_date"].isna()
        )
    ]
    pending_row = pending.iloc[-1] if not pending.empty else None
    return {
        "date": last.date, "growth_close": last.close_growth, "dividend_close": last.close_dividend,
        "ratio": last.ratio, "all": last.percentile_all, "recent": last.percentile_5y,
        "candidate": last.candidate, "streak": int(last.streak_days), "confirmed": bool(last.confirmed),
        "signal": plan.signal, "target_state": plan.target_on_close,
        "target_weights": target, "actual_weights": weights,
        "last_execution": trades["date"].iloc[-1] if len(trades) else pd.NaT,
        "last_rebalance": trades["date"].iloc[-1] if len(trades) > 1 else pd.NaT,
        "pending": pending_row is not None,
        "pending_date": pending_row.planned_execution_date if pending_row is not None else pd.NaT,
    }


def compute(snapshot: Snapshot):
    calendar = load_calendar(snapshot.data_dir)
    indices, index_audit = load_indices(snapshot.data_dir, calendar, end_date=snapshot.end_date)
    market, etf_audit = load_etf_market(calendar, snapshot.data_dir, end_date=snapshot.end_date)
    indicators = mark_candidates(calculate_percentiles(indices), include_streak=True)
    known_halts = pd.DatetimeIndex([day for days in ETF_SUSPENSIONS.values() for day in days])
    following = calendar[calendar > pd.Timestamp(snapshot.end_date)].difference(known_halts)
    schedule = build_signal_schedule(indicators, market, following_session=following[0] if len(following) else None)
    # The next known calendar session may be displayed as a plan. Only observed opens can be executed.
    observed_orders = schedule.assign(planned_execution_date=schedule["planned_execution_date"].where(
        schedule["planned_execution_date"].le(market["date"].iloc[-1])
    ))
    portfolios = run_experiments(market, observed_orders)
    return Research(indicators, schedule, portfolios, latest_state(indicators, schedule, portfolios),
                    index_audit, etf_audit)


def period_slice(daily, first, last):
    return daily.loc[daily["date"].between(pd.Timestamp(first), pd.Timestamp(last))].copy()


def comparison(portfolios, first, last):
    data, summary = {}, {}
    for key, (daily, _) in portfolios.items():
        window = period_slice(daily, first, last)
        if window.empty:
            continue
        window["relative_nav"] = window["nav"] / window["prior_close_nav"].iloc[0]
        window["drawdown"] = drawdowns(window)
        data[key] = window
        summary[key] = metrics(window)
    return data, summary
