"""Run the stage 5.2-B experiments without writing to frozen outputs."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import logging
from pathlib import Path
import platform
import subprocess
import sys

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.mechanism.data import prepare

from .events import KINDS, HORIZONS, MIN_EVENTS, anchors_experiment, compare, state_series, summary
from .prediction import BINS, MIN_TRAIN, REFIT, RESAMPLES, SEED, experiment
from .recheck import compare_files, independent
from .robustness import diagnostic_history, robust, state_models


def paired_anchors(rows, calendar):
    paired = []
    for group, subset in rows.query("kind in @KINDS").groupby(["kind","horizon","event_type","direction"]):
        first, second = ("candidate","confirmation") if group[2]=="episode" else ("target","fill")
        a,b = [subset[subset.anchor.eq(k)].set_index("event_id") for k in (first,second)]
        both = a[["date","value"]].join(b[["date","value"]],lsuffix="_a",rsuffix="_b",how="inner")
        if both.empty:
            continue
        steps = calendar.get_indexer(both.date_b)-calendar.get_indexer(both.date_a)
        paired.append(dict(kind=group[0],horizon=group[1],event_type=group[2],direction=group[3],
                           first_anchor=first,second_anchor=second,paired_anchors=len(both),
                           median_session_delay=float(np.median(steps)),
                           start=both.date_a.min(),end=both.date_b.max(),
                           **summary(both.value_b-both.value_a)))
    return pd.DataFrame(paired)


def main():
    root = ROOT / "results_stage5"
    default = root / "mechanism_supplement"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=default)
    parser.add_argument("--original-replay", type=Path)
    parser.add_argument("--valuation-attempts", type=Path, default=default/"valuation_source_attempts.csv")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("Use a new result directory.")
    output.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(message)s",
                        handlers=[logging.FileHandler(output/"run.log",encoding="utf-8"),logging.StreamHandler()])
    log = logging.getLogger(__name__)
    original = root/"mechanism"
    replay = args.original_replay or output.with_name(output.name+"_original_replay")
    if not args.original_replay:
        subprocess.run([sys.executable,"-m","stage5.mechanism","--output",str(replay)],check=True)
    panel, regimes, _, signal, hashes = prepare()
    state = state_series(signal,panel.index)
    log.info("Valid state days: %s",state.value_counts().to_dict())
    log.info("B1–B2: matching price and total-return calendars and frozen trade anchors")
    anchor_data, anchor_cases = anchors_experiment(panel,signal,state,ROOT)
    b1 = compare(panel,state)
    b2_pairs = paired_anchors(anchor_cases,panel.index)
    log.info("B3–B4: fixed bins, expanding forecasts, state interactions")
    single,joint,corr,models,pred = experiment(panel,signal)
    nonlinear = state_models(panel,state)
    log.info("B5, B7: unit-root tests and strictly trailing diagnostics")
    old = pd.read_csv(original/"rolling_statistics.csv",parse_dates=["start","end"])
    units = robust(panel,regimes,old)
    history, associations = diagnostic_history(panel,state,old)
    log.info("Original 5.2 independently rerun and saved result tables checked")
    original_tables = compare_files(original,replay)
    recheck = pd.DataFrame(original_tables+independent(original,panel,signal))
    if args.valuation_attempts.is_file():
        attempts = pd.read_csv(args.valuation_attempts)
        attempts_sha = sha256(args.valuation_attempts.read_bytes()).hexdigest()
    else:
        attempts = pd.DataFrame([dict(status="offline_no_acquisition_log",usable_for_pair=False)])
        attempts_sha = None
    frames = {
        "conditional_return_comparison":b1,"event_anchor_comparison":anchor_data,"event_anchor_cases":anchor_cases,
        "anchor_paired_differences":b2_pairs,"percentile_group_statistics":single,"percentile_joint_statistics":joint,
        "percentile_correlations":corr,"predictive_model_results":models,"nonlinear_state_analysis":nonlinear,
        "unit_root_robustness":units,"valuation_source_attempts":attempts,"diagnostic_history":history,
        "diagnostic_associations":associations,"original_mechanism_recheck":recheck,
    }
    for name,frame in frames.items():
        frame.to_csv(output/f"{name}.csv",index=False,encoding="utf-8-sig",lineterminator="\n")
    pred.to_csv(output/"expanding_predictions.csv.gz",index=False,compression={"method":"gzip","mtime":0})
    old_names = [r["check"] for r in original_tables]
    saved_hashes = {}
    for name in old_names:
        saved_hashes[name] = {role:sha256((folder/f"{name}.csv").read_bytes()).hexdigest()
                              for role,folder in (("original",original),("separate_replay",replay))}
    constants = dict(cutoff="2026-12-04",seed=SEED,horizons=HORIZONS,percentile_bins=BINS,min_nonoverlap=MIN_EVENTS,
                     initial_training_labels=MIN_TRAIN,refit_every_sessions=REFIT,
                     train_rule="label_end < first_forecast_session; no shuffle",resamples=RESAMPLES,
                     block_design="paired moving calendar blocks of max(20,2*h), at least 10 blocks; pointwise, descriptive",
                     dfgls_lags=[0,5,10,20],pp_bandwidths=[5,10,20,40],deterministic=["c","ct"],
                     valuation_attempt_input_sha256=attempts_sha,
                     original_recheck_csv_sha256=saved_hashes,
                     code_sha256={f.name:sha256(f.read_bytes()).hexdigest() for f in sorted(Path(__file__).parent.glob("*.py"))},
                     dependencies={package:version(package) for package in ("numpy","pandas","scipy","statsmodels","arch","matplotlib")},
                     python=platform.python_version(),**hashes)
    (output/"experiment_manifest.json").write_text(json.dumps(constants,ensure_ascii=False,indent=2)+"\n","utf-8")
    from .report import render
    render(output,frames,signal)
    log.info("Saved %d result tables and %d original 5.2 checks",len(frames),len(recheck))
