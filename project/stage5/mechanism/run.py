"""Orchestrate frozen-source historical diagnostics and audited outputs."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import logging
from pathlib import Path
import shutil
import platform

import numpy as np
import pandas as pd

from .config import (ALPHAS, BOOTSTRAP_REPS, CUTOFF, FORMS, HORIZONS, MIN_EVENTS, OUTPUT,
                     SEED, STEP, WINDOWS)
from .data import prepare
from .econometrics import (correlogram, engle_granger, integration, reversion, rolling,
                            stationarity, structure)
from .forward import summaries


def save(output, name, rows):
    frame = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    frame.to_csv(output / f"{name}.csv", index=False, encoding="utf-8-sig")
    return frame


def experiments(output, panel, regimes, logger):
    station, pairs, recurrent, acfs, residuals, structural, economics = [], [], [], [], [], [], []
    for sample, period in regimes.items():
        full = panel.loc[period.index[0]:period.index[-1]].index
        gaps = full.difference(period.index)
        # Compressed history is a labelled sensitivity. Full calendar continuity
        # is used after the last gap when the long history contains missing days.
        variants = [(sample, period, len(gaps))]
        if len(gaps):
            variants.append((sample + "_continuous_tail", period.loc[period.index > gaps[-1]], 0))
        for label, frame, ngaps in variants:
            logger.info("Econometrics %s: %d sessions, %d internal quote gaps", label, len(frame), ngaps)
            for kind in ("price", "total"):
                gcol, dcol, rcol = (f"log_{asset}_{kind}" for asset in ("growth", "dividend", "ratio"))
                if rcol not in frame:
                    continue
                meta = dict(sample=label, index_kind=kind, start=frame.index[0], end=frame.index[-1],
                            level_n=len(frame), internal_missing_sessions=ngaps,
                            time_axis="compressed_observed_sessions" if ngaps else "contiguous_trading_sessions")
                g, d, ratio = frame[gcol], frame[dcol], frame[rcol]
                for form in FORMS:
                    stats = {name: stationarity(value, form) for name, value in {
                        "log_growth": g, "log_dividend": d, "dlog_growth": g.diff(), "dlog_dividend": d.diff(),
                        "ratio": np.exp(ratio), "log_ratio": ratio,
                    }.items()}
                    for name, results in stats.items():
                        station.extend({**meta, "series": name, **row} for row in results)
                    grow_i = integration((stats["log_growth"], stats["dlog_growth"]))
                    div_i = integration((stats["log_dividend"], stats["dlog_dividend"]))
                    eligible = "consistent_I1" if grow_i == div_i == "consistent_I1" else f"{grow_i}/{div_i}"
                    for direction, y, x in (("growth_on_dividend", g, d), ("dividend_on_growth", d, g)):
                        info, residual = engle_granger(y, x, form, eligibility=eligible)
                        pairs.append(dict(**meta, direction=direction, growth_integration=grow_i,
                                          dividend_integration=div_i, **info))
                        residuals.append(pd.DataFrame(dict(**meta, direction=direction, form=form,
                                                           date=residual.index, residual=residual.to_numpy())))
                        # Generated-residual AR intervals are descriptive, including in gated rows.
                        label_res = "residual_" + direction + "_" + form
                        recurrent.append(dict(**meta, series=label_res, **reversion(residual, estimated_residual=True)))
                        acfs.append(correlogram(residual).assign(**meta, series=label_res))
                    for test in stats["log_ratio"]:
                        pairs.append({**meta, **test, "direction": "growth_on_dividend",
                                      "growth_integration": grow_i, "dividend_integration": div_i,
                                      "alpha": ratio.mean() if form == "c" else np.nan, "beta": 1.,
                                      "method": "fixed_beta_1_ratio_" + test["test"].lower(),
                                      "eligible": True, "integration_check": "test_fixed_spread_directly"})
                for name, series in (("ratio", np.exp(ratio)), ("log_ratio", ratio)):
                    recurrent.append(dict(**meta, series=name, **reversion(series)))
                    acfs.append(correlogram(series).assign(**meta, series=name))
                structural.extend({**meta, **row} for row in structure(ratio, g, d))
            if "log_ratio_total" in frame:
                changes = frame[["log_ratio_price", "log_ratio_total", "log_growth_price", "log_growth_total",
                                 "log_dividend_price", "log_dividend_total"]].iloc[-1] - frame[
                                     ["log_ratio_price", "log_ratio_total", "log_growth_price", "log_growth_total",
                                      "log_dividend_price", "log_dividend_total"]].iloc[0]
                economics.append(dict(sample=label, start=frame.index[0], end=frame.index[-1],
                                      valid=len(frame), price_relative=np.expm1(changes.log_ratio_price),
                                      total_relative=np.expm1(changes.log_ratio_total),
                                      relative_reinvestment_log_wedge=changes.log_ratio_total-changes.log_ratio_price,
                                      growth_reinvestment_log=changes.log_growth_total-changes.log_growth_price,
                                      dividend_reinvestment_log=changes.log_dividend_total-changes.log_dividend_price))
    results = {
        "stationarity_tests": save(output, "stationarity_tests", station),
        "cointegration_tests": save(output, "cointegration_tests", pairs),
        "mean_reversion": save(output, "mean_reversion", recurrent),
        "structural_breaks": save(output, "structural_breaks", structural),
        "index_return_decomposition": save(output, "index_return_decomposition", economics),
    }
    # Full series are compact CSVs and help independent replication.
    pd.concat(acfs, ignore_index=True).to_csv(output / "acf_pacf.csv", index=False, encoding="utf-8-sig")
    pd.concat(residuals, ignore_index=True)[["sample", "index_kind", "direction", "form", "date", "residual"]].to_csv(
        output / "cointegration_residuals.csv.gz", index=False, encoding="utf-8",
        compression={"method": "gzip", "compresslevel": 6, "mtime": 0})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--valuation-snapshot", type=Path)
    args = parser.parse_args()
    output = args.output
    if output.exists() and any(output.iterdir()):
        parser.error("Choose an empty output directory to retain the existing research.")
    output.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(output / "run.log", encoding="utf-8")])
    log = logging.getLogger("mechanism")
    log.info("Stage 5.2, cutoff %s; seed %d", CUTOFF, SEED)
    panel, regimes, coverage, signal, inputs = prepare()
    save(output, "data_coverage", coverage)
    panel.rename_axis("date").to_csv(output / "index_series.csv", encoding="utf-8-sig")
    results = experiments(output, panel, regimes, log)
    log.info("Trailing windows; no skipped or forward-filled sessions within an evaluated window")
    results["rolling_statistics"] = save(output, "rolling_statistics", pd.concat([
        rolling(panel, kind) for kind in ("price", "total")
    ], ignore_index=True))
    log.info("Forward event study; calendar HAC, nonoverlapping events and Holm")
    forward, independent, intervals = summaries(panel, signal)
    results["forward_relative_returns"] = save(output, "forward_relative_returns", forward)
    save(output, "independent_events", independent)
    save(output, "event_intervals", intervals)
    from .valuation import assess_valuation, diagnostics
    fallback = Path(__file__).parent / "source_data" / "H30269_valuation_extract.csv"
    valuation_input = args.valuation_snapshot if args.valuation_snapshot else fallback if fallback.exists() else None
    coverage_v, analysis, valuation_hashes = assess_valuation(valuation_input)
    if valuation_input:
        shutil.copy2(valuation_input, output / "H30269_valuation_extract.csv")
    results["valuation_coverage"] = save(output, "valuation_coverage", coverage_v)
    save(output, "valuation_analysis", analysis)
    save(output, "diagnostic_candidates", diagnostics())
    parameters = dict(cutoff=CUTOFF, random_seed=SEED, horizons=HORIZONS, rolling_windows=WINDOWS,
                      rolling_stride=STEP, rolling_also_terminal=True, forms=FORMS, alpha_levels=ALPHAS,
                      event_min_nonoverlap=MIN_EVENTS, bootstrap_reps=BOOTSTRAP_REPS,
                      primary_event="frozen dual-window extreme episode start, descriptive",
                      p_adjust="Holm across estimable 3 price definitions x 2 directions x 6 horizons x 2 HAC samples",
                      adf_lags="AIC among 0..min(20, floor(12*(n/100)^0.25))", source_code={
                          path.name: sha256(path.read_bytes()).hexdigest()
                          for path in sorted(Path(__file__).parent.glob("*.py"))
                      },
                      kpss_lags="auto", za_trim=[.10,.15,.20], za_forms=["c","ct","t"],
                      valuation_sha256=valuation_hashes, dependencies={
                          key: version(key) for key in ("numpy","pandas","scipy","statsmodels","matplotlib")
                      }, python=platform.python_version(), **inputs)
    (output / "experiment_manifest.json").write_text(json.dumps(parameters, ensure_ascii=False, indent=2), "utf-8")
    from .report import charts, report
    charts(output, panel, results)
    report(output, coverage, results, intervals)
    log.info("Completed %d stationarity rows, %d rolling rows, %d event episodes",
             len(results["stationarity_tests"]), len(results["rolling_statistics"]), len(intervals))
