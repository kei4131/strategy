"""Run the complete Stage 5.1 cohort and save its research outputs."""

import argparse
from datetime import datetime
import json
import logging
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from .config import CAPITALS, OUTPUT, ROTATIONS
from .experiments import CASH_FIELDS, CASE_FIELDS, Export, convergence, frequency, validate_frozen
from .ledger import Tape
from .market import load_research_market, orders_for


def write_csv(output, path, table):
    table.to_csv(output / path, index=False, encoding="utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="new or empty result directory")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("Choose a new or empty output directory to preserve existing research.")
    output.mkdir(parents=True, exist_ok=True)
    logging.Formatter.converter = lambda *_: datetime.now(ZoneInfo("Asia/Shanghai")).timetuple()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s Asia/Shanghai %(message)s",
                        handlers=[logging.FileHandler(output / "run.log", encoding="utf-8"),
                                  logging.StreamHandler(sys.stdout)])
    log = logging.getLogger(__name__)
    log.info("Stage 5.1; frozen dataset only; Python %s", sys.version.split()[0])
    raw, adjusted, marks, manifest = load_research_market()
    log.info("Verified frozen input and core code SHA-256; snapshot %s; %s ETF sessions; %s jointly blocked",
             manifest["snapshot_id"], len(raw), (~raw["tradable"]).sum())
    frozen = validate_frozen(Tape.read(raw), adjusted, orders_for(raw, marks, manifest), manifest)
    log.info("Both frozen strategies matched daily NAV, cost and Stage 4 performance")
    export = Export(output)
    results, targets, actions = export.execute(raw, marks, manifest, log)
    main_results = results.query("scenario == 'main'")
    fee_results = main_results.query("rounding != 'fractional'").copy()
    decomp = fee_results[["proportional_effect", "lot_and_cash_effect", "minimum_increment_effect"]].sum(axis=1)
    if (decomp - fee_results["annualized_gap_to_ideal"]).abs().max() > 1e-12:
        raise AssertionError("Fee decomposition failed")
    stress = results.query("scenario in ['price_level', 'fee_shock', 'later_start']")
    frequency_results = frequency(results, export.orders, targets)
    converged = convergence(main_results)
    rotation_checks = converged[converged.strategy.isin(ROTATIONS)]
    if not rotation_checks.groupby("measure")["smaller_at_high_capital"].mean().gt(.5).all():
        raise AssertionError("Aggregate convergence check failed for the frozen market")
    write_csv(output, "capital_performance.csv", main_results)
    write_csv(output, "fee_sensitivity.csv", fee_results)
    write_csv(output, "case_index.csv", results)
    write_csv(output, "allocation_error.csv", targets)
    write_csv(output, "cash_utilization.csv", results[CASE_FIELDS + CASH_FIELDS])
    write_csv(output, "corporate_actions.csv", actions)
    write_csv(output, "stress_tests.csv", stress)
    write_csv(output, "switch_frequency.csv", frequency_results)
    write_csv(output, "convergence.csv", converged)
    audit = {
        "strategy_version": manifest["strategy_version"], "snapshot_id": manifest["snapshot_id"],
        "cutoff": manifest["data_cutoff_Asia_Shanghai"], "sessions": len(raw),
        "case_count": len(results), "main_cases": len(main_results), "stress_ledgers": len(stress),
        "daily_rows": int(results.sessions.sum()), "filled_orders": len(export.orders),
        "stress_frequency_estimates": len(frequency_results), "principal_count": len(CAPITALS),
        "jointly_blocked_days": raw.loc[~raw["tradable"], "date"].dt.strftime("%Y-%m-%d").tolist(),
        "frozen_comparison": frozen,
    }
    (output / "frozen_validation.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    from .plots import make_charts
    from .report import make_report
    make_charts(output, main_results, stress, frequency_results)
    make_report(output, audit, main_results, fee_results, stress, frequency_results, converged)
    log.info("Completed %s simulation cases, %s daily rows, %s filled orders; files at %s",
             audit["case_count"], audit["daily_rows"], audit["filled_orders"], output)


if __name__ == "__main__":
    main()
