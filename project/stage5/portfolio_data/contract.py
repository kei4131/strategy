"""Prototype boundary checks for the proposed 5.4.2 input contract."""

import numpy as np
import pandas as pd


def validate_sessions(frame):
    if not isinstance(frame.index,pd.DatetimeIndex) or frame.index.tz is not None:
        raise ValueError("Use a timezone-naive daily label in the Asia/Shanghai calendar")
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError("The date index must be increasing and unique")
    if not (frame.index.normalize()==frame.index).all():
        raise ValueError("The index must contain session dates rather than publication instants")


def valid_observations(frame,quotes=False):
    unique=~frame.index.duplicated(keep=False)
    columns=["open","high","low","close"] if quotes else ["close"]
    values=frame[columns]
    ok=unique & np.isfinite(values).all(axis=1) & (values>0).all(axis=1)
    if quotes:
        ok &= ((frame["low"]<=frame[["open","close"]].min(axis=1)) &
               (frame["high"]>=frame[["open","close"]].max(axis=1)) &
               np.isfinite(frame.volume_lots) & frame.volume_lots.gt(0))
    return ok


def common_sessions(tracks,calendar,start,end):
    dates=calendar[(calendar>=start)&(calendar<=end)]
    common=dates
    for valid_dates in tracks:
        common=common.intersection(valid_dates)
    return common,dates.difference(common)


def adjacent_return(close,events,calendar,*,split_column="shares_per_old_share",dividend_column="dividend_per_old_share"):
    """Using an explicitly audited event list, calculate observed-only total returns."""
    validate_sessions(close)
    validate_sessions(events)
    if not events.index.isin(close.index).all():
        raise ValueError("An event has no observed ex-date valuation")
    marks=close.reindex(calendar)
    ratio=events[split_column].reindex(calendar,fill_value=1.)
    cash=events[dividend_column].reindex(calendar,fill_value=0.)
    if not np.isfinite(ratio).all() or not np.isfinite(cash).all() or ratio.le(0).any() or cash.lt(0).any():
        raise ValueError("An action does not have usable economic terms")
    return (marks*ratio+cash)/marks.shift(1)-1


def next_open(dates,eligible,decision,available_through):
    """Find the first open observed by replay time, after the signal date."""
    if len(dates)!=len(eligible):
        raise ValueError("Calendar and eligibility must share the same index")
    keep=dates[eligible & (dates>decision) & (dates<=available_through)]
    return keep[0] if len(keep) else pd.NaT
