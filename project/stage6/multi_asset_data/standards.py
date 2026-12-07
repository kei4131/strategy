"""Return endpoints, economic actions and historical availability semantics."""
from decimal import Decimal
import numpy as np
import pandas as pd

from stage5.portfolio_contract.calendar import AssetOpen, SessionStatus
from stage6.asset_research_b2.quality_b21 import nav_returns

CUTOFF = pd.Timestamp("2026-12-04")


def invalid_price_mask(raw):
    """Count malformed and nonpositive observations separately from missing values."""
    values = pd.to_numeric(raw, errors="coerce")
    return (values.isna() & raw.notna()) | values.le(0).fillna(False) | np.isinf(values)


def parse_levels(frame, date="date", value="close"):
    dates = pd.DatetimeIndex(pd.to_datetime(frame[date], errors="raise"))
    if dates.has_duplicates or dates.hasnans or not dates.is_monotonic_increasing:
        raise ValueError("duplicate, empty, or unordered date labels")
    raw = frame[value]
    if invalid_price_mask(raw).any():
        raise ValueError("invalid level")
    values = pd.to_numeric(raw, errors="coerce")
    series = pd.Series(values.to_numpy(), index=dates, name="level")
    return series.loc[:CUTOFF]


def to_intervals(levels, *, basis, actions=None, expected=None):
    """Missing endpoints remain missing. For an explicit calendar use only consecutive sessions."""
    observed = levels.dropna()
    if expected is not None and not observed.index.isin(expected).all():
        raise ValueError("observed levels outside the declared calendar")
    valuation = levels if expected is None else levels.reindex(expected)
    if actions is not None:
        if basis not in {"raw_etf_economic", "unit_nav_economic"}:
            raise ValueError("double adjustment or incompatible input")
        if actions.index.has_duplicates or not actions.index.isin(observed.index).all():
            raise ValueError("duplicate or unmatched corporate action")
        rets = nav_returns(observed, actions["cash"].astype(float), actions["split"].astype(float))
        r = rets.reindex(valuation.index).where(valuation.shift(1).notna())
    else:
        r = valuation.div(valuation.shift(1))-1
    return pd.DataFrame({"start": valuation.index.to_series().shift(1), "end": valuation.index,
                         "v": r}).dropna(subset=["start","v"]).reset_index(drop=True)


def fx_levels(usd, rate, *, direction):
    if direction != "CNY_per_USD":
        raise ValueError("expected CNY per USD")
    if ((rate.dropna() < 1) | (rate.dropna() > 30)).any():
        raise ValueError("FX magnitude inconsistent with this series")
    matched = usd.index.intersection(rate.index)
    return usd.reindex(matched) * rate.reindex(matched)


def validate_fee_basis(embedded_fees, additional_ongoing_rate):
    """External trading fees are separate. Do not apply fund ongoing fees twice."""
    if additional_ongoing_rate and embedded_fees != "no":
        raise ValueError("ongoing fees already embedded or unverified")


def segments(series, labels):
    """Select separate segments. Return endpoints never cross the segment boundary."""
    return {key: series.loc[begin:end] for key, begin, end in labels}


def observed_open(asset, label, opening, raw_open, status):
    valid = status is SessionStatus.OBSERVED
    return AssetOpen(asset, label.date(), opening.to_pydatetime(),
                     status is not SessionStatus.CLOSED, status, Decimal(str(raw_open)) if valid else None)


def known_asof(rows, at):
    """Require a genuine availability timestamp, even when a valuation has happened."""
    return rows.loc[rows.available_utc.notna() & (rows.available_utc <= at)
                    & (rows.valuation_utc <= at)]


def point_asof(source, target, *, clock):
    """Latest modeled valuation at each response anchor. This does not assert public availability."""
    left = target.sort_values("close_utc").copy()
    right = source.dropna(subset=[clock]).sort_values(clock).copy()
    left["close_utc"] = left.close_utc.astype("datetime64[ns, UTC]")
    right[clock] = right[clock].astype("datetime64[ns, UTC]")
    return pd.merge_asof(left, right, left_on="close_utc", right_on=clock,
                         direction="backward", allow_exact_matches=False,
                         tolerance=pd.Timedelta(days=7))


def common_intervals(*series):
    pairs = [x[["start", "end"]] for x in series]
    if not pairs:
        return pd.DataFrame(columns=["start", "end"])
    joined = pairs[0]
    for x in pairs[1:]:
        joined = joined.merge(x, on=["start","end"], validate="one_to_one")
    return joined.sort_values("end").reset_index(drop=True)


def cash_id_count(specs):
    return len({s.asset for s in specs})


def evidence_flags(*, actions_checked, source_checked, quote, timing):
    return {"action_evidence": actions_checked, "source_crosscheck": source_checked,
            "execution_evidence": bool(quote and timing and actions_checked and source_checked)}
