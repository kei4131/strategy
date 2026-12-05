"""Descriptive comparisons with no optimization or significance claims."""

import numpy as np
import pandas as pd

from src.config import HOLDOUT_START
from stage2.analysis import metrics

from .experiments import MEASURES


def grid_statistics(grid):
    base = grid.loc[grid.baseline_parameters].iloc[0]
    neighborhood = grid.loc[grid.grid_steps_from_base.eq(1) & grid.variant.eq("rotation")].copy()
    for key in MEASURES:
        neighborhood[f"delta_{key}"] = neighborhood[key] - base[key]
    neighborhood["near_base_return_and_risk"] = (
        neighborhood["delta_cagr"].abs().le(.03) & neighborhood["delta_max_drawdown"].ge(-.05)
    )
    rows = []
    for name, table in (("all", grid), ("tilted", grid.loc[grid.variant.eq("rotation")]), ("adjacent", neighborhood)):
        for metric in MEASURES:
            values = table[metric].dropna()
            rows.append(dict(
                group=name, metric=metric, count=len(values), undefined=len(table) - len(values), baseline=base[metric],
                minimum=values.min(), p05=values.quantile(.05), median=values.median(),
                p95=values.quantile(.95), maximum=values.max(), percentile=values.le(base[metric]).mean(),
            ))
    return pd.DataFrame(rows), neighborhood


def baseline_statistics(baseline):
    rows = []
    for key, (daily, trades) in baseline.items():
        dates = daily["date"]
        for label, chosen in (("historical_full", dates.notna()), ("retrospective_holdout", dates.ge(HOLDOUT_START))):
            data = daily.loc[chosen]
            returns = data["daily_return"]
            rows.append(dict(
                strategy=key, period=label, lag1_autocorrelation=returns.autocorr(lag=1),
                lag5_autocorrelation=returns.autocorr(lag=5), **metrics(data),
            ))
    return pd.DataFrame(rows)


def paired_statistics(draws):
    output = []
    for name, subset in draws.groupby("family", sort=False):
        for measure in MEASURES:
            paired = subset.pivot(index="draw", columns="strategy", values=measure)
            diff = paired["rotation_75"] - paired["rotation_100"]
            output.append(dict(family=name, metric=measure, count=len(diff), p05=diff.quantile(.05),
                               median=diff.median(), p95=diff.quantile(.95), fraction_75_greater=diff.gt(0).mean()))
    return pd.DataFrame(output)
