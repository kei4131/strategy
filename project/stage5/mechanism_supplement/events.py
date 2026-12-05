"""Session-aligned labels, state comparisons and frozen trade anchors."""

import numpy as np
import pandas as pd

from src.market_data import load_calendar, load_etf_market
from stage2.engine import build_signal_schedule
from stage4.config import CUTOFF, FROZEN_DATA
from stage5.mechanism.config import HORIZONS

STATES = ("growth", "dividend", "normal", "unconditional")
KINDS = ("price", "total")
MIN_EVENTS = 20


def state_series(signal, calendar):
    s = signal.reindex(calendar)
    return s.candidate.replace({"none": "normal"}).where(s.percentile_5y.notna())


def future_log(series, h):
    """The full trading calendar is the time axis. Any internal missing mark excludes the label."""
    count = series.notna().rolling(h + 1, min_periods=h + 1).sum().shift(-h)
    return (series.shift(-h) - series).where(count.eq(h + 1))


def matched_labels(panel, h):
    result = pd.DataFrame({k: future_log(panel[f"log_ratio_{k}"], h) for k in KINDS})
    return result.where(result.notna().all(axis=1), axis=0)


def summary(x):
    x = np.asarray(pd.Series(x).dropna(), dtype=float)
    return dict(n=len(x), mean=x.mean() if len(x) else np.nan,
                median=np.median(x) if len(x) else np.nan,
                q10=np.quantile(x, .10) if len(x) else np.nan,
                q25=np.quantile(x, .25) if len(x) else np.nan,
                q75=np.quantile(x, .75) if len(x) else np.nan,
                q90=np.quantile(x, .90) if len(x) else np.nan,
                positive=np.mean(x > 0) if len(x) else np.nan)


def starts(state, mask):
    return np.flatnonzero((mask & (state.ne(state.shift()) | ~mask.shift(fill_value=False))).to_numpy())


def count_nonoverlap(positions, h):
    end, count = -1, 0
    for i in sorted(positions):
        if i >= end:
            end = i + h
            count += 1
    return count


def compare(panel, state):
    results = []
    for h in HORIZONS:
        labels = matched_labels(panel, h)
        for kind in KINDS:
            values = np.expm1(labels[kind])
            valid = state.notna() & values.notna()
            for s in STATES:
                mask = valid if s == "unconditional" else valid & state.eq(s)
                ordinary = valid & state.eq("normal")
                by_year = values[mask].groupby(values.index[mask].year)
                years = by_year.size()
                normal_by_year = values[ordinary].groupby(values.index[ordinary].year).mean().reindex(years.index)
                unconditional_by_year = values[valid].groupby(values.index[valid].year).mean().reindex(years.index)
                observed_by_year = by_year.mean()
                comparable = normal_by_year.notna()
                gap_normal = np.average((observed_by_year-normal_by_year)[comparable], weights=years[comparable]) if comparable.any() else np.nan
                gap_all = np.average(observed_by_year-unconditional_by_year, weights=years) if len(years) else np.nan
                episodes = starts(state if s != "unconditional" else pd.Series("all", index=state.index), mask)
                count = count_nonoverlap(episodes, h)
                results.append(dict(kind=kind, horizon=h, state=s, **summary(values[mask]),
                                    start=values.index[mask].min(), end=values.index[mask].max(), episodes=len(episodes),
                                    nonoverlap_episodes=count, nonoverlap_valid_dates=count_nonoverlap(np.flatnonzero(mask),h),
                                    mean_minus_normal=values[mask].mean()-values[ordinary].mean(),
                                    mean_minus_unconditional=values[mask].mean()-values[valid].mean(),
                                    same_year_minus_normal=gap_normal, same_year_minus_unconditional=gap_all,
                                    matched_years=int(comparable.sum()), matched_state_dates=int(years[comparable].sum()),
                                    inference=("descriptive_reference" if s in ("normal","unconditional") else
                                               "descriptive_insufficient_nonoverlap" if count < MIN_EVENTS else
                                               "descriptive_conditional_comparison_no_exchangeability")))
    return pd.DataFrame(results)


def anchors(state, schedule, trades):
    """First candidate, first 5-day confirmation, accepted target and actual fill."""
    rows = []
    group = state.fillna("undefined")
    for run, seq in group.groupby(group.ne(group.shift()).cumsum(), sort=False):
        side = seq.iloc[0]
        if side not in ("growth", "dividend"):
            continue
        rows.append((seq.index[0], "candidate", side, "episode", int(run)))
        if len(seq) >= 5:
            rows.append((seq.index[4], "confirmation", side, "episode", int(run)))
    scheduled = schedule[schedule.signal.ne("none") & schedule.planned_execution_date.notna()]
    if not (scheduled.date.tolist() == trades.signal_date.tolist()
            and scheduled.planned_execution_date.tolist() == trades.date.tolist()
            and scheduled.signal.tolist() == trades.reason.tolist()):
        raise ValueError("Signal dates, execution dates or directions diverge from the frozen ledger")
    for i, row in enumerate(trades.itertuples()):
        event = "entry" if i == 0 else "switch"
        rows.extend([(row.signal_date, "target", row.reason, event, i),
                     (row.date, "fill", row.reason, event, i)])
    return pd.DataFrame(rows, columns=["date","anchor","direction","event_type","event_id"])


def from_open(opens, closes, h):
    """Relative ETF log return after the fill open through close h sessions later."""
    observed = closes.notna().rolling(h+1, min_periods=h+1).sum().shift(-h).eq(h+1)
    return (closes.shift(-h)-opens).where(observed)


def anchors_experiment(panel, signal, state, project):
    market, _ = load_etf_market(load_calendar(FROZEN_DATA), FROZEN_DATA, end_date=CUTOFF)
    schedule = build_signal_schedule(signal.reset_index(), market)
    trades = pd.read_csv(project / "results_stage4/frozen_rotation_75_trades.csv",
                         parse_dates=["date","signal_date"])
    table = anchors(state, schedule, trades)
    adjusted = market.set_index("date").reindex(panel.index)
    etf_open = np.log(adjusted.growth_open / adjusted.dividend_open).where(adjusted.tradable.eq(True))
    etf_close = np.log(adjusted.growth_close / adjusted.dividend_close)
    rows, details = [], []
    for h in HORIZONS:
        labels = matched_labels(panel, h).assign(etf_relative=from_open(etf_open, etf_close, h))
        for asset in ("growth","dividend"):
            start = np.log(adjusted[f"{asset}_open"]).where(adjusted.tradable.eq(True))
            labels[f"etf_{asset}"] = from_open(start,np.log(adjusted[f"{asset}_close"]),h)
        for kind, series in labels.items():
            use = table.copy() if kind in KINDS else table[table.anchor.eq("fill")].copy()
            use["value"] = np.expm1(series.reindex(use.date).to_numpy())
            use["end"] = panel.index.to_series().shift(-h).reindex(use.date).to_numpy()
            use["kind"], use["horizon"] = kind, h
            details.append(use)
            for (anchor, direction, event_type), group in use.groupby(["anchor","direction","event_type"]):
                observed = group.dropna(subset=["value"])
                rows.append(dict(kind=kind,horizon=h,anchor=anchor,direction=direction,event_type=event_type,
                                 **summary(group.value), total_anchors=len(group), excluded=len(group)-len(observed),
                                 start=observed.date.min(), end=observed.date.max(),
                                 nonoverlap=count_nonoverlap(panel.index.get_indexer(observed.date),h),
                                 basis="adjusted_ETF_open_to_future_close" if kind.startswith("etf_") else
                                 "index_same_day_close_to_future_close",
                                 inference="descriptive"))
    return pd.DataFrame(rows), pd.concat(details, ignore_index=True)
