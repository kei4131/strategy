"""Run the frozen study offline from the archived inputs."""

import argparse
from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
import json
import logging
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from src.config import DATA_DIR, EXECUTION, GROWTH_TILT_WEIGHT, ROOT, STRATEGY
from src.market_data import load_calendar, load_etf_market, load_indices
from tracker.config import SHANGHAI
from tracker.research import compute
from tracker.store import Snapshot

from . import charts
from .config import CUTOFF, FROZEN_DATA, OUTPUT_DIR, RANDOM_SEED, SNAPSHOT_ID
from .experiments import monte_carlo, parameters
from .sources import actions_check, cross_validate, long_history, read_manifest
from .statistics import baseline_statistics, grid_statistics, paired_statistics
from .stress import observed_windows, stress_cases, system_stresses


def json_out(path, value):
    def fallback(obj):
        if isinstance(obj, pd.Timestamp):
            return obj.date().isoformat() if pd.notna(obj) else None
        if isinstance(obj, np.generic):
            return obj.item()
        if obj is pd.NaT:
            return None
        raise TypeError(f"Unsupported JSON type {type(obj)}")
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=fallback, allow_nan=False) + "\n",
                    encoding="utf-8")


def csv_out(path, frame):
    frame.to_csv(path, encoding="utf-8-sig", index=False, date_format="%Y-%m-%d")


def hashes(folder, files):
    return {path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest() for path in sorted(files)}


def freeze(output, frozen, stats):
    strategy_files = [
        ROOT / name for name in ("src/config.py", "src/market_data.py", "src/indicator.py", "src/signal.py",
                                 "stage2/engine.py", "stage2/analysis.py", "tracker/research.py")
    ]
    probe = hashes(ROOT, strategy_files)
    experiment = hashes(ROOT, [path for path in (ROOT / "stage4").rglob("*.py")])
    signature = lambda data: sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()
    snap = Snapshot(SNAPSHOT_ID, frozen, CUTOFF, None)
    baseline = compute(snap)
    state = baseline.state.copy()
    state = {key: (None if val is pd.NaT else val) for key, val in state.items()}
    full = stats.loc[stats["period"].eq("historical_full")].set_index("strategy")
    fields = ["ending_nav", "cagr", "max_drawdown", "sharpe", "executions", "rebalances", "transaction_cost"]
    payload = {
        "strategy_version": "rotation-75-stage3-frozen-v1",
        "data_cutoff_Asia_Shanghai": CUTOFF,
        "snapshot_id": SNAPSHOT_ID,
        "frozen_input_files": hashes(frozen, list(frozen.glob("*.csv"))),
        "main_target_growth_when_growth_is_cheap": GROWTH_TILT_WEIGHT,
        "comparator_target_growth_when_growth_is_cheap": 1.0,
        "signal_parameters": asdict(STRATEGY),
        "execution_parameters": {**asdict(EXECUTION), "cost_rate": EXECUTION.cost_rate},
        "execution_convention": "close-confirmed; next jointly tradable ETF open; one signal month and one fill month; drift",
        "fixed_state_at_cutoff": state,
        "baseline_performance": {key: {name: float(full.at[key, name]) for name in fields} for key in full.index},
        "code_version": signature(probe),
        "code_files_sha256": probe,
        "stage4_code_version": signature(experiment),
        "stage4_files_sha256": experiment,
        "randomization_seed": RANDOM_SEED,
        "research_run_library_versions": {"numpy": np.__version__, "pandas": pd.__version__},
        "next_point_in_time_tracking": "first subsequently verified session after 2026-12-04",
    }
    json_out(output / "frozen_baseline.json", payload)
    for variant in ("rotation_75", "rotation_100"):
        daily, trades = baseline.portfolios[variant]
        csv_out(output / f"frozen_{variant}_daily.csv", daily)
        csv_out(output / f"frozen_{variant}_trades.csv", trades)
    return payload


def run(frozen, source, output):
    manifest = read_manifest(source)
    output.mkdir(parents=True, exist_ok=False)
    chart_dir = output / "charts"
    chart_dir.mkdir()
    shutil.copytree(source, output / "source_data")
    log = logging.getLogger("stage4")
    log.setLevel(logging.INFO)
    log.addHandler(logging.FileHandler(output / "run.log", encoding="utf-8"))

    def note(text):
        message = f"{datetime.now(SHANGHAI).isoformat(timespec='seconds')} {text}"
        print(message, flush=True)
        log.info(message)

    try:
        note(f"开始。冻结行情截止 {CUTOFF}，快照 {SNAPSHOT_ID}")
        cal = load_calendar(frozen)
        indices, _ = load_indices(frozen, cal, end_date=CUTOFF)
        market, _ = load_etf_market(cal, frozen, end_date=CUTOFF)
        with TemporaryDirectory(dir=output.parent) as tmp:
            cross, errors, indicator, signals, impact_stats, impact, baseline = cross_validate(
                source, frozen, cal, indices, market, tmp,
            )
            note(f"独立行情校验和组合复算完成，{len(indicator)} 个指数交易日。")
            actions, factor_steps = actions_check(source, frozen)
            extended, longer_path, long_fills, long_coverage = long_history(source, indices, market)
            note(f"长周期 {long_coverage['long_start']} 至 {long_coverage['long_end']}。")
            grid, warmup = parameters(indices, market)
            grid_stats, neighborhood = grid_statistics(grid)
            note(f"参数组合完成 {len(grid)} 组。")
            draws, mc, budgets = monte_carlo(market, baseline)
            pair = paired_statistics(draws)
            note(f"随机对照完成 {len(draws)} 组策略路径。")
            stress, paths, stress_fills = stress_cases(indices, market, baseline)
            windows = observed_windows(baseline)
            systems, failed_logs = system_stresses(Path(tmp), DATA_DIR, frozen)
            stats = baseline_statistics(baseline)
        note(f"完成 {len(stress)} 条行情压力路径与 {len(failed_logs)} 次数据故障演练。")
        frozen_version = freeze(output, frozen, stats)
        charts.font()
        charts.cross_plot(errors, chart_dir)
        charts.history_plot(longer_path, chart_dir)
        charts.grid_plots(grid, chart_dir)
        charts.random_plot(draws, mc, chart_dir)
        charts.stress_plot(paths, chart_dir)
        artifacts = {
            "cross_quote_summary": cross, "cross_quote_differences": errors,
            "cross_indicator_daily": indicator, "cross_signal_dates": signals,
            "cross_performance": impact_stats, "cross_etf_actions": actions, "cross_etf_factor_steps": factor_steps,
            "long_performance": extended, "long_daily": longer_path, "long_trades": long_fills,
            "parameter_grid": grid, "parameter_warmup": warmup, "parameter_distribution": grid_stats,
            "parameter_neighborhood": neighborhood, "monte_carlo": draws, "monte_carlo_summary": mc,
            "monte_carlo_paired": pair, "stress_results": stress, "stress_daily": paths, "stress_trades": stress_fills,
            "stress_system": systems, "stress_observed_windows": windows, "statistical_reliability": stats,
        }
        for name, table in artifacts.items():
            csv_out(output / f"{name}.csv", table)
        for name, value in {"cross_impact": impact, "long_coverage": long_coverage,
                            "monte_carlo_constraints": budgets, "stress_system_logs": failed_logs}.items():
            json_out(output / f"{name}.json", value)
        from .report import write_all
        write_all(output, manifest, cross, impact, signals, impact_stats, actions,
                  extended, long_coverage, grid, grid_stats, neighborhood, warmup,
                  mc, pair, budgets, stress, systems, windows, stats, frozen_version)
        note("第四阶段报告与图表生成成功。")
    except Exception:
        log.exception("研究运行失败")
        raise
    finally:
        for handler in list(log.handlers):
            handler.close()
            log.removeHandler(handler)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source-dir", type=Path, default=OUTPUT_DIR / "source_data")
    cli.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = cli.parse_args()
    output = args.output_dir.resolve()
    if output.exists():
        cli.error("第四阶段结果必须写入新目录")
    run(FROZEN_DATA.resolve(), args.source_dir.resolve(), output)


if __name__ == "__main__":
    main()
