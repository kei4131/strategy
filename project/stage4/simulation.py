"""Batch accounting and sparse event selection for robustness experiments."""

import numpy as np
import pandas as pd

from src.config import EXECUTION, SESSIONS_PER_YEAR
from stage2.engine import ORDER_COLUMNS


def date_metadata(market):
    dates = pd.DatetimeIndex(market["date"])
    months = np.asarray(dates.year * 12 + dates.month)
    tradable = market["tradable"].to_numpy(bool)
    nxt = np.full(len(dates), -1, dtype=int)
    known = -1
    for i in range(len(dates) - 1, -1, -1):
        nxt[i] = known
        if tradable[i]:
            known = i
    return dates, months, nxt


def events(candidate, streak, confirmation, metadata):
    """Emit only events that can fill inside this sample. Match stage2 month and direction rules."""
    _, months, nxt = metadata
    direction = previous_signal_month = previous_fill_month = position_from = -2
    selected = []
    for i in np.flatnonzero((streak >= confirmation) & (candidate != 0)):
        fill = nxt[i]
        tilt = candidate[i]
        if fill < 0 or i < position_from or tilt == direction or months[i] == previous_signal_month:
            continue
        if months[fill] == previous_fill_month:
            continue
        selected.append((int(i), int(fill), int(tilt)))
        direction, position_from = tilt, fill
        previous_signal_month, previous_fill_month = months[i], months[fill]
    return selected


def target_events(events_for_case, tilt):
    return [(execution, tilt if direction == 1 else 1 - tilt) for _, execution, direction in events_for_case]


def indexed_orders(market, target_schedule, template=None):
    dates = market["date"].reset_index(drop=True)
    rows = [
        (dates.iloc[i], pd.NaT if template is None else template[j],
         "growth" if target >= .5 else "dividend", target, 1 - target)
        for j, (i, target) in enumerate(target_schedule)
    ]
    return pd.DataFrame(rows, columns=ORDER_COLUMNS)


def simulate_many(market, schedules, config=EXECUTION, *, chunk_size=768):
    opens = market[["growth_open", "dividend_open"]].to_numpy(float)
    closes = market[["growth_close", "dividend_close"]].to_numpy(float)
    tradable = market["tradable"].to_numpy(bool)
    blocks = []
    for start in range(0, len(schedules), chunk_size):
        block = schedules[start:start + chunk_size]
        spec = np.full((len(market), len(block)), np.nan)
        for col, orders in enumerate(block):
            for i, weight in orders:
                if not 0 <= i < len(market) or not tradable[i] or not 0 <= weight <= 1:
                    raise ValueError("Batch schedule contains an invalid open or weight")
                if np.isfinite(spec[i, col]):
                    raise ValueError("Duplicate execution date")
                spec[i, col] = weight
        blocks.append(_block(opens, closes, spec, config))
    return pd.concat(blocks, ignore_index=True)


def _block(opens, closes, spec, config):
    n, cases = spec.shape
    capital = config.initial_capital
    fee_rate = config.cost_rate
    units = np.zeros((2, cases))
    cash = np.full(cases, capital)
    previous = peak = np.full(cases, capital)
    min_drawdown = np.zeros(cases)
    sum_return = np.zeros(cases)
    sum_squares = np.zeros(cases)
    costs = np.zeros(cases)
    count = np.zeros(cases, dtype=int)
    for op, cl, weights in zip(opens, closes, spec):
        use = np.flatnonzero(np.isfinite(weights))
        if use.size:
            old = units[:, use] * op[:, None]
            before = cash[use] + old.sum(axis=0)
            targets = np.array([weights[use], 1 - weights[use]])
            # Absolute changes equal the maximum over four sign choices.
            # Solve those four linear upper bounds for the same equity as stage2.
            asset_sum = old.sum(axis=0)
            asset_diff = old[0] - old[1]
            weight_diff = targets[0] - targets[1]
            equity = np.minimum.reduce((
                (before + fee_rate * asset_sum) / (1 + fee_rate),
                (before - fee_rate * asset_sum) / (1 - fee_rate),
                (before + fee_rate * asset_diff) / (1 + fee_rate * weight_diff),
                (before - fee_rate * asset_diff) / (1 - fee_rate * weight_diff),
            ))
            values = equity * targets
            changes = np.abs(values - old).sum(axis=0)
            live = changes > before * 1e-12
            filled = use[live]
            units[:, filled] = values[:, live] / op[:, None]
            cash[filled] = 0
            costs[filled] += fee_rate * changes[live]
            count[filled] += 1
        nav = cash + (units * cl[:, None]).sum(axis=0)
        change = nav / previous - 1
        sum_return += change
        sum_squares += change * change
        peak = np.maximum(peak, nav)
        min_drawdown = np.minimum(min_drawdown, nav / peak - 1)
        previous = nav
    if n <= 1:
        raise ValueError("Batch statistics require at least two sessions")
    std = np.sqrt(np.maximum(0, (sum_squares - sum_return * sum_return / n) / (n - 1)))
    sharpe = np.divide(sum_return / n * np.sqrt(SESSIONS_PER_YEAR), std,
                       out=np.full(cases, np.nan), where=std > 0)
    return pd.DataFrame({
        "ending_nav": previous,
        "total_return": previous / capital - 1,
        "cagr": (previous / capital) ** (SESSIONS_PER_YEAR / n) - 1,
        "max_drawdown": min_drawdown,
        "annual_volatility": std * np.sqrt(SESSIONS_PER_YEAR),
        "sharpe": sharpe,
        "executions": count,
        "rotations": np.maximum(count - 1, 0),
        "transaction_cost": costs,
    })
