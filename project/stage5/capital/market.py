"""Read the frozen input without accessing a live price or rewriting any source."""

from hashlib import sha256
import json

import numpy as np
import pandas as pd

from src.config import ETF_SUSPENSIONS, ROOT, STRATEGY
from src.indicator import calculate_percentiles
from src.market_data import REPAIR_NAME, load_calendar, load_dated_csv, load_etf_market, load_indices
from src.signal import mark_candidates
from stage2.engine import FIXED_WEIGHTS, build_signal_schedule, initial_order, rotation_orders

from .config import ASSETS, CUTOFF, FROZEN_DATA, FROZEN_MANIFEST


OPEN = ["growth_open", "dividend_open"]
CLOSE = ["growth_close", "dividend_close"]
SPLITS = ["growth_split", "dividend_split"]
DIVIDENDS = ["growth_dividend", "dividend_dividend"]


def verify_manifest():
    record = json.loads(FROZEN_MANIFEST.read_text(encoding="utf-8"))
    if record["data_cutoff_Asia_Shanghai"] != CUTOFF or record["strategy_version"] != "rotation-75-stage3-frozen-v1":
        raise ValueError("Unexpected frozen dataset or strategy")
    if record["signal_parameters"] != vars(STRATEGY):
        raise ValueError("Current signal parameters differ from the frozen parameters")
    for folder, files in [
        (FROZEN_DATA, record["frozen_input_files"]), (ROOT, record["code_files_sha256"]),
    ]:
        for path, digest in files.items():
            if sha256((folder / path).read_bytes()).hexdigest() != digest:
                raise ValueError(f"Frozen input changed: {path}")
    return record


def load_research_market():
    manifest = verify_manifest()
    calendar = load_calendar(FROZEN_DATA)
    adjusted, _ = load_etf_market(calendar, FROZEN_DATA, end_date=CUTOFF)
    index, _ = load_indices(FROZEN_DATA, calendar, end_date=CUTOFF)
    marks = mark_candidates(calculate_percentiles(index))
    dates = pd.DatetimeIndex(adjusted["date"])
    plain = adjusted[["date", "tradable"]].copy()
    for i, code in enumerate(ASSETS):
        market = load_dated_csv(FROZEN_DATA / f"etf_{code}_raw.csv")
        if code == "159915":
            patch = load_dated_csv(FROZEN_DATA / REPAIR_NAME)[["open", "close"]]
            market.loc[patch.index, patch.columns] = patch
        quotes = market.loc[:, ["open", "close"]].reindex(dates)
        absent = quotes.index[quotes["open"].isna()]
        legal = pd.DatetimeIndex(ETF_SUSPENSIONS.get(code, ())).intersection(dates)
        if set(absent) != set(legal):
            raise ValueError(f"Unexplained raw price gaps for {code}: {absent.difference(legal)}")
        # Only previously authenticated halts carry the earlier raw valuation.
        quotes["open"] = quotes["open"].fillna(quotes["close"].ffill())
        quotes["close"] = quotes["close"].ffill()
        if not np.isfinite(quotes.to_numpy()).all() or (quotes <= 0).any().any():
            raise ValueError(f"Invalid raw marks for {code}")
        action = load_dated_csv(FROZEN_DATA / f"etf_{code}_actions.csv")
        plain[OPEN[i]], plain[CLOSE[i]] = quotes["open"].to_numpy(), quotes["close"].to_numpy()
        plain[SPLITS[i]] = action["shares_per_old_share"].reindex(dates, fill_value=1).to_numpy(float)
        plain[DIVIDENDS[i]] = action["dividend_per_old_share"].reindex(dates, fill_value=0).to_numpy(float)
    return plain, adjusted, marks, manifest


def orders_for(market, marks, manifest):
    schedule = build_signal_schedule(marks, market)
    lookup = {key: initial_order(market, ratio) for key, ratio in FIXED_WEIGHTS.items()}
    for key, field in (("rotation_75", "main_target_growth_when_growth_is_cheap"),
                       ("rotation_100", "comparator_target_growth_when_growth_is_cheap")):
        lookup[key] = rotation_orders(schedule, manifest[field])
    return lookup
