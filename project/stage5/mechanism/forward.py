"""Frozen-state event conditioning, calendar horizons and dependent inference."""

import numpy as np
import pandas as pd
from scipy.stats import norm
from statsmodels.stats.multitest import multipletests

from .config import BOOTSTRAP_REPS, HORIZONS, MIN_EVENTS, SEED


def future_return(log_values, horizon):
    """Gap-aware relative gross return, on a full trading-session index."""
    ok = log_values.notna().rolling(horizon + 1, min_periods=horizon + 1).sum().shift(-horizon)
    return np.expm1(log_values.shift(-horizon) - log_values).where(ok == horizon + 1)


def event_intervals(candidate):
    rows = []
    states = candidate.fillna("none")
    runs = states.ne(states.shift()).cumsum()
    for run, group in states.groupby(runs, sort=False):
        side = group.iloc[0]
        if side in ("growth", "dividend"):
            rows.append(dict(event_id=int(run), direction=side, start=group.index[0], end=group.index[-1],
                             n_days=len(group), left_censored=group.index[0] == states.index[0],
                             right_censored=group.index[-1] == states.index[-1]))
    return pd.DataFrame(rows)


def disjoint(starts, horizon):
    selected, previous_end = [], -1
    for idx in starts:
        if idx >= previous_end:
            selected.append(idx)
            previous_end = idx + horizon
    return np.asarray(selected, dtype=int)


def hac_mean(value, lag):
    valid = np.isfinite(value)
    nobs = int(valid.sum())
    mean = np.mean(value[valid])
    # Ratio-of-means estimating equation. Zero on non-event calendar sessions.
    score = np.where(valid, value - mean, 0.)
    variance = score @ score
    for k in range(1, lag + 1):
        variance += 2 * (1 - k / (lag + 1)) * (score[k:] @ score[:-k])
    se = np.sqrt(max(variance, 0)) / nobs
    critical = norm.ppf(.975)
    return (mean - critical*se, mean + critical*se,
            2 * norm.sf(abs(mean / se)) if se > 0 else np.nan)


def block_ci(values, rng, reps=BOOTSTRAP_REPS):
    count = len(values)
    size = max(2, int(np.ceil(count ** (1/3))))
    start = rng.integers(0, count, size=(reps, (count + size - 1) // size, 1))
    indices = ((start + np.arange(size)) % count).reshape(reps, -1)[:, :count]
    return np.quantile(values[indices].mean(axis=1), [.025, .975])


def summaries(panel, signal):
    """All comparisons use common, fully observed price/total-return endpoints."""
    rng = np.random.default_rng(SEED)
    # Start when the frozen signal has its full required warm-up.
    eligible = signal.index[signal["percentile_5y"].notna()]
    history = panel.loc[eligible[0]:]
    chosen = signal["candidate"].reindex(history.index).fillna("none")
    events = event_intervals(chosen)
    events["first_5day_confirmation"] = [
        chosen.index[chosen.index.get_loc(r.start) + 4] if r.n_days >= 5 else pd.NaT
        for r in events.itertuples()
    ]
    rows, ledger = [], []
    for h in HORIZONS:
        comparison = {
            key: future_return(history[column], h)
            for key, column in (("frozen_price_matched", "frozen_log_ratio_price"),
                                ("official_price_matched", "log_ratio_price"),
                                ("official_total_matched", "log_ratio_total"))
        }
        date_match = pd.DataFrame(comparison).notna().all(axis=1)
        for definition, value in comparison.items():
            fwd = value.where(date_match)
            records = events.assign(
                horizon=h, definition=definition, end_of_window=history.index.to_series().shift(-h).reindex(events.start).to_numpy(),
                future_relative=fwd.reindex(events.start).to_numpy(),
            )
            records["status"] = np.select([records.end_of_window.isna(), records.future_relative.isna()],
                                          ["right_edge", "missing_quote_or_comparison"], default="ok")
            for side in ("growth", "dividend"):
                mask = chosen.eq(side)
                by_side = records[records.direction == side].copy()
                have = by_side.loc[by_side.status == "ok", "start"]
                starts = history.index.get_indexer(have)
                sparse = disjoint(starts, h)
                few = len(sparse) < MIN_EVENTS or len(history) // h < MIN_EVENTS
                by_side["accepted_nonoverlap"] = by_side.start.isin(history.index[sparse])
                ledger.append(by_side)
                samples = (("all_eligible_dates", np.flatnonzero(mask.to_numpy())),
                           ("episode_first_day", history.index.get_indexer(by_side.start)),
                           ("nonoverlap_episode_first", sparse))
                for sample, ix in samples:
                    observed = fwd.iloc[ix].dropna()
                    values = observed.to_numpy()
                    sign = 1 if side == "growth" else -1
                    favoured = values if sign == 1 else -values / (1 + values)
                    probs = [.1,.25,.5,.75,.9]
                    quant = np.quantile(values, probs) if len(values) else np.full(len(probs), np.nan)
                    row = dict(definition=definition, direction=side, horizon=h, sample=sample, n=len(values),
                               candidate_count=len(ix), excluded=len(ix)-len(values), eligible_episodes=len(starts),
                               independent_nonoverlap=len(sparse), independent_definition="nonoverlapping horizons, not IID",
                               first=observed.index.min(), last=observed.index.max(),
                               mean=np.mean(values) if len(values) else np.nan,
                               q10=quant[0], q25=quant[1], median=quant[2], q75=quant[3], q90=quant[4],
                               pct_positive=np.mean(values > 0) if len(values) else np.nan,
                               pct_negative=np.mean(values < 0) if len(values) else np.nan,
                               favoured_asset_pct_positive=np.mean(favoured > 0) if len(values) else np.nan,
                               p_raw=np.nan, ci95_low=np.nan, ci95_high=np.nan,
                               inference="descriptive_fewer_than_20_nonoverlap_or_calendar_blocks")
                    if not few and sample != "nonoverlap_episode_first":
                        full = fwd.where(fwd.index.isin(observed.index)).to_numpy()
                        bandwidth = min(len(full) - 1, max(20, 2*h))
                        row["ci95_low"], row["ci95_high"], row["p_raw"] = hac_mean(full, bandwidth)
                        row.update(inference="calendar_HAC_Bartlett", hac_lag=bandwidth)
                    elif not few:
                        row["ci95_low"], row["ci95_high"] = block_ci(values, rng)
                        row.update(inference="circular_block_bootstrap_ci_only")
                    rows.append(row)
    result = pd.DataFrame(rows)
    tested = result.p_raw.notna()
    result["p_holm"] = np.nan
    if tested.any():
        result.loc[tested, "p_holm"] = multipletests(result.loc[tested, "p_raw"], method="holm")[1]
    result["holm_family_size"] = int(tested.sum())
    return result, pd.concat(ledger, ignore_index=True), events
