"""Prespecified parameter and constrained randomization experiments."""

from dataclasses import replace
from itertools import product

import numpy as np
import pandas as pd

from src.config import STRATEGY
from src.indicator import calculate_percentiles
from src.signal import mark_candidates
from stage2.analysis import metrics

from .config import (
    ALL_HIGH, ALL_LOW, CONFIRMATIONS, DATE_BUDGET_TOLERANCE, RANDOM_DRAWS, RANDOM_SEED,
    RECENT_HIGH, RECENT_LOW, TILTS, WINDOWS,
)
from .simulation import date_metadata, events, simulate_many, target_events


GRID_FIELDS = ("window", "confirmation_days", "growth_all", "dividend_all", "growth_recent",
               "dividend_recent", "tilt")
BASE_GRID = (1250, 5, .10, .90, .15, .85, .75)
MEASURES = ("cagr", "max_drawdown", "sharpe")


def parameters(indices, market):
    ranks = {w: calculate_percentiles(indices, w) for w in WINDOWS}
    dates = {w: data.loc[data["percentile_5y"].notna(), "date"].iloc[0] for w, data in ranks.items()}
    common = market.loc[market["date"].ge(max(dates.values()))].reset_index(drop=True)
    metadata = date_metadata(common)
    grid, schedules = [], []
    for w, ga, da, gr, dr in product(WINDOWS, ALL_LOW, ALL_HIGH, RECENT_LOW, RECENT_HIGH):
        if ga > gr or da < dr:
            continue
        rule = replace(STRATEGY, window=w, growth_all=ga, dividend_all=da, growth_recent=gr, dividend_recent=dr)
        day = mark_candidates(ranks[w], rule, include_streak=True).set_index("date").loc[metadata[0]]
        direction = day["candidate"].map({"growth": 1, "dividend": -1, "none": 0}).to_numpy()
        for c in CONFIRMATIONS:
            selected = events(direction, day["streak_days"].to_numpy(), c, metadata)
            for tilt in TILTS[1:]:
                grid.append((w, c, ga, da, gr, dr, tilt))
                schedules.append(target_events(selected, tilt))
    first = int(np.flatnonzero(common["tradable"])[0])
    grid.append((1250, 5, .10, .90, .15, .85, .50))
    schedules.append([(first, .50)])
    results = pd.concat([pd.DataFrame(grid, columns=GRID_FIELDS), simulate_many(common, schedules)], axis=1)
    results["variant"] = np.where(results["tilt"].eq(.50), "static_50", "rotation")
    results["baseline_parameters"] = (results[list(GRID_FIELDS)] == list(BASE_GRID)).all(axis=1)
    steps = dict(zip(GRID_FIELDS, (WINDOWS, CONFIRMATIONS, ALL_LOW, ALL_HIGH, RECENT_LOW, RECENT_HIGH, TILTS)))
    distances = np.zeros(len(results), dtype=int)
    for field, base in zip(GRID_FIELDS, BASE_GRID):
        axis = list(steps[field])
        distances += results[field].map({v: abs(axis.index(base) - i) for i, v in enumerate(axis)})
    results["grid_steps_from_base"] = distances
    results["start"] = common["date"].iloc[0]
    results["end"] = common["date"].iloc[-1]
    warmup = pd.DataFrame({
        "window": WINDOWS, "first_valid_rank": [dates[w] for w in WINDOWS],
        "first_etf_session_with_rank": [market.loc[market["date"].ge(dates[w]), "date"].iloc[0] for w in WINDOWS],
        "common_comparison_start": common["date"].iloc[0],
    })
    return results, warmup


def draw_schedules(market, baseline_positions, count=RANDOM_DRAWS, seed=RANDOM_SEED):
    dates, months, _ = date_metadata(market)
    first, g1_end, d1_end, g2_end = baseline_positions
    n = len(dates)
    growth_budget = g1_end - first + g2_end - d1_end
    dividend_budget = n - first - growth_budget
    tolerance = int(np.floor((n - first) * DATE_BUDGET_TOLERANCE))
    allowed = market["tradable"].to_numpy(bool)
    feasible = np.flatnonzero(allowed & (np.arange(n) > first) & (months > months[first]))
    rng = np.random.default_rng(seed)
    families = {}
    for family in ("switch_dates", "holding_stages"):
        seen, proposals = {}, 0
        while len(seen) < count:
            if proposals >= max(100_000, 200 * count):
                raise RuntimeError(f"Insufficient unique combinations for {family}: {len(seen)}")
            proposals += 1
            if family == "switch_dates":
                a, b, c = sorted(map(int, rng.choice(feasible, 3, replace=False)))
            else:
                g1 = int(rng.integers(1, growth_budget))
                d1 = int(rng.integers(1, dividend_budget))
                a, b, c = first + g1, first + g1 + d1, first + growth_budget + d1
            if not (allowed[a] and allowed[b] and allowed[c] and months[first] < months[a] < months[b] < months[c]):
                continue
            observed = a - first + c - b
            if abs(observed - growth_budget) > tolerance:
                continue
            seen.setdefault((a, b, c), observed)
        families[family] = (seen, proposals)
    return families, {"growth": growth_budget, "dividend": dividend_budget, "tolerance_sessions": tolerance}


def monte_carlo(market, baselines):
    dates = pd.DatetimeIndex(market["date"])
    filled = dates.get_indexer(baselines["rotation_75"][1]["date"])
    if len(filled) != 4 or (filled < 0).any():
        raise ValueError("Randomization is defined for the frozen four-opening sequence")
    families, budgets = draw_schedules(market, filled)
    tables, summary = [], []
    for family, (draws, proposals) in families.items():
        pairs = list(draws)
        timing = pd.DataFrame({
            "draw": np.arange(1, len(pairs) + 1), "family": family, "entry": dates[filled[0]],
            "switch1": [dates[a] for a, _, _ in pairs],
            "switch2": [dates[b] for _, b, _ in pairs],
            "switch3": [dates[c] for _, _, c in pairs],
            "growth_tilt_sessions": list(draws.values()),
            "dividend_tilt_sessions": len(market) - filled[0] - np.fromiter(draws.values(), dtype=int),
        })
        for strategy, tilt in (("rotation_75", .75), ("rotation_100", 1.0)):
            orders = [[(filled[0], tilt), (a, 1 - tilt), (b, tilt), (c, 1 - tilt)] for a, b, c in pairs]
            results = simulate_many(market, orders)
            assert results["rotations"].eq(3).all()
            tables.append(pd.concat([timing.assign(strategy=strategy), results], axis=1))
            actual = metrics(baselines[strategy][0])
            for measure in MEASURES:
                r = results[measure]
                reference = actual[measure]
                summary.append(dict(family=family, strategy=strategy, metric=measure,
                                    draws=len(r), proposals=proposals, original=reference,
                                    p05=r.quantile(.05), median=r.median(), p95=r.quantile(.95),
                                    percentile=(r.le(reference)).mean(), fraction_exceeding=(r.gt(reference)).mean()))
    return pd.concat(tables, ignore_index=True), pd.DataFrame(summary), budgets
