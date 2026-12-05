"""Build and export the principal, cost, rounding and stress experiments."""

from contextlib import ExitStack
from dataclasses import asdict
from itertools import product

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.config import EXECUTION
from stage2.engine import simulate as frozen_simulate

from .config import (
    BASE_FEES, CAPITALS, COMMISSION_BPS, Fees, HIGH_FEES, LOT, MINIMUMS, ROTATIONS, ROUNDING,
    STRATEGIES,
)
from .ledger import Tape, simulate
from .market import CLOSE, DIVIDENDS, OPEN, orders_for


STRESS_STARTS = ("2020-01-02", "2021-01-04", "2023-01-03", "2024-01-02")
PRICE_SCALES = (.5, 2., 4., 8.)
SHOCK_DATE = pd.Timestamp("2024-01-10")
SHOCK_FEES = Fees(5, 65, 2)
STRESS_BASE = Fees(1, 3, 2)
CASH_FIELDS = [
    "mean_idle_cash", "mean_active_idle_cash", "mean_full_period_utilization", "mean_utilization",
    "initial_cash_after_first_target", "final_cash", "unfunded_buy_orders", "lot_blocked_buy_orders",
    "partial_buy_cash_limited", "missed_no_fill_targets", "missing_dual_targets",
]
CASE_FIELDS = [
    "case_id", "initial_capital", "strategy", "scenario", "cost_scenario", "rounding",
    "minimum", "commission_bps", "slippage_bps", "price_scale", "start", "end",
]


def validate_frozen(tape, adjusted, schedules, manifest):
    record = {}
    for strategy in ROTATIONS:
        frozen_daily, _ = frozen_simulate(adjusted, schedules[strategy], EXECUTION)
        raw = simulate(tape, schedules[strategy], 100000, BASE_FEES)
        np.testing.assert_array_equal(raw.daily["date"].to_numpy(), frozen_daily["date"].to_numpy())
        np.testing.assert_allclose(raw.daily["nav"], frozen_daily["nav"], atol=1e-7, rtol=1e-12)
        np.testing.assert_allclose(raw.daily["cost"], frozen_daily["cost"], atol=1e-7, rtol=1e-12)
        expected = manifest["baseline_performance"][strategy]
        for key, value in expected.items():
            np.testing.assert_allclose(raw.summary[key], value, atol=1e-7, rtol=1e-12)
        record[strategy] = {
            "checked_metrics": expected, "sessions": len(raw.daily),
            "max_absolute_daily_nav_difference": float((raw.daily["nav"] - frozen_daily["nav"]).abs().max()),
            "max_absolute_daily_cost_difference": float((raw.daily["cost"] - frozen_daily["cost"]).abs().max()),
            "execution_dates": raw.daily.loc[raw.daily["executed"], "date"].dt.strftime("%Y-%m-%d").tolist(),
        }
    return record


class Export:
    def __init__(self, output):
        self.output = output
        self.summaries, self.targets, self.actions, self.orders = [], [], [], []
        self.serial = 0
        (output / "daily_ledgers").mkdir()
        (output / "trade_logs").mkdir()

    def case(self, writer, strategy, scenario, fee, rounding, result, *, scale=1., reference=np.nan,
             cost_scenario="grid"):
        self.serial += 1
        case = f"C{self.serial:05d}"
        meta = dict(case_id=case, strategy=strategy, scenario=scenario, rounding=rounding,
                    cost_scenario=cost_scenario, price_scale=scale, **asdict(fee))
        stats = dict(**meta, **result.summary, reference_cagr=reference,
                     annualized_gap_to_ideal=result.summary["cagr"] - reference)
        self.summaries.append(stats)
        for collection, new_rows in ((self.targets, result.targets), (self.actions, result.actions),
                                     (self.orders, result.orders)):
            collection.extend({**meta, "initial_capital": stats["initial_capital"], **row} for row in new_rows)
        daily = result.daily.assign(case_id=case)
        # A single schema covers both exact integer ledgers and fractional control ledgers.
        for column in ("growth_shares", "dividend_shares", "growth_net_filled", "dividend_net_filled"):
            daily[column] = daily[column].astype(float)
        writer.write_table(pa.Table.from_pandas(daily, preserve_index=False))
        return stats

    def main_grid(self, writer, tape, schedules, principal):
        benchmarks = {}
        for name, plan in schedules.items():
            for bp in (*COMMISSION_BPS, HIGH_FEES.commission_bps):
                fee = Fees(0, bp, BASE_FEES.slippage_bps)
                result = simulate(tape, plan, principal, fee)
                reference = result.summary["cagr"] if bp == BASE_FEES.commission_bps else np.nan
                row = self.case(writer, name, "main" if bp == BASE_FEES.commission_bps else "fee_reference",
                                fee, "fractional", result, reference=reference,
                                cost_scenario="high_67" if bp == HIGH_FEES.commission_bps else "grid")
                benchmarks[name, bp] = row["cagr"]
        fee_grid = [Fees(m, bp, BASE_FEES.slippage_bps) for bp, m in product(COMMISSION_BPS, MINIMUMS)]
        for name, rounding in product(schedules, ROUNDING):
            ideal = benchmarks[name, BASE_FEES.commission_bps]
            no_floor = {}
            for fee in [*fee_grid, HIGH_FEES]:
                result = simulate(tape, schedules[name], principal, fee, lot=LOT, rounding=rounding)
                row = self.case(writer, name, "main", fee, rounding, result, reference=ideal,
                                cost_scenario="high_67" if fee == HIGH_FEES else "grid")
                equal_rate = benchmarks[name, fee.commission_bps]
                if fee.minimum == 0:
                    no_floor[fee.commission_bps] = row["cagr"]
                no_floor_cagr = no_floor[fee.commission_bps]
                row.update(
                    same_rate_ideal_cagr=equal_rate,
                    same_rate_ideal_gap=row["cagr"] - equal_rate,
                    proportional_effect=equal_rate - ideal,
                    lot_and_cash_effect=no_floor_cagr - equal_rate,
                    minimum_increment_effect=row["cagr"] - no_floor_cagr,
                )
        return benchmarks

    def stress(self, writer, tape, schedules, principal, price_tapes, starts, benchmarks):
        for name, rounding in product(ROTATIONS, ROUNDING):
            reference = benchmarks[name, BASE_FEES.commission_bps]
            for scale, changed in price_tapes.items():
                result = simulate(changed, schedules[name], principal, STRESS_BASE, lot=LOT, rounding=rounding)
                self.case(writer, name, "price_level", STRESS_BASE, rounding, result, scale=scale,
                          reference=reference, cost_scenario="price_scale")
            result = simulate(tape, schedules[name], principal, STRESS_BASE, lot=LOT, rounding=rounding,
                              fee_change=(SHOCK_DATE, SHOCK_FEES))
            self.case(writer, name, "fee_shock", STRESS_BASE, rounding, result,
                      reference=reference, cost_scenario="min5_plus_67_from_2024_01_10")
        for shorter, by_strategy in starts:
            for name in ROTATIONS:
                plan = by_strategy[name]
                ideal = simulate(shorter, plan, principal, BASE_FEES)
                reference = ideal.summary["cagr"]
                self.case(writer, name, "later_start", BASE_FEES, "fractional", ideal, reference=reference)
                for rounding in ROUNDING:
                    result = simulate(shorter, plan, principal, STRESS_BASE, lot=LOT, rounding=rounding)
                    self.case(writer, name, "later_start", STRESS_BASE, rounding, result, reference=reference)

    def execute(self, raw, marks, manifest, log, principals=CAPITALS):
        tape = Tape.read(raw)
        schedules = orders_for(raw, marks, manifest)
        price_tapes = {}
        scaled_fields = OPEN + CLOSE + DIVIDENDS
        for scale in PRICE_SCALES:
            scaled = raw.copy()
            scaled[scaled_fields] *= scale
            price_tapes[scale] = Tape.read(scaled)
        starts = []
        for date in STRESS_STARTS:
            subset = raw[raw["date"] >= date].reset_index(drop=True)
            starts.append((Tape.read(subset), orders_for(subset, marks, manifest)))
        initial = simulate(tape, schedules["rotation_75"], principals[0], BASE_FEES).daily
        for column in ("growth_shares", "dividend_shares", "growth_net_filled", "dividend_net_filled"):
            initial[column] = initial[column].astype(float)
        schema = pa.Schema.from_pandas(initial.assign(case_id="example"), preserve_index=False)
        for principal in principals:
            start_cases, start_orders = self.serial, len(self.orders)
            path = self.output / "daily_ledgers" / f"{principal}.parquet"
            with pq.ParquetWriter(path, schema, compression="zstd") as writer:
                benchmarks = self.main_grid(writer, tape, schedules, principal)
                self.stress(writer, tape, schedules, principal, price_tapes, starts, benchmarks)
            new_orders = pd.DataFrame(self.orders[start_orders:])
            new_orders.to_csv(self.output / "trade_logs" / f"{principal}.csv", index=False, encoding="utf-8-sig")
            log.info("Principal %s: %s full sequential ledgers, %s filled ETF orders",
                     principal, self.serial - start_cases, len(new_orders))
        return pd.DataFrame(self.summaries), pd.DataFrame(self.targets), pd.DataFrame(self.actions)


def frequency(frame, orders, targets):
    grid = frame.query(
        "scenario == 'main' and commission_bps == 3 and rounding != 'fractional' and strategy in @ROTATIONS"
    )
    orders = pd.DataFrame(orders)
    fills = orders.merge(targets[["case_id", "date", "is_initial_target"]], on=["case_id", "date"])
    subsequent = fills[~fills["is_initial_target"]].groupby("case_id").agg(
        observed_orders=("date", "size"), floor_uplift=("commission_floor_uplift", "sum"),
        total_fees=("commission", "sum"), observed_slippage=("slippage", "sum"),
    )
    grid = grid.merge(subsequent, on="case_id", how="left").fillna(
        dict(observed_orders=0, floor_uplift=0, total_fees=0, observed_slippage=0)
    )
    rows = []
    for _, r in grid.iterrows():
        opportunities = r.scheduled_targets - 1
        for frequency_per_year in (1, 2, 3):
            repeats = frequency_per_year / opportunities
            rows.append({**r.loc[CASE_FIELDS].to_dict(), "assumed_switches_per_year": frequency_per_year,
                         "historical_later_intentions": opportunities,
                         "historical_orders_per_intention": r.observed_orders / opportunities,
                         "annual_floor_uplift_estimate": r.floor_uplift * repeats,
                         "annual_floor_uplift_on_initial": r.floor_uplift * repeats / r.initial_capital,
                         "annual_all_hit_floor_envelope": r.observed_orders * repeats * r.minimum,
                         "annual_commission_estimate": r.total_fees * repeats,
                         "annual_slippage_estimate": r.observed_slippage * repeats})
    return pd.DataFrame(rows)


def convergence(main):
    rows = main.query("commission_bps == 3 and cost_scenario == 'grid' and rounding != 'fractional'").assign(
        absolute_gap=lambda rows: rows.annualized_gap_to_ideal.abs()
    )
    measures = ("absolute_gap", "mean_target_error", "mean_active_idle_cash")
    output = []
    for names, group in rows.groupby(["strategy", "rounding", "minimum"]):
        for measure in measures:
            low = group.loc[group.initial_capital <= 5000, measure].median()
            high = group.loc[group.initial_capital >= 30000, measure].median()
            output.append(dict(zip(("strategy", "rounding", "minimum"), names),
                               measure=measure, median_at_or_below_5000=low, median_at_or_above_30000=high,
                               smaller_at_high_capital=bool(high < low)))
    return pd.DataFrame(output)
