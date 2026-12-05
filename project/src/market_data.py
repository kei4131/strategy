import numpy as np
import pandas as pd

from .config import (
    DATA_DIR, END_DATE, ETF_CODES, ETF_START, ETF_SUSPENSIONS, INDEX_CODES, START_DATE,
)


PRICE_COLUMNS = ["open", "high", "low", "close"]
OUTLIER_LIMIT = 0.15
CALENDAR_NAME = "trading_calendar_sina.csv"
REPAIR_NAME = "etf_159915_tencent_supplement.csv"


def date_strings(dates):
    return pd.DatetimeIndex(dates).strftime("%Y-%m-%d").tolist()


def load_dated_csv(path, date_column="date"):
    frame = pd.read_csv(path)
    frame[date_column] = pd.to_datetime(frame[date_column], format="%Y-%m-%d", errors="raise")
    dates = frame[date_column]
    if dates.isna().any() or dates.duplicated().any():
        raise ValueError(f"{path.name}: missing or duplicate dates")
    if not dates.is_monotonic_increasing:
        raise ValueError(f"{path.name}: dates out of order")
    return frame.set_index(date_column)


def check_positive(frame, columns, label):
    values = frame[columns].to_numpy(dtype=float)
    if not (np.isfinite(values) & (values > 0)).all():
        raise ValueError(f"{label}: prices must be finite and positive")


def load_calendar(data_dir=DATA_DIR):
    return load_dated_csv(data_dir / CALENDAR_NAME).index


def check_coverage(observed, expected, label):
    missing = expected.difference(observed)
    extras = observed.difference(expected)
    if len(missing) or len(extras):
        raise ValueError(
            f"{label}: missing {len(missing)} sessions {date_strings(missing[:8])}; "
            f"unexpected {len(extras)} dates {date_strings(extras[:8])}"
        )


def large_moves(series):
    change = series.pct_change(fill_method=None)
    return {
        str(date.date()): float(move)
        for date, move in change[change.abs() > OUTLIER_LIMIT].items()
    }


def load_indices(data_dir=DATA_DIR, calendar=None, *, end_date=END_DATE):
    end = pd.Timestamp(end_date)
    index = {}
    audit = {"index_sources": {}, "outlier_limit": OUTLIER_LIMIT}
    for direction, code in INDEX_CODES.items():
        source = load_dated_csv(data_dir / f"{code}.csv")
        if source.empty:
            raise ValueError(f"{code}: empty index file")
        check_positive(source, ["close"], code)
        index[direction] = source.loc[START_DATE:end, "close"]
        if index[direction].empty:
            raise ValueError(f"{code}: no index records in the research period")
        audit["index_sources"][code] = {
            "rows": len(source),
            "first": str(source.index[0].date()),
            "last": str(source.index[-1].date()),
            "outside_research_dates": len(source) - len(index[direction]),
        }
    growth, dividend = index.values()
    audit["only_growth_dates"] = date_strings(growth.index.difference(dividend.index))
    audit["only_dividend_dates"] = date_strings(dividend.index.difference(growth.index))
    if calendar is not None:
        expected = calendar[(calendar >= START_DATE) & (calendar <= end)]
        if expected.empty or calendar[-1] < end:
            raise ValueError("Trading calendar does not reach the research end date")
        for direction, prices in index.items():
            on_calendar = prices.index.intersection(expected)
            if direction == "growth":
                check_coverage(prices.index, expected, INDEX_CODES[direction])
            else:
                check_coverage(on_calendar, expected, INDEX_CODES[direction])
            index[direction] = prices.loc[expected]
    merged = pd.concat([p.rename(f"close_{k}") for k, p in index.items()], axis=1, join="inner")
    if merged.empty:
        raise ValueError("Indices have no shared dates")
    merged["ratio"] = merged["close_growth"] / merged["close_dividend"]
    audit["index_dates_checked_against_calendar"] = calendar is not None
    audit["shared_rows"] = len(merged)
    audit["shared_start"] = str(merged.index[0].date())
    audit["shared_end"] = str(merged.index[-1].date())
    audit["index_large_daily_moves"] = {col: large_moves(merged[col]) for col in merged}
    return merged.reset_index(), audit


def adjust_etf(raw, actions):
    """把前收盘持有的份额折算和现金红利纳入除权日开盘总收益。"""
    unexpected = actions.index.difference(raw.index)
    if len(unexpected):
        raise ValueError(f"Corporate actions lack ETF quotes on {date_strings(unexpected)}")
    cash = pd.to_numeric(actions["dividend_per_old_share"], errors="raise").astype(float)
    splits = pd.to_numeric(actions["shares_per_old_share"], errors="raise").astype(float)
    if (
        not np.isfinite(cash).all() or (cash < 0).any()
        or not np.isfinite(splits).all() or (splits <= 0).any()
    ):
        raise ValueError("Invalid cash dividend or split")
    session_cash = cash.reindex(raw.index, fill_value=0.0)
    session_split = splits.reindex(raw.index, fill_value=1.0)
    factor = (session_split + session_cash / raw["open"]).cumprod()
    return raw[PRICE_COLUMNS].mul(factor, axis=0)


def load_etf_market(calendar, data_dir=DATA_DIR, *, end_date=END_DATE):
    end = pd.Timestamp(end_date)
    expected = calendar[(calendar >= ETF_START) & (calendar <= end)]
    if expected.empty:
        raise ValueError("Trading calendar has no ETF sessions")
    frames = []
    audit = {}
    tradable = pd.Series(True, index=expected)
    for direction, code in ETF_CODES.items():
        raw = load_dated_csv(data_dir / f"etf_{code}_raw.csv").loc[:end]
        actions = load_dated_csv(data_dir / f"etf_{code}_actions.csv").loc[:end]
        if raw.empty:
            raise ValueError(f"{code}: empty ETF file")
        raw_count = len(raw)
        repaired = pd.DatetimeIndex([])
        if code == "159915":
            supplement = load_dated_csv(data_dir / REPAIR_NAME).loc[:end]
            overlap = raw.index.intersection(supplement.index)
            if not raw.loc[overlap, "volume"].eq(0).all():
                raise ValueError("Supplement overlaps valid Sina quotes")
            if not np.allclose(raw.loc[overlap, PRICE_COLUMNS], supplement.loc[overlap, PRICE_COLUMNS]):
                raise ValueError("Supplement and Sina OHLC disagree on shared dates")
            repaired = supplement.index
            raw = pd.concat([raw.drop(overlap), supplement]).sort_index()
        check_positive(raw, PRICE_COLUMNS, code)
        outside_bars = (
            (raw["low"] > raw[["open", "close"]].min(axis=1))
            | (raw["high"] < raw[["open", "close"]].max(axis=1))
        )
        if outside_bars.any() or not (np.isfinite(raw["volume"]) & (raw["volume"] > 0)).all():
            raise ValueError(f"{code}: invalid OHLC range or nonpositive volume")
        period = raw.loc[expected[0]:expected[-1]]
        suspensions = expected.intersection(pd.DatetimeIndex(ETF_SUSPENSIONS.get(code, ())))
        check_coverage(period.index, expected.difference(suspensions), code)
        adjusted = adjust_etf(raw, actions).reindex(expected)
        # Only a documented suspension can be missing. Carry the prior close for valuation.
        previous_close = adjusted["close"].ffill()
        adjusted.loc[suspensions, PRICE_COLUMNS] = np.repeat(
            previous_close.loc[suspensions].to_numpy()[:, None], len(PRICE_COLUMNS), axis=1
        )
        check_positive(adjusted, PRICE_COLUMNS, f"{code} adjusted")
        frames.append(adjusted[["open", "close"]].add_prefix(f"{direction}_"))
        tradable.loc[suspensions] = False
        audit[code] = {
            "raw_sina_rows": raw_count,
            "raw_first": str(raw.index[0].date()),
            "raw_last": str(raw.index[-1].date()),
            "aligned_rows": len(adjusted),
            "aligned_first": str(adjusted.index[0].date()),
            "aligned_last": str(adjusted.index[-1].date()),
            "cash_dividend_dates": date_strings(actions.index[actions["dividend_per_old_share"].gt(0)]),
            "split_dates": date_strings(actions.index[actions["shares_per_old_share"].ne(1)]),
            "verified_suspensions": date_strings(suspensions),
            "tencent_supplement_dates": date_strings(repaired),
            "raw_large_daily_moves": large_moves(period["close"]),
            "adjusted_large_daily_moves": large_moves(adjusted["close"]),
        }
    market = pd.concat(frames, axis=1)
    market["tradable"] = tradable
    return market.reset_index(), audit
