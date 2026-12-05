"""Frozen data, comparable index panels and explicit calendar gaps."""

from hashlib import sha256

import numpy as np
import pandas as pd

from src.indicator import calculate_percentiles
from src.market_data import load_calendar, load_dated_csv, load_indices
from src.signal import mark_candidates
from stage5.capital.market import verify_manifest

from .config import CUTOFF, FROZEN_DATA, PERIODS, PUBLICATION, SOURCE, SOURCES


def valid_close(path, sessions):
    raw = load_dated_csv(path).loc[:CUTOFF, "close"]
    numeric = pd.to_numeric(raw, errors="coerce")
    values = numeric.where(numeric.gt(0) & np.isfinite(numeric))
    return raw, values.reindex(sessions)


def augment(panel):
    result = panel.copy()
    for kind in ("price", "total"):
        g, d = f"growth_{kind}", f"dividend_{kind}"
        if g not in result:
            continue
        result[f"ratio_{kind}"] = result[g] / result[d]
        result[f"log_growth_{kind}"], result[f"log_dividend_{kind}"] = np.log(result[g]), np.log(result[d])
        result[f"log_ratio_{kind}"] = np.log(result[f"ratio_{kind}"])
        for asset in ("growth", "dividend", "ratio"):
            log = result[f"log_{asset}_{kind}"]
            result[f"dlog_{asset}_{kind}"] = log.diff()
            result[f"return_{asset}_{kind}"] = np.expm1(log.diff())
    return result


def coverage(name, values, first, last, *, source, publication="", calendar=None, **extra):
    clean = values.dropna()
    expected = values.index if calendar is None else calendar
    missing = expected.difference(clean.index)
    return dict(
        series=name, requested_start=first, requested_end=last, actual_start=clean.index.min(),
        actual_end=clean.index.max(), valid=len(clean), expected=len(expected), missing=len(missing),
        missing_dates="|".join(d.strftime("%Y-%m-%d") for d in missing), source=source,
        publication=publication,
        before_publication=int((clean.index < pd.Timestamp(publication)).sum()) if publication else None, **extra,
    )


def prepare():
    freeze = verify_manifest()
    calendar = load_dated_csv(SOURCE / "calendar_full.csv").index
    calendar = calendar[(calendar >= "2010-06-01") & (calendar <= CUTOFF)]
    joint = pd.DataFrame(index=calendar)
    rows, hashes = [], {}
    for name, (file, code, publisher) in SOURCES.items():
        path = SOURCE / file
        raw, joint[name] = valid_close(path, calendar)
        hashes[file] = sha256(path.read_bytes()).hexdigest()
        pub = PUBLICATION.get(code, "")
        rows.append(coverage(name, joint[name], calendar[0], CUTOFF, source=f"{publisher}/{file}",
                             publication=pub, raw_first=raw.index.min(),
                             off_calendar_in_window=len(raw.loc[calendar[0]:].index.difference(calendar)),
                             publication_reference="H30269 family cutoff only" if code == "H20269" else "own"))
    hashes["calendar_full.csv"] = sha256((SOURCE / "calendar_full.csv").read_bytes()).hexdigest()
    frozen, _ = load_indices(FROZEN_DATA, load_calendar(FROZEN_DATA), end_date=CUTOFF)
    frozen = frozen.set_index("date").rename(columns={"close_growth": "growth_price",
                                                       "close_dividend": "dividend_price"})
    observed = joint.dropna()
    regimes = {}
    for label, begin in PERIODS.items():
        common = observed.loc[begin:]
        expected = joint.loc[begin:].index
        rows.append(coverage(label, common["growth_price"], begin, CUTOFF,
                             source="CNI and CSI, four-close intersection", calendar=expected,
                             publication=PUBLICATION["H30269"]))
        regimes[label] = augment(common)
        if label == "long_2010_joint":
            internal = expected[(expected >= common.index[0]) & (expected <= common.index[-1])].difference(common.index)
            if len(internal):
                tail = common.loc[common.index > internal[-1]]
                rows.append(coverage(label + "_continuous_tail", tail["growth_price"], tail.index[0], CUTOFF,
                                     source="CNI and CSI, uninterrupted tail of four-close intersection",
                                     calendar=expected[expected >= tail.index[0]], publication=PUBLICATION["H30269"]))
    for label, begin in (("frozen_strategy_2014", "2014-01-02"), ("frozen_etf_2019", "2019-01-18")):
        sub = frozen.loc[begin:, ["growth_price", "dividend_price"]]
        rows.append(coverage(label, sub["growth_price"], begin, CUTOFF, source="Stage 4 frozen strategy",
                             calendar=calendar[calendar >= begin]))
        regimes[label] = augment(sub)
    # Retain the full calendar for future-horizon endpoints and do not fabricate missing returns.
    aligned = augment(joint).join(augment(frozen[["growth_price", "dividend_price"]]).add_prefix("frozen_"))
    signal = mark_candidates(calculate_percentiles(frozen[["ratio"]].reset_index()), include_streak=True)
    inputs = {"long_sources_sha256": hashes, "frozen_sources_sha256": freeze["frozen_input_files"],
              "frozen_code_sha256": freeze["code_files_sha256"], "snapshot_id": freeze["snapshot_id"],
              "version": freeze["strategy_version"], "signal_parameters": freeze["signal_parameters"]}
    return aligned, regimes, pd.DataFrame(rows), signal.set_index("date"), inputs
