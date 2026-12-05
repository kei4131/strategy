"""Run the stage-two study using immutable inputs from the existing project."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from src.config import DATA_DIR, EXECUTION, RESULTS_DIR, ROOT
from src.indicator import calculate_percentiles
from src.market_data import load_calendar, load_etf_market, load_indices
from src.signal import mark_candidates

from .analysis import periods, sensitivity, skipped_events, stage_contributions, starting_dates
from .audit import audit_phase1
from .engine import build_signal_schedule, run_experiments
from .plots import plot_annual, plot_contributions, plot_curves, plot_signals, plot_weights


def save_csv(frame, path):
    frame.to_csv(path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")


def save_json(obj, path):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def verify_input_fingerprints(data_dir):
    checksums = {}
    for name in ("399006.csv", "H30269.csv"):
        checksums[name] = sha256((data_dir / name).read_bytes()).hexdigest()
    for manifest in ("etf_snapshot.json", "etf-repair_snapshot.json"):
        recorded = json.loads((data_dir / manifest).read_text(encoding="utf-8"))["sha256"]
        for name, expected in recorded.items():
            actual = sha256((data_dir / name).read_bytes()).hexdigest()
            if actual != expected:
                raise ValueError(f"Input differs from original market snapshot: {name}")
            checksums[name] = actual
    return checksums


def validate_experiments(experiments):
    for daily, trades in experiments.values():
        base = daily["prior_close_nav"].iloc[0]
        np.testing.assert_allclose(daily["nav"], base * (1 + daily["daily_return"]).cumprod(), atol=1e-7)
        np.testing.assert_allclose(daily["nav"] - daily["prior_close_nav"],
                                   daily["overnight_pnl"] + daily["intraday_pnl"] - daily["cost"], atol=1e-7)
        np.testing.assert_allclose(daily[["growth_weight", "dividend_weight", "cash_weight"]].sum(axis=1), 1)
        np.testing.assert_allclose(trades["cost"], (trades["sell_notional"] + trades["buy_notional"]) * EXECUTION.cost_rate)
        np.testing.assert_allclose(daily["cost"].sum(), trades["cost"].sum())
        assert daily.loc[daily["executed"], "date"].tolist() == trades["date"].tolist()


def run(data_dir, phase1_dir, output):
    checksums = verify_input_fingerprints(data_dir)
    calendar = load_calendar(data_dir)
    indices, index_audit = load_indices(data_dir, calendar)
    market, etf_audit = load_etf_market(calendar, data_dir)
    ranks = calculate_percentiles(indices)
    candidates = mark_candidates(ranks)
    schedule = build_signal_schedule(candidates, market)
    experiments = run_experiments(market, schedule)
    validate_experiments(experiments)
    audit = audit_phase1(data_dir, phase1_dir, indices, market, schedule, experiments["rotation_100"])
    statistics, yearly = periods(experiments)
    stages = stage_contributions(experiments)
    start_panel = starting_dates(candidates, market, schedule)
    omitted = skipped_events(market, schedule)
    parameter_panel = sensitivity(indices, market, schedule)

    output.mkdir(parents=True, exist_ok=False)
    charts = output / "charts"
    charts.mkdir()
    for key, (daily, trades) in experiments.items():
        folder = output / "strategies" / key
        folder.mkdir(parents=True)
        save_csv(daily, folder / "daily.csv")
        save_csv(trades, folder / "trades.csv")
    for filename, frame in {
        "performance": statistics, "annual_returns": yearly, "stage_contributions": stages,
        "start_date_experiments": start_panel, "omitted_events": omitted, "sensitivity": parameter_panel,
        "index_signals": ranks.merge(
            schedule[["date", "signal", "planned_execution_date"]], on="date", how="left", validate="one_to_one",
        ).merge(candidates[["date", "candidate", "confirmed"]], on="date", validate="one_to_one"),
    }.items():
        save_csv(frame, output / f"{filename}.csv")
    save_json(audit, output / "phase1_audit.json")
    save_json({"sha256": checksums, "index": index_audit, "etf": etf_audit}, output / "data_audit.json")

    weighted = experiments["rotation_75"]
    plot_curves(experiments, charts)
    plot_weights(*weighted, charts)
    plot_annual(yearly, charts)
    plot_signals(ranks, weighted[1], charts)
    plot_contributions(stages, charts)
    from .report import write_report
    write_report(output, statistics, yearly, stages, start_panel, omitted, parameter_panel, audit, experiments)
    return statistics


def main():
    parser = argparse.ArgumentParser(description="Run additive stage-two historical research")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--phase1-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results_stage2")
    args = parser.parse_args()
    destination = args.output_dir.resolve()
    if destination.exists() or any(
        destination.is_relative_to(source.resolve()) for source in (args.data_dir, args.phase1_dir)
    ):
        parser.error("--output-dir must be a new directory outside data and first-stage results")
    result = run(args.data_dir, args.phase1_dir, destination)
    print(result.loc[result["period"].eq("full"), [
        "strategy", "ending_nav", "cagr", "max_drawdown", "executions",
    ]].to_string(index=False))
    print(f"Reports: {destination}")


if __name__ == "__main__":
    main()
