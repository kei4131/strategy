import argparse
from pathlib import Path
import json

import pandas as pd

from src.backtest import buy_and_hold, run_backtest
from src.config import DATA_DIR, ETF_CODES, RESULTS_DIR, STRATEGY
from src.indicator import calculate_percentiles
from src.market_data import CALENDAR_NAME, load_calendar, load_etf_market, load_indices
from src.reporting import period_results, plot_portfolio, plot_signals, sensitivity
from src.signal import generate_signals, mark_candidates
from validate_signals import validate_signals


def write_csv(data, path):
    data.to_csv(path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")


def write_json(data, path):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def study_signals(args, calendar):
    indices, audit = load_indices(args.data_dir, calendar)
    indicators = calculate_percentiles(indices, STRATEGY.window, include_today=STRATEGY.include_today)
    signals = generate_signals(indicators)
    validation = validate_signals(signals)
    audit["signal_validation"] = validation
    for name, frame in [("merged", indices), ("indicator", indicators), ("signals", signals)]:
        write_csv(frame, args.output_dir / f"{name}.csv")
    write_json(audit, args.output_dir / "index_audit.json")
    plot_signals(signals, args.output_dir / "signals.png")
    print("Index signal validation passed:", validation)
    return indices, indicators


def study_etfs(args, calendar, indices, indicators):
    market, audit = load_etf_market(calendar, args.data_dir)
    daily, trades = run_backtest(mark_candidates(indicators), market)
    benchmarks = {direction: buy_and_hold(market, direction) for direction in ETF_CODES}
    rows = []
    for name, frame in [("rotation", daily), *benchmarks.items()]:
        for period, metrics in period_results(frame).items():
            rows.append({"strategy": name, "period": period, **metrics})
    model_results = pd.DataFrame(rows)
    write_csv(daily, args.output_dir / "daily_backtest.csv")
    write_csv(trades, args.output_dir / "trades.csv")
    write_csv(model_results, args.output_dir / "performance.csv")
    write_csv(sensitivity(indices, market, daily), args.output_dir / "sensitivity.csv")
    write_json(audit, args.output_dir / "etf_audit.json")
    plot_portfolio(daily, benchmarks, args.output_dir / "portfolio.png")
    print(model_results.loc[model_results["strategy"].eq("rotation")].to_string(index=False))


def main():
    parser = argparse.ArgumentParser(description="Index percentile rotation research with ETF execution")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--signals-only", action="store_true")
    args = parser.parse_args()
    if args.output_dir.resolve().is_relative_to(args.data_dir.resolve()):
        parser.error("--output-dir must be outside --data-dir")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    calendar = None
    if not args.signals_only or (args.data_dir / CALENDAR_NAME).exists():
        calendar = load_calendar(args.data_dir)
    indices, indicators = study_signals(args, calendar)
    if not args.signals_only:
        study_etfs(args, calendar, indices, indicators)
    print(f"Reports: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
