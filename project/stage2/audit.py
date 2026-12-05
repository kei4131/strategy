"""Independent raw-share ledger and as-of checks against the saved phase-one reports."""

from bisect import bisect_right
from csv import DictReader
import math

import numpy as np
import pandas as pd

from src.config import END_DATE, ETF_CODES, ETF_SUSPENSIONS, START_DATE
from src.indicator import calculate_percentiles
from src.signal import mark_candidates

from .engine import build_signal_schedule, rotation_orders, simulate


INITIAL_CAPITAL = 100_000.0
SIDE_COST = .0005


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(DictReader(file))


def reference_signals(data_dir, etf_dates):
    calendar = [r["date"] for r in read_csv(data_dir / "trading_calendar_sina.csv")]
    raw = {
        code: {r["date"]: float(r["close"]) for r in read_csv(data_dir / f"{code}.csv")}
        for code in ("399006", "H30269")
    }
    sessions = [day for day in calendar if START_DATE <= day <= END_DATE]
    history = []
    recent = []
    rows = []
    last = "none"
    count = 0
    for day in sessions:
        ratio = raw["399006"][day] / raw["H30269"][day]
        all_rank = bisect_right(history, ratio) / len(history) if history else math.nan
        rank5 = sum(value <= ratio for value in recent) / 1250 if len(recent) == 1250 else math.nan
        if all_rank <= .10 and rank5 <= .15:
            state = "growth"
        elif all_rank >= .90 and rank5 >= .85:
            state = "dividend"
        else:
            state = "none"
        count = count + 1 if state == last else 1
        last = state
        rows.append((day, ratio, all_rank, rank5, state, count >= 5 and state != "none"))
        history.insert(bisect_right(history, ratio), ratio)
        recent.append(ratio)
        if len(recent) > 1250:
            recent.pop(0)

    halts = {day for dates in ETF_SUSPENSIONS.values() for day in dates}
    eligible = [day for day in etf_dates if day not in halts]
    current_state = "cash"
    signal_month = execution_month = ""
    pending_date = ""
    orders = []
    for day, _, _, _, state, confirmed in rows:
        if day < etf_dates[0] or not confirmed or state == current_state:
            continue
        if day < pending_date or day[:7] == signal_month:
            continue
        next_session = bisect_right(eligible, day)
        if next_session == len(eligible):
            continue
        open_day = eligible[next_session]
        if open_day[:7] == execution_month:
            continue
        orders.append((day, open_day, current_state, state))
        current_state = state
        pending_date = open_day
        signal_month, execution_month = day[:7], open_day[:7]
    return rows, orders


def apply_raw_action(shares, opening, new_per_old, dividend_per_old):
    return shares * new_per_old + shares * dividend_per_old / opening


def raw_share_ledger(data_dir, etf_dates, orders):
    prices, actions = {}, {}
    for direction, code in ETF_CODES.items():
        rows = read_csv(data_dir / f"etf_{code}_raw.csv")
        if direction == "growth":
            supplement = read_csv(data_dir / "etf_159915_tencent_supplement.csv")
            rows = rows + supplement
        prices[direction] = {r["date"]: (float(r["open"]), float(r["close"])) for r in rows}
        actions[direction] = {
            r["date"]: (float(r["shares_per_old_share"]), float(r["dividend_per_old_share"]))
            for r in read_csv(data_dir / f"etf_{code}_actions.csv")
        }
    by_open = {order[1]: order for order in orders}
    position = "cash"
    shares = 0.0
    cash = previous_nav = peak = INITIAL_CAPITAL
    prior_quotes = {}
    rows, fills, halt_marks, event_marks = [], [], [], []
    mdd = 0.0
    trough = None
    peak_date = None
    start_peak = None
    for day in etf_dates:
        opening, closing = {}, {}
        for direction, series in prices.items():
            if day in series:
                opening[direction], closing[direction] = series[day]
            else:
                code = ETF_CODES[direction]
                if day not in ETF_SUSPENSIONS.get(code, ()):
                    raise AssertionError(f"Unexplained gap: {code} {day}")
                opening[direction] = closing[direction] = prior_quotes[direction]
                halt_marks.append({
                    "date": day, "code": code, "previous_raw_close": prior_quotes[direction],
                    "holding_at_open": position == direction, "no_execution": day not in by_open,
                })
        if position in actions and day in actions[position]:
            multiplier, dividend = actions[position][day]
            old_shares = shares
            shares = apply_raw_action(shares, opening[position], multiplier, dividend)
            event_marks.append({
                "date": day, "code": ETF_CODES[position], "old_shares": old_shares,
                "new_shares": shares, "shares_multiplier": multiplier, "cash_per_old_share": dividend,
                "prior_raw_close": prior_quotes[position], "raw_close": closing[position],
                "economic_close_return": (shares * closing[position]) / (old_shares * prior_quotes[position]) - 1,
            })
        fee, turnover = 0.0, 0.0
        if day in by_open:
            signal_date, _, sell, buy = by_open[day]
            if sell != position:
                raise AssertionError("Pre-trade state differs from signal replay")
            sale = shares * opening[position] if position != "cash" else 0.0
            portfolio = sale + cash
            purchase = (portfolio - sale * SIDE_COST) / (1 + SIDE_COST)
            fee = SIDE_COST * (sale + purchase)
            turnover = (sale + purchase) / portfolio
            shares, cash = purchase / opening[buy], 0.0
            position = buy
            fills.append((signal_date, day, sell, buy, sale, purchase, fee, turnover))
        nav = cash if position == "cash" else shares * closing[position]
        if nav >= peak:
            peak, peak_date = nav, day
        current_dd = nav / peak - 1
        if current_dd < mdd:
            mdd, start_peak, trough = current_dd, peak_date, day
        rows.append((position, nav, nav / previous_nav - 1, fee, turnover))
        previous_nav = nav
        prior_quotes = closing
    return rows, fills, {
        "ending_nav": float(previous_nav),
        "total_return": float(previous_nav / INITIAL_CAPITAL - 1),
        "cagr": float((previous_nav / INITIAL_CAPITAL) ** (252 / len(etf_dates)) - 1),
        "max_drawdown": float(mdd),
        "mdd_peak_date": start_peak,
        "mdd_trough_date": trough,
        "corporate_actions_held": event_marks,
        "halt_marks": halt_marks,
    }


def audit_causality(indices, market, base_schedule, daily):
    cases = ("2019-05-10", "2020-07-16", "2021-02-08", "2021-10-22", "2024-01-09", "2026-05-12")
    for cutoff in cases:
        idx = indices.loc[indices["date"].le(cutoff)]
        mat = market.loc[market["date"].le(cutoff)]
        rank = calculate_percentiles(idx)
        schedule = build_signal_schedule(mark_candidates(rank), mat)
        reference = base_schedule.loc[base_schedule["date"].le(cutoff), ["signal", "candidate", "confirmed"]]
        pd.testing.assert_frame_equal(schedule[reference.columns], reference)
        sample, _ = simulate(mat, rotation_orders(schedule, 1.0))
        np.testing.assert_allclose(sample["nav"], daily.loc[daily["date"].le(cutoff), "nav"])

        shocks = indices.copy()
        future_index = shocks["date"].gt(cutoff)
        shocks.loc[future_index, "ratio"] *= 10
        shaken = market.copy()
        shaken.loc[shaken["date"].gt(cutoff), ["growth_open", "growth_close"]] *= 3
        shock_schedule = build_signal_schedule(mark_candidates(calculate_percentiles(shocks)), shaken)
        pd.testing.assert_frame_equal(shock_schedule.loc[shock_schedule["date"].le(cutoff), reference.columns], reference)
        sample, _ = simulate(shaken, rotation_orders(shock_schedule, 1.0))
        np.testing.assert_allclose(
            sample.loc[sample["date"].le(cutoff), "nav"], daily.loc[daily["date"].le(cutoff), "nav"],
        )
    return cases


def audit_phase1(data_dir, phase1_dir, indices, market, schedule, experiment):
    daily, trades = experiment
    old_daily = pd.read_csv(phase1_dir / "daily_backtest.csv", dtype={"date": str})
    old_fills = pd.read_csv(phase1_dir / "trades.csv", dtype={"date": str, "signal_date": str})
    old_signals = pd.read_csv(phase1_dir / "signals.csv", dtype={"date": str})
    old_summary = pd.read_csv(phase1_dir / "performance.csv")
    old_full = old_summary.loc[old_summary["strategy"].eq("rotation") & old_summary["period"].eq("full")].iloc[0]
    dates = market["date"].dt.strftime("%Y-%m-%d").tolist()
    assert old_daily["date"].tolist() == dates
    rules, orders = reference_signals(data_dir, dates)
    assert old_signals["date"].tolist() == [r[0] for r in rules]
    np.testing.assert_allclose(old_signals[["ratio", "percentile_all", "percentile_5y"]], [
        r[1:4] for r in rules
    ], rtol=1e-12, atol=1e-12, equal_nan=True)
    assert old_signals["candidate"].tolist() == [r[4] for r in rules]
    assert old_signals["confirmed"].tolist() == [r[5] for r in rules]
    reference, fills, report = raw_share_ledger(data_dir, dates, orders)
    assert old_daily["position"].tolist() == [r[0] for r in reference]
    assert old_fills[["signal_date", "date", "sell", "buy"]].values.tolist() == [list(r[:4]) for r in orders]
    assert list(trades["date"].dt.strftime("%Y-%m-%d")) == list(old_fills["date"])
    old_cols = ["nav", "daily_return", "cost", "turnover"]
    reference_values = np.array([row[1:] for row in reference])
    np.testing.assert_allclose(old_daily[old_cols], reference_values, rtol=1e-11, atol=1e-8)
    np.testing.assert_allclose(daily[old_cols], reference_values, rtol=1e-11, atol=1e-8)
    fill_columns = ["sell_notional", "buy_notional", "cost", "turnover"]
    np.testing.assert_allclose(old_fills[fill_columns], [r[4:] for r in fills], rtol=1e-11, atol=1e-8)
    np.testing.assert_allclose(trades[fill_columns], old_fills[fill_columns], rtol=1e-11, atol=1e-8)
    np.testing.assert_allclose(
        [report["ending_nav"], report["cagr"], report["max_drawdown"]],
        [old_full["ending_nav"], old_full["annual_return"], old_full["max_drawdown"]],
    )
    assert old_fills["date"].str[:7].is_unique and old_fills["signal_date"].str[:7].is_unique
    assert all(item["no_execution"] for item in report["halt_marks"])
    np.testing.assert_allclose(daily["nav"], INITIAL_CAPITAL * (1 + daily["daily_return"]).cumprod())
    np.testing.assert_allclose(daily["nav"] - daily["prior_close_nav"], daily["overnight_pnl"] + daily["intraday_pnl"] - daily["cost"])
    np.testing.assert_allclose(daily["cost"].sum(), trades["cost"].sum())
    report.update({
        "index_sessions_recomputed": len(rules),
        "etf_sessions_reconciled": len(reference),
        "raw_candidates_and_ranks_match": True,
        "max_abs_nav_difference_cny": float(np.max(np.abs(reference_values[:, 0] - old_daily["nav"]))),
        "trades_reconciled": len(fills),
        "cumulative_cost": float(trades["cost"].sum()),
        "prefix_and_future_shock_cutoffs": audit_causality(indices, market, schedule, daily),
        "historical_cash_dividend_events": sum(
            float(row["dividend_per_old_share"]) != 0.0
            for code in ETF_CODES.values() for row in read_csv(data_dir / f"etf_{code}_actions.csv")
        ),
        "status": "passed",
    })
    return report
