"""Check result CSVs independently of the position construction and optimization code."""
from pathlib import Path
import argparse
import json
import hashlib

import numpy as np
import pandas as pd


def verify(out):
    portfolios = pd.read_csv(out/"portfolios.csv.gz")
    holdings = pd.read_csv(out/"holdings.csv.gz", dtype={"tool": str})
    maintenance = pd.read_csv(out/"maintenance.csv")
    steps = pd.read_csv(out/"maintenance_steps.csv.gz")
    assert portfolios.scenario_id.is_unique and maintenance.scenario_id.is_unique
    assert not holdings.duplicated(["scenario_id", "asset"]).any()
    assert not steps.duplicated(["scenario_id", "step", "asset"]).any()
    valid = portfolios[portfolios.result_available].set_index("scenario_id")
    detail = holdings.groupby("scenario_id")[["actual_value", "buy_fee"]].sum()
    assert set(valid.index) == set(detail.index)
    detail = detail.loc[valid.index]
    static_error = (valid.capital - detail.actual_value - detail.buy_fee - valid.cash).abs().max()
    assert static_error < 1e-6
    assert np.allclose(valid.net_value, valid.capital - detail.buy_fee, rtol=0, atol=1e-6)
    etf = holdings[holdings.tool_type.eq("etf")]
    assert ((etf.holding_shares % 100) == 0).all()
    assert (holdings.actual_value >= 0).all() and (valid.cash >= 0).all()
    assert (steps.modeled_units_added >= 0).all()
    assert np.allclose(steps.starting_units + steps.modeled_units_added, steps.modeled_units_held,
                       atol=1e-6, rtol=0)
    deltas = steps.loc[steps.modeled_units_added.gt(0), ["scenario_id", "step", "buy_fee"]]
    assert set(deltas.scenario_id) <= set(maintenance.scenario_id)
    m = maintenance[maintenance.end_cash.notna()].set_index("scenario_id")
    end_error = (m.initial_capital - m.initial_buy_fee + m.added_flow
                 - m.total_buy_fee - m.end_invested - m.end_cash).abs().max()
    assert end_error < 1e-6

    # Example unrelated to the allocation engine: given T2 budgets 750 each.
    growth_spend = 3 * 237 * 1.0002 + 5
    dividend_spend = 5 * 124.5 * 1.0002 + 5
    example = valid.loc["S-core-1500-T2-etf-independent"]
    assert abs(example.cash - (1500 - growth_spend - dividend_spend)) < 1e-8
    assert abs(example.l1_error - ((750-3*237)+(750-5*124.5))/1500) < 1e-12

    core = valid.reset_index().query("case == 'core'").pivot(
        index=["capital", "target", "system"], columns="method", values="l1_error")
    assert (core.redistribute <= core.independent + 1e-9).all()
    comparable = core.dropna()
    assert (comparable.min_error <= comparable.redistribute + 1e-9).all()
    risk = pd.read_csv(out/"historical_risk.csv")
    shares = risk.filter(regex="_variance_share$")
    nonzero = risk.volatility_annualized.gt(0)
    assert np.allclose(shares[nonzero].sum(axis=1), 1, rtol=0, atol=1e-10)
    manifest = json.loads((out/"manifest.json").read_text(encoding="utf8"))
    for name, hashed in manifest["output_hashes"].items():
        assert hashlib.sha256((out/name).read_bytes()).hexdigest() == hashed
    print(f"{len(valid)} static ledgers max residual {static_error:.3g} CNY")
    print(f"{len(m)} maintenance ledgers max residual {end_error:.3g} CNY")
    print(f"{len(comparable)} core method triads satisfy error ordering")
    print(f"{len(risk)} historical risk rows checked and output hashes verified")
    print(f"Direct T2 budget check: cash {(1500 - growth_spend - dividend_spend):.4f} CNY")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    verify(parser.parse_args().out)
