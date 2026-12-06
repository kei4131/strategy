"""Generate portfolio feasibility, sensitivity and maintenance tables, then charts."""
import argparse
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import platform
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import scipy

from allocation import (Fees, greedy, independent, optimize, validate, value)
from inputs import (ASSETS, CAPITALS, CORRELATIONS, EVIDENCE, ETF_PROFILES, FUND_RULES, ROOT,
                    SOURCE, TARGETS, mapping, prior_risk_evidence, tools_catalog)
from maintenance import add_cash
from metrics import FAILED, summarize
from historical_risk import RISK_SOURCE, historical_risk

BASE = "8d439a33700010825ca3dc342ef7260a5c726f83"
SYSTEMS = ("etf", "fund", "mixed", "ideal")
ALGORITHMS = ("independent", "redistribute", "min_error")
MAINTENANCE = ("new_cash_budget", "fill_gaps", "buy_only_milp")


def goals(target):
    result = dict(zip(ASSETS, TARGETS[target]))
    validate(result)
    return result


def static_cases():
    for cap in CAPITALS:
        for target in TARGETS:
            for system in SYSTEMS:
                yield "core", cap, target, system, "C", Fees(), 1., ALGORITHMS
    for cap in (1500, 10000, 30000, 50000, 100000):
        for target in ("T3", "T6", "T7", "T8"):
            for system in ("etf", "fund", "mixed"):
                specs = [
                    ("low_fee", "C", Fees(etf="low"), 1.),
                    ("high_fee", "C", Fees(etf="high"), 1.),
                    ("price_minus20", "C", Fees(), .8),
                    ("price_plus20", "C", Fees(), 1.2),
                    ("a_standard_30d", "A", Fees(days=30), 1.),
                    ("a_discount_30d", "A", Fees(discount=.1, days=30), 1.),
                    ("c_standard_30d", "C", Fees(days=30), 1.),
                    ("a_standard_365d", "A", Fees(), 1.),
                    ("a_discount_365d", "A", Fees(discount=.1), 1.),
                ]
                for name, share, fees, factor in specs:
                    if system == "etf" and name.startswith(("a_", "c_")):
                        continue
                    if system == "fund" and name.startswith(("low_", "high_", "price_")):
                        continue
                    yield name, cap, target, system, share, fees, factor, ("min_error",)
                yield "tradeoffs_5pp", cap, target, system, "C", Fees(), 1., ("min_fee", "min_cash")


def execute_static(catalog):
    summaries, details = [], []
    for tag, cap, target, system, share, fees, factor, algorithms in static_cases():
        weights = goals(target)
        tools = {a: replace(t, price=round(t.price*factor, 8)) if t.kind == "etf" else t
                 for a, t in mapping(catalog, system, share).items()}
        base = independent(weights, tools, cap, fees)
        for alg in algorithms:
            error_cap = .05 if alg in {"min_fee", "min_cash"} else None
            if alg == "independent":
                plan = base
            elif alg == "redistribute":
                plan = greedy(weights, tools, cap, fees, {}, cap, start=base.buys)
            else:
                plan = optimize(weights, tools, cap, fees, {}, cap,
                                objective=alg.removeprefix("min_"), error_cap=error_cap)
            row, lines = summarize(weights, tools, fees, cap, cap, plan)
            sid = f"S-{tag}-{cap}-{target}-{system}-{alg}"
            regime = {"etf": "lot_rule_with_simulated_broker_fee", "fund": "conditional_channel",
                      "mixed": "conditional_channel_and_simulated_broker_fee",
                      "ideal": "frictionless_upper_reference"}[system]
            missing = sorted(a for a in ASSETS if weights[a] > 0 and a not in tools)
            summaries.append(dict(scenario_id=sid, case=tag, capital=cap, target=target, system=system,
                                  assumed_share=share, price_factor=factor, etf_fee=fees.etf,
                                  channel_discount=fees.discount, hold_days=fees.days, method=alg,
                                  scope=regime, real_account_status="unverified",
                                  mapping_complete=not missing, required_tools_missing=";".join(missing),
                                  algorithm_status=plan.status, solver_gap=plan.solver_gap, solver_note=plan.solver_note,
                                  error_cap=error_cap, **row))
            for line in lines:
                details.append(dict(scenario_id=sid, **line))
    return pd.DataFrame(summaries), pd.DataFrame(details)


def execute_maintenance(catalog):
    summaries, details = [], []
    fees = Fees()
    for system in ("etf", "fund", "mixed"):
        tools = mapping(catalog, system)
        for cap in (1500, 5000, 10000, 50000):
            for old, new in (("T2", "T2"), ("T5", "T5"), ("T2", "T5"), ("T5", "T6")):
                seed = independent(goals(old), tools, cap, fees)
                initial, _ = summarize(goals(old), tools, fees, cap, cap, seed)
                held = {a: u for a, u in seed.buys.items() if u > 0}
                weights = goals(new)
                flows = [("fixed", flow) for flow in (100, 300, 500, 1000)] + [("ten_pct", cap/10)]
                for flow_code, flow in flows:
                    for steps in (1, 2) if flow_code == "fixed" and flow == 1000 else (1,):
                        for alg in MAINTENANCE:
                            sid = f"M-{system}-{cap}-{old}-{new}-{flow_code}-{flow:g}-{steps}-{alg}"
                            cash = initial["cash"]
                            holdings = dict(held)
                            executed_orders = accumulated_cost = 0
                            total = cap - initial["buy_fee"] + flow
                            before_error = sum(abs(weights[a]-value(tools[a], held[a])/total)
                                               if a in held else weights[a] for a in ASSETS)
                            for step in range(1, steps+1):
                                start_cash = cash
                                starting_holdings = dict(holdings)
                                plan, holdings, cash, row, lines = add_cash(weights, tools, holdings, cash,
                                                                          flow/steps, fees, alg)
                                if plan.status in FAILED:
                                    break
                                executed_orders += row["orders"]
                                accumulated_cost += row["buy_fee"]
                                for line in lines:
                                    details.append(dict(scenario_id=sid, step=step, start_cash=start_cash,
                                                        new_cash=flow/steps, end_cash=cash,
                                                        starting_units=starting_holdings.get(line["asset"], 0),
                                                        **line))
                            completed = plan.status not in FAILED
                            if completed:
                                final_l1 = sum(abs(weights[a] - (value(tools[a], holdings[a])/total
                                                                 if a in holdings else 0)) for a in ASSETS)
                                if abs(total - accumulated_cost - row["invested"] - cash) > max(1e-7, total*1e-9):
                                    raise RuntimeError("multi-step accounting failed")
                            summaries.append(dict(scenario_id=sid, system=system, initial_capital=cap,
                                                  initial_target=old, new_target=new, added_flow=flow,
                                                  flow_kind=flow_code, steps=steps, method=alg,
                                                  initial_buy_fee=initial["buy_fee"], initial_cash=initial["cash"],
                                                  initial_invested=initial["invested"],
                                                  end_cash=cash if completed else None,
                                                  before_l1=before_error,
                                                  after_l1=final_l1 if completed else None,
                                                  initial_coverage=initial["coverage_count"],
                                                  final_coverage=row.get("coverage_count"),
                                                  total_buy_fee=accumulated_cost if completed else None,
                                                  end_invested=row.get("invested"),
                                                  improvement=before_error-final_l1 if completed else None,
                                                  final_tools=row.get("held_tools"),
                                                  order_count=executed_orders if completed else None,
                                                  tools_operated=len({a for a, u in holdings.items()
                                                                      if u > held.get(a, 0)}) if completed else None,
                                                  actual_cash_actions=steps, status=plan.status,
                                                  final_evidence=row.get("evidence_grades"),
                                                  missing_tools=row.get("missing_tools"),
                                                  scope="unchanged quote, buy only, channel unverified"))
    return pd.DataFrame(summaries), pd.DataFrame(details)


def make_charts(portfolios, directory):
    directory.mkdir()
    subset = portfolios.query("case == 'core' & target == 'T7' & method == 'min_error'")
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained")
    for system, group in subset.groupby("system"):
        group = group.sort_values("capital")
        axes[0].plot(group.capital, 100 * group.l1_error, ".-", label=system)
        axes[1].plot(group.capital, 100 * group.utilization, ".-", label=system)
    for ax, ylabel in zip(axes, ("Absolute weight error sum (pp)", "Invested / starting capital (%)")):
        ax.set(xscale="log", xlabel="Research capital (CNY)", ylabel=ylabel)
        ax.grid(alpha=.3)
    axes[0].legend()
    fig.suptitle("T7: fixed targets, incomplete ETF and fund mappings")
    fig.savefig(directory / "t7_capacity.png", dpi=160)
    plt.close(fig)

    subset = portfolios.query("case == 'core' & target == 'T3' & system == 'etf'")
    fig, ax = plt.subplots(figsize=(7.6, 4), layout="constrained")
    for method, group in subset.groupby("method"):
        group = group.sort_values("capital")
        ax.plot(group.capital, 100*group.l1_error, ".-", label=method)
    ax.set(xscale="log", xlabel="Research capital (CNY)", ylabel="Absolute weight error sum (pp)",
           title="T3: allocation algorithms, same targets and cost assumptions")
    ax.legend()
    ax.grid(alpha=.3)
    fig.savefig(directory / "t3_algorithms.png", dpi=160)
    plt.close(fig)


def run(out):
    start = time.perf_counter()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("output directory must be empty")
    catalog = tools_catalog()
    portfolios, holdings = execute_static(catalog)
    maintenance, steps = execute_maintenance(catalog)
    tools = []
    for t in catalog.values():
        rule = FUND_RULES.get(t.code, {})
        tools.append({**asdict(t), "constraints": ";".join(t.constraints),
                      "quote_asof": "2026-12-04" if t.price else None,
                      "source_checked": "2026-12-06",
                      "entry_rate": rule.get("buy"), "service_rate": rule.get("service"),
                      "redemption_rates": ";".join(f"{d}:{rule['red'](d)}" for d in (6, 7, 29, 30, 179, 180, 364, 365, 729, 730)) if rule else "",
                      "channel_verified": False, "evidence_definition": EVIDENCE[t.evidence]})
    for asset, missing_system, detail in [
        ("bond_short_policy", "etf", "511580 covers 0-3y government and policy bonds; different index from 1-3y policy bonds"),
        ("bond_mid_gov", "fund", "no sufficiently verified matching 511010 government-duration fund"),
    ]:
        tools.append(dict(asset=asset, kind=missing_system, evidence="E0",
                          evidence_definition=EVIDENCE["E0"], constraints=detail, channel_verified=False,
                          corroboration="https://www.sse.com.cn/disclosure/fund/etflist/detail.shtml?fundid=511580"
                          if asset == "bond_short_policy" else None))
    risk = historical_risk(ROOT/RISK_SOURCE, portfolios, holdings)
    portfolios.loc[portfolios.scenario_id.isin(risk.scenario_id), "covariance_status"] = "historical_exact_etf_subset"
    tables = dict(portfolios=portfolios, holdings=holdings, maintenance=maintenance,
                  maintenance_steps=steps, tool_evidence=pd.DataFrame(tools),
                  prior_pair_evidence=pd.DataFrame(prior_risk_evidence()),
                  historical_risk=risk)
    for name, table in tables.items():
        suffix = ".csv.gz" if name in {"portfolios", "holdings", "maintenance_steps"} else ".csv"
        table.to_csv(out / (name + suffix), index=False, encoding="utf-8-sig", lineterminator="\n",
                     compression={"method":"gzip", "mtime":0} if suffix.endswith(".gz") else None)
    make_charts(portfolios, out/"charts")
    inputs = [*SOURCE.values(), CORRELATIONS, RISK_SOURCE, "project/stage6/capital_feasibility/run.py",
              "project/stage6/asset_research_b2/costs_b23.py",
              "project/results_stage6/capital_feasibility/manifest.json",
              "project/results_stage4/frozen_baseline.json"]
    scripts = sorted(Path(__file__).parent.glob("*.py"))
    def hash_file(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = dict(baseline_commit=BASE, price_date="2026-12-04", capitals=CAPITALS,
                    targets={key: goals(key) for key in TARGETS}, etf_profiles=ETF_PROFILES,
                    dependencies=dict(python=platform.python_version(), pandas=pd.__version__,
                                      scipy=scipy.__version__, numpy=scipy.__numpy_version__,
                                      matplotlib=matplotlib.__version__,
                                      solver="SciPy milp bundled HiGHS"),
                    solver=dict(time_limit_seconds=5, relative_mip_gap=0, postcheck_ratio=1e-9),
                    input_hashes={name: hash_file(ROOT/name) for name in inputs},
                    source_hashes={p.name: hash_file(p) for p in scripts},
                    output_hashes={p.relative_to(out).as_posix(): hash_file(p) for p in sorted(out.rglob("*")) if p.is_file()},
                    row_counts={name: len(table) for name, table in tables.items()})
    (out/"manifest.json").write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2)+"\n").encode("utf-8"))
    print(manifest["row_counts"])
    print(portfolios.algorithm_status.value_counts().to_string())
    print(maintenance.status.value_counts().to_string())
    print(f"elapsed {time.perf_counter()-start:.1f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out)
