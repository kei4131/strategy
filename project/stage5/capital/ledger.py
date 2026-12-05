"""Unadjusted-price share ledger, with corporate actions and actual order counts."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from stage2.analysis import metrics
from stage2.engine import rebalance

from .allocation import TOL, allocate, charges
from .config import ASSETS
from .market import CLOSE, DIVIDENDS, OPEN, SPLITS


@dataclass(frozen=True)
class Tape:
    dates: pd.DatetimeIndex
    opens: np.ndarray
    closes: np.ndarray
    splits: np.ndarray
    dividends: np.ndarray
    tradable: np.ndarray
    actions: np.ndarray

    @classmethod
    def read(cls, market):
        dates = pd.DatetimeIndex(market["date"])
        if dates.empty or dates.has_duplicates or not dates.is_monotonic_increasing:
            raise ValueError("Market dates must be nonempty, ordered and unique")
        splits, dividends = (market[cols].to_numpy(float) for cols in (SPLITS, DIVIDENDS))
        if (splits <= 0).any() or (dividends < 0).any():
            raise ValueError("Invalid corporate actions")
        opening, closing = (market[cols].to_numpy(float) for cols in (OPEN, CLOSE))
        if min(opening.min(), closing.min()) <= 0 or not np.isfinite([opening, closing, splits, dividends]).all():
            raise ValueError("Invalid market arrays")
        events = np.flatnonzero(((splits != 1) | (dividends != 0)).any(axis=1))
        return cls(dates, opening, closing, splits, dividends, market["tradable"].to_numpy(bool), events)


@dataclass
class Result:
    daily: pd.DataFrame
    orders: list
    targets: list
    actions: list
    summary: dict


def cash_constraints(held, final, price, budget, cash_left, fees, lot):
    if lot is None:
        return 0, 0, 0
    desired = np.maximum(budget / price - held, 0)
    acquired = np.maximum(final - held, 0)
    min_trade = lot * price
    current_fees = sum(charges(acquired * price, fees))
    next_fees = sum(charges(acquired * price + min_trade, fees))
    can_add = cash_left + TOL >= min_trade + next_fees - current_fees
    no_fill = acquired == 0
    wants_buy = desired > TOL
    blocked_cash = wants_buy & no_fill & ~can_add
    blocked_lot = wants_buy & no_fill & can_add & (desired < lot - TOL)
    partial_cash = (acquired > 0) & (desired - acquired >= lot - TOL) & ~can_add
    return int(blocked_cash.sum()), int(blocked_lot.sum()), int(partial_cash.sum())


def simulate(tape, schedule, capital, fees, *, lot=None, rounding="down", fee_change=None):
    if capital <= 0:
        raise ValueError("Capital must be positive")
    n = len(tape.dates)
    positions = np.zeros((n, 2), dtype=int if lot is not None else float)
    balance = np.zeros(n)
    filled_quantity = np.zeros((n, 2), dtype=positions.dtype)
    day_commission, day_slippage, day_dividend, reinvest = np.zeros((4, n))
    day_notional = np.zeros(n)
    executed, entry = np.zeros((2, n), dtype=bool)

    ordered = tape.dates.get_indexer(schedule["date"])
    if (ordered < 0).any() or len(set(ordered)) != len(ordered):
        raise ValueError("Duplicate or unobserved execution date")
    scheduled = dict(zip(ordered, schedule.itertuples(index=False)))
    positions_now = np.zeros(2, dtype=positions.dtype)
    available = float(capital)
    last = 0
    trades, targets, actions = [], [], []
    already_entered = False
    for i in sorted(set(ordered) | set(tape.actions)):
        day = tape.dates[i]
        price = tape.opens[i]
        positions[last:i], balance[last:i] = positions_now, available
        last = i
        if i in tape.actions:
            previous = positions_now.copy()
            after = positions_now * tape.splits[i]
            if lot is not None and not np.allclose(after, np.rint(after), rtol=0, atol=1e-9):
                raise ValueError("Fractional corporate action requires a separate official treatment")
            credit = positions_now * tape.dividends[i]
            day_dividend[i] = credit.sum()
            if lot is None:
                after += credit / price
                reinvest[i] = credit.sum()
            else:
                available += credit.sum()
            positions_now = after.astype(positions.dtype)
            for j, code in enumerate(ASSETS):
                if tape.splits[i, j] != 1 or tape.dividends[i, j] != 0:
                    actions.append(dict(date=day, code=code, shares_before_action=previous[j],
                                        shares_after_action=positions_now[j], split_multiplier=tape.splits[i, j],
                                        per_share_dividend=tape.dividends[i, j], cash_dividend=credit[j]))
        plan = scheduled.get(i)
        if plan is None:
            continue
        if not tape.tradable[i] or (pd.notna(plan.signal_date) and plan.signal_date >= day):
            raise ValueError("Untradable or not-yet-observed opening")
        f = fee_change[1] if fee_change and day >= fee_change[0] else fees
        weights = np.array([plan.target_growth, plan.target_dividend])
        if (weights < 0).any() or not np.isclose(weights.sum(), 1):
            raise ValueError("Strategy targets must be long-only and add to one")
        pre_equity = available + positions_now @ price
        budget, _, _, _ = rebalance(positions_now * price, available, weights, f.rate)
        new = allocate(positions_now, price, available, weights, f, lot, rounding)
        delta = new - positions_now
        if lot is None:
            delta[np.abs(delta * price) <= pre_equity * 1e-12] = 0
        gross = np.abs(delta) * price
        comm, slip = charges(gross, f)
        remaining = available - delta @ price - comm.sum() - slip.sum()
        if remaining < -TOL:
            raise AssertionError("Negative cash after simulated orders")
        remaining = max(0., float(remaining))
        order_count = int(np.count_nonzero(delta))
        day_commission[i], day_slippage[i], day_notional[i] = comm.sum(), slip.sum(), gross.sum()
        executed[i] = order_count > 0
        entry[i] = executed[i] and not already_entered and np.any(new > 0)
        already_entered |= bool(entry[i])
        filled_quantity[i] = delta
        closing_cash = available
        for j in np.argsort(delta):
            qty = delta[j]
            if qty == 0:
                continue
            old_cash = closing_cash
            closing_cash -= qty * price[j] + comm[j] + slip[j]
            if closing_cash < -TOL:
                raise AssertionError("Order consumed cash before funding was available")
            trades.append(dict(
                date=day, signal_date=plan.signal_date, reason=plan.reason, code=ASSETS[j],
                side="buy" if qty > 0 else "sell", quantity=abs(qty),
                raw_open=price[j], gross_notional=gross[j], commission=comm[j], slippage=slip[j],
                commission_floor_uplift=comm[j] - gross[j] * f.commission_rate,
                applied_minimum=f.minimum, applied_commission_bps=f.commission_bps,
                applied_slippage_bps=f.slippage_bps, shares_before=positions_now[j],
                shares_after=positions_now[j] + qty, cash_before_order=old_cash,
                cash_after_order=max(0., closing_cash),
            ))
        target_value = positions_now + delta
        open_assets = target_value * price
        equity = open_assets.sum() + remaining
        actual = open_assets / equity
        cash_weight = remaining / equity
        error = .5 * (np.abs(actual - weights).sum() + cash_weight)
        cash_block, lot_block, partial = cash_constraints(positions_now, target_value, price, budget, remaining, f, lot)
        targets.append(dict(
            date=day, signal_date=plan.signal_date, reason=plan.reason, is_initial_target=i == ordered[0],
            order_count=order_count, cash_before=available, cash_after=remaining,
            growth_shares_before=positions_now[0], dividend_shares_before=positions_now[1],
            growth_shares_after=target_value[0], dividend_shares_after=target_value[1],
            growth_target=weights[0], dividend_target=weights[1], growth_actual=actual[0],
            dividend_actual=actual[1], cash_weight_open=cash_weight, weight_error=error,
            growth_open=price[0], dividend_open=price[1],
            pretrade_nav=pre_equity, posttrade_nav=equity,
            unfunded_buy_orders=cash_block, lot_blocked_buy_orders=lot_block, partial_buy_cash_limited=partial,
            dual_target_missing_holding=bool((weights > 0).all() and (target_value == 0).any()),
        ))
        positions_now, available = target_value, remaining
    positions[last:], balance[last:] = positions_now, available

    holding_value = positions * tape.closes
    nav = holding_value.sum(axis=1) + balance
    previous_nav = np.r_[capital, nav[:-1]]
    prev_shares = np.vstack([np.zeros(2), positions[:-1]])
    before_trade = prev_shares * tape.splits
    if lot is None:
        before_trade += (prev_shares * tape.dividends) / tape.opens
    previous_cash = np.r_[capital, balance[:-1]]
    cost = day_commission + day_slippage
    marked_open = (before_trade * tape.opens).sum(axis=1) + previous_cash + day_dividend - reinvest
    daily = pd.DataFrame({
        "date": tape.dates, "prior_close_nav": previous_nav, "pretrade_nav": marked_open,
        "open_nav": marked_open - cost, "nav": nav, "daily_return": nav / previous_nav - 1,
        "cost": cost, "commission": day_commission, "slippage": day_slippage,
        "turnover": day_notional / marked_open, "executed": executed, "initial_entry": entry,
        "growth_shares": positions[:, 0], "dividend_shares": positions[:, 1], "cash": balance,
        "growth_close": tape.closes[:, 0], "dividend_close": tape.closes[:, 1],
        "growth_weight": holding_value[:, 0] / nav, "dividend_weight": holding_value[:, 1] / nav,
        "cash_weight": balance / nav, "growth_net_filled": filled_quantity[:, 0],
        "dividend_net_filled": filled_quantity[:, 1], "growth_split": tape.splits[:, 0],
        "dividend_split": tape.splits[:, 1], "cash_dividends": day_dividend,
        "fractional_dividend_reinvestment": reinvest,
    })
    np.testing.assert_allclose(positions, before_trade + filled_quantity, atol=1e-7, rtol=1e-11)
    np.testing.assert_allclose(balance,
                               previous_cash + day_dividend - reinvest - (filled_quantity * tape.opens).sum(axis=1) - cost,
                               atol=1e-7, rtol=1e-11)
    np.testing.assert_allclose(nav, marked_open - cost + (positions * (tape.closes - tape.opens)).sum(axis=1),
                               atol=1e-7, rtol=1e-11)
    assert np.min(balance) >= 0
    stat = metrics(daily)
    after_intent = balance[ordered.min():] / nav[ordered.min():] if len(ordered) else balance / nav
    errors = [item["weight_error"] for item in targets]
    stat.update(
        initial_capital=capital, orders=len(trades), actual_rebalances=stat["rebalances"],
        cumulative_commission=float(day_commission.sum()), cumulative_slippage=float(day_slippage.sum()),
        commission_floor_uplift=sum(row["commission_floor_uplift"] for row in trades),
        transaction_cost_rate_on_initial=stat["transaction_cost"] / capital,
        transaction_cost_rate_on_turnover=stat["transaction_cost"] / day_notional.sum() if trades else np.nan,
        mean_idle_cash=float((balance / nav).mean()), mean_active_idle_cash=float(after_intent.mean()),
        mean_utilization=float(1 - after_intent.mean()), mean_full_period_utilization=float(1 - (balance / nav).mean()),
        mean_target_error=float(np.mean(errors)) if errors else np.nan,
        max_target_error=max(errors, default=np.nan),
        unfunded_buy_orders=sum(row["unfunded_buy_orders"] for row in targets),
        lot_blocked_buy_orders=sum(row["lot_blocked_buy_orders"] for row in targets),
        partial_buy_cash_limited=sum(row["partial_buy_cash_limited"] for row in targets),
        missed_no_fill_targets=sum(row["order_count"] == 0 for row in targets),
        missing_dual_targets=sum(row["dual_target_missing_holding"] for row in targets),
        initial_cash_after_first_target=targets[0]["cash_after"] if targets else capital,
        final_cash=float(balance[-1]), scheduled_targets=len(targets),
    )
    return Result(daily, trades, targets, actions, stat)
