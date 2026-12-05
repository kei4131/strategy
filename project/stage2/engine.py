"""Two-ETF open execution and close-to-close accounting."""

import numpy as np
import pandas as pd

from src.config import EXECUTION, GROWTH_TILT_WEIGHT, NO_SIGNAL
from src.signal import select_signals


STRATEGIES = {
    "growth_hold": "159915 buy & hold",
    "dividend_hold": "512890 buy & hold",
    "equal_hold": "50/50 buy & hold",
    "rotation_100": "100% rotation",
    "rotation_75": "75/25 rotation",
}
FIXED_WEIGHTS = {"growth_hold": 1.0, "dividend_hold": 0.0, "equal_hold": 0.5}
ORDER_COLUMNS = [
    "date", "signal_date", "reason", "target_growth", "target_dividend",
]
TRADE_COLUMNS = ORDER_COLUMNS + [
    "pretrade_nav", "open_nav", "growth_change", "dividend_change", "buy_notional",
    "sell_notional", "cost", "turnover",
]


def build_signal_schedule(candidates, market, *, following_session=None):
    study = market[["date", "tradable"]].merge(candidates, on="date", validate="one_to_one")
    if len(study) != len(market):
        raise ValueError("An ETF date is missing a candidate")
    return select_signals(study, check_execution_month=True, following_session=following_session)


def rotation_orders(schedule, growth_share):
    signals = schedule.loc[
        schedule["signal"].ne(NO_SIGNAL) & schedule["planned_execution_date"].notna()
    ]
    weight = np.where(signals["signal"].eq("growth"), growth_share, 1 - growth_share)
    return pd.DataFrame({
        "date": signals["planned_execution_date"],
        "signal_date": signals["date"],
        "reason": signals["signal"],
        "target_growth": weight,
        "target_dividend": 1 - weight,
    }).reset_index(drop=True)


def initial_order(market, growth_weight, reason="benchmark_entry"):
    date = market.loc[market["tradable"], "date"].iloc[0]
    return pd.DataFrame([(date, pd.NaT, reason, growth_weight, 1 - growth_weight)], columns=ORDER_COLUMNS)


def rebalance(asset_values, cash, weights, cost_rate):
    """Solve post-fee NAV = pre-fee NAV - fee on every signed holding change."""
    capital = asset_values.sum() + cash
    low, high = 0.0, capital
    for _ in range(53):
        mid = (low + high) / 2
        if mid + cost_rate * np.abs(mid * weights - asset_values).sum() > capital:
            high = mid
        else:
            low = mid
    target = ((low + high) / 2) * weights
    changes = target - asset_values
    cost = cost_rate * np.abs(changes).sum()
    cash_after = capital - target.sum() - cost
    if abs(cash_after) < 1e-12 * capital:
        cash_after = 0.0
    return target, changes, cash_after, cost


def simulate(market, orders, config=EXECUTION):
    if market.empty:
        raise ValueError("No sessions to simulate")
    if not 0 <= config.cost_rate < 1 or not config.initial_capital > 0:
        raise ValueError("Invalid capital or cost")
    dates = pd.DatetimeIndex(market["date"])
    if dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError("Sessions must be unique and chronological")
    if orders["date"].duplicated().any() or not orders["date"].isin(dates).all():
        raise ValueError("Order dates must be unique ETF sessions")
    order_map = {item.date: item for item in orders.itertuples(index=False)}
    cash = previous_nav = config.initial_capital
    units = np.zeros(2)
    daily, trades = [], []
    for day in market.itertuples(index=False):
        open_prices = np.array([day.growth_open, day.dividend_open])
        close_prices = np.array([day.growth_close, day.dividend_close])
        asset_values = units * open_prices
        pretrade = asset_values.sum() + cash
        cost = turnover = 0.0
        executed = initial_entry = False
        order = order_map.get(day.date)
        if order is not None:
            if not day.tradable or (pd.notna(order.signal_date) and order.signal_date >= day.date):
                raise ValueError(f"Invalid execution on {day.date}")
            weights = np.array([order.target_growth, order.target_dividend])
            if not np.isfinite(weights).all() or (weights < 0).any() or weights.sum() > 1:
                raise ValueError("Invalid target weights")
            investment, changes, next_cash, cost = rebalance(asset_values, cash, weights, config.cost_rate)
            if np.abs(changes).sum() > pretrade * 1e-12:
                cash = next_cash
                units = investment / open_prices
                sold = -changes.clip(max=0).sum()
                bought = changes.clip(min=0).sum()
                turnover = (sold + bought) / pretrade
                trades.append((
                    day.date, order.signal_date, order.reason, *weights, pretrade, pretrade - cost,
                    *changes, bought, sold, cost, turnover,
                ))
                initial_entry = not np.any(asset_values)
                executed = True
            else:
                cost = 0.0
        closing_values = units * close_prices
        nav = closing_values.sum() + cash
        daily.append((
            day.date, previous_nav, pretrade, pretrade - cost, nav, nav / previous_nav - 1,
            cost, turnover, executed, initial_entry, *(closing_values / nav), cash / nav,
            pretrade - previous_nav, nav - (pretrade - cost),
        ))
        previous_nav = nav
    return pd.DataFrame(daily, columns=[
        "date", "prior_close_nav", "pretrade_nav", "open_nav", "nav", "daily_return",
        "cost", "turnover", "executed", "initial_entry", "growth_weight", "dividend_weight", "cash_weight",
        "overnight_pnl", "intraday_pnl",
    ]), pd.DataFrame(trades, columns=TRADE_COLUMNS)


def run_experiments(market, schedule):
    orders = {
        key: initial_order(market, weight) for key, weight in FIXED_WEIGHTS.items()
    }
    orders.update({
        "rotation_100": rotation_orders(schedule, 1.0),
        "rotation_75": rotation_orders(schedule, GROWTH_TILT_WEIGHT),
    })
    return {
        key: simulate(market, order_list) for key, order_list in orders.items()
    }
