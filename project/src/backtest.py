import numpy as np
import pandas as pd

from .config import CASH, EXECUTION, NO_SIGNAL, SESSIONS_PER_YEAR
from .signal import select_signals


TRADE_COLUMNS = [
    "signal_date", "date", "sell", "buy", "sell_notional", "buy_notional", "cost", "turnover"
]


def run_backtest(candidates, market, config=EXECUTION):
    """Input: confirmed index directions and ETF total-return OHLC. Output: daily NAV and fills."""
    study = candidates.merge(market, on="date", how="right", validate="one_to_one")
    if study.empty or study["candidate"].isna().any() or not study["date"].is_monotonic_increasing:
        raise ValueError("The ETF calendar must be sorted and covered by index candidates")
    signals = select_signals(study, check_execution_month=True)
    return simulate(signals, config)


def simulate(sessions, config=EXECUTION):
    if not (0 < config.initial_capital < np.inf) or not (
        config.commission_bps >= 0 and config.slippage_bps >= 0 and config.cost_rate < 1
    ):
        raise ValueError("Invalid starting capital or execution costs")
    position = CASH
    units = 0.0
    cash = previous_nav = config.initial_capital
    pending = NO_SIGNAL
    pending_date = None
    execute_on = pd.NaT
    daily, trades = [], []
    for day in sessions.itertuples(index=False):
        opened_into = NO_SIGNAL
        sell_notional = buy_notional = 0.0
        if day.date == execute_on:
            old_position = position
            if position != CASH:
                sell_notional = units * getattr(day, f"{position}_open")
                cash = sell_notional * (1 - config.cost_rate)
            pre_trade_nav = sell_notional if old_position != CASH else cash
            buy_notional = cash / (1 + config.cost_rate)
            position = opened_into = pending
            units = buy_notional / getattr(day, f"{position}_open")
            cash = 0.0
            cost = (sell_notional + buy_notional) * config.cost_rate
            turnover = (sell_notional + buy_notional) / pre_trade_nav
            trades.append((
                pending_date, day.date, old_position, position, sell_notional, buy_notional,
                cost, turnover,
            ))
            pending = NO_SIGNAL
            execute_on = pd.NaT
        else:
            cost = turnover = 0.0
        nav = cash if position == CASH else units * getattr(day, f"{position}_close")
        daily.append((position, opened_into, nav, nav / previous_nav - 1, cost, turnover))
        previous_nav = nav
        if day.signal != NO_SIGNAL:
            pending, pending_date = day.signal, day.date
            execute_on = day.planned_execution_date
    ledger = pd.DataFrame(daily, columns=[
        "position", "executed", "nav", "daily_return", "cost", "turnover",
    ], index=sessions.index)
    return pd.concat([sessions, ledger], axis=1), pd.DataFrame(trades, columns=TRADE_COLUMNS)


def buy_and_hold(market, direction, config=EXECUTION):
    """Buy once at the first open, using the same price, capital and cost convention."""
    nav_at_open = config.initial_capital / (1 + config.cost_rate)
    nav = nav_at_open * market[f"{direction}_close"] / market[f"{direction}_open"].iloc[0]
    returns = nav / nav.shift(fill_value=config.initial_capital) - 1
    return pd.DataFrame({
        "date": market["date"],
        "nav": nav,
        "daily_return": returns,
        "cost": np.r_[nav_at_open * config.cost_rate, np.zeros(len(nav) - 1)],
        "turnover": np.r_[nav_at_open / config.initial_capital, np.zeros(len(nav) - 1)],
        "executed": [direction] + [NO_SIGNAL] * (len(nav) - 1),
    })


def performance(daily):
    if daily.empty:
        raise ValueError("No sessions in the requested reporting period")
    returns = daily["daily_return"]
    years = len(daily) / SESSIONS_PER_YEAR
    equity = np.r_[1.0, (1 + returns).cumprod().to_numpy()]
    return {
        "start": str(daily["date"].iloc[0].date()),
        "end": str(daily["date"].iloc[-1].date()),
        "sessions": len(daily),
        "total_return": float(equity[-1] - 1),
        "annual_return": float(equity[-1] ** (1 / years) - 1),
        "max_drawdown": float(np.min(equity / np.maximum.accumulate(equity) - 1)),
        "annual_volatility": float(returns.std(ddof=1) * np.sqrt(SESSIONS_PER_YEAR)) if len(daily) > 1 else None,
        "gross_turnover": float(daily["turnover"].sum()),
        "annual_gross_turnover": float(daily["turnover"].sum() / years),
        "trades": int(daily["executed"].ne(NO_SIGNAL).sum()),
        "cost": float(daily["cost"].sum()),
        "ending_nav": float(daily["nav"].iloc[-1]),
    }
