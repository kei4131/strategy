"""Run stage D using verified research inputs and audited point-price scenarios."""
import argparse
import hashlib
import importlib.util
import json
from decimal import Decimal as D
from pathlib import Path

import numpy as np
import pandas as pd

from ..portfolio_marginal.data import ROOT, Data, digest
from ..portfolio_marginal.protocol import CUTOFF
from . import costs, portfolio

HERE = Path(__file__).resolve().parent
CR1 = ROOT / "06-第六阶段/6.3.4-C-R1"
REF = "project/results_stage6/portfolio_marginal/policy_verified_years.csv"
INPUT_RAW = {
    "512890": "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_512890_raw.csv",
    "159915": "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_159915_raw.csv",
    "511010": "project/results_stage5/portfolio_data/market/511010_unadjusted.csv",
    "511520": "project/results_stage5/portfolio_data/market/511520_unadjusted.csv",
}
TAG = {"dividend":"红利低波", "growth":"创业板", "bond_short_policy":"短期政金债", "bond_mid_gov":"中期国债"}
STAGE_LABELS = ("小额投资起步","初步积累","基础股债","配置与工具优化","国内权益扩展","多资产扩展","进阶配置与策略","成熟投资管理")


def json_input(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def reference():
    spec = importlib.util.spec_from_file_location("cr1_allocation", CR1 / "check_feasibility.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_catalog(sources, tools):
    if len({t["code"] for t in tools}) != len(tools):
        raise ValueError("Duplicate fund share codes")
    ids = {v["id"] for v in sources}
    if len(ids) != len(sources) or any(not v["url"].startswith("https://") for v in sources):
        raise ValueError("Invalid source register")
    for t in tools:
        if (not t["source_ids"] or not set(t["source_ids"]).issubset(ids)
                or len(t["code"]) != 6 or not t["code"].isdigit()):
            raise ValueError(f"Untraceable product {t['code']}")
        if t["account_available"] is not None or t["channel_minimum_cny"] is not None:
            raise ValueError("Personal channel claims require a separate verification basis")
        if t["redemption_steps"] and t["redemption_steps"] != sorted(t["redemption_steps"]):
            raise ValueError("Unordered holding-duration fee rules")


def order(budget, price, floor):
    lot = 100 * price
    units = int(budget // lot)
    while units:
        nominal = units * lot
        commission = max(floor, nominal * D(".0003"))
        slip = nominal * D(".0002")
        if nominal + commission + slip <= budget:
            return units * 100, nominal, commission, slip
        units -= 1
    return 0, D(0), D(0), D(0)


def phase_tables(cr1, prior):
    summaries, details, scenarios = [], [], set()
    for route, configurations in cr1.ROUTES.items():
        for i, (capital, target) in enumerate(zip(cr1.CAPITALS, configurations), 1):
            for asset, pct in target.items():
                scenarios.add((capital, pct, TAG[asset]))
                scenarios.add((capital, 25, "沪深300"))
            for mode in cr1.MODES:
                result = cr1.simulate(capital, target, mode, prior)
                group = dict(route=route, stage=f"S{i}", direction=STAGE_LABELS[i-1], capital=capital, mode=mode)
                channels = {prior[l["code"]]["kind"] for l in result["legs"] if l["code"] and l["net"]}
                summaries.append(dict(**group, budget_scope="artificial capital at confirmed milestone",
                                      covered=result["coverage"], intended=len(target),
                                      real_channel_verified=None, assumed_channels=len(channels),
                                      model_fees=result["fees"], unused=result["cash"],
                                      l1_pp=result["l1"], l1_with_cash_pp=result["l1_cash"],
                                      quote_asof=CUTOFF if mode in ("混合条件", "场内整数") else None,
                                      extension="optional F1-F7 under independent conditions"))
                for l in result["legs"]:
                    details.append(dict(**group, asset=l["name"], code=l["code"], target_amount=l["budget"],
                                        target_weight_pct=l["target"], shares=l["shares"], modeled_investment=l["net"],
                                        modeled_actual_pct=l["net"]/capital*100, one_lot_with_fee=l["lot_cost"],
                                        entry_fee=round(l["fees"],8), idle=l["cash"], status=l["status"],
                                        holding_exit="see fee_sensitivity.csv matching code, capital, and target budget; hypothetical"))
    return summaries, details, sorted(scenarios)


def horizon_costs(tools, scenarios, prices):
    for capital, pct, asset in scenarios:
        budget = D(capital * pct) / 100
        for t in tools:
            code = t["code"]
            if t["exposure"] != asset or t["tier"] not in ("T-A","T-B"):
                continue
            if t["share"] == "ETF" and code not in prices:
                continue
            for days in costs.DAYS:
                key = dict(code=code, exposure=asset, share=t["share"], capital=capital, target_pct=pct, days=days,
                           personal_channel_verified=None, source_ids=";".join(t["source_ids"]))
                if t["share"] == "ETF":
                    for floor in (D(0), D(5)):
                        yield dict(**key, scenario=f"ETF_floor_{floor}", quote=prices[code], quote_asof=CUTOFF,
                                   **costs.etf(budget, days, t, prices[code], floor, order))
                else:
                    for name, scale in (("OTC_standard", D(1)), ("OTC_10pct_front", D(".1"))):
                        if scale < 1 and not t["entry_bp"]:
                            continue
                        yield dict(**key, scenario=name, quote=None, quote_asof=None,
                                   **costs.otc(budget, days, t, scale))


def market_sample(data):
    result = []
    for code, path in INPUT_RAW.items():
        quotes = data.tracked(path, parse_dates=["date"]).sort_values("date")
        last = quotes.loc[quotes.date.le(CUTOFF)].tail(60)
        col = "turnover_cny" if "turnover_cny" in last else "volume"
        result.append(dict(code=code, start=last.date.iloc[0], end=last.date.iloc[-1], observations=len(last),
                           anchor=last.close.iloc[-1], median_printed_measure=last[col].median(), measure=col,
                           basis="historic quote/volume or turnover; no executable spread or capacity inferred"))
    return result


def run(cache, output):
    data = Data(cache, cache / "r1-standardized")
    output.mkdir(parents=True, exist_ok=True)
    sources, tools = json_input("sources.json"), json_input("tools.json")
    validate_catalog(sources, tools)
    cr1 = reference()
    prior = cr1.tool_data()
    summaries, details, scenarios = phase_tables(cr1, prior)
    prices = {code:D(prior[code]["price"]) for code in ("512890","159915","511010")}
    prices["510300"] = D(str(data.points("ETF_510300").loc[CUTOFF]))
    for capital in cr1.CAPITALS:
        for code in ("512890","159915","511010"):
            budget=D(capital)/2
            if order(budget,prices[code],D(5)) != cr1.order(budget,prices[code]):
                raise ValueError("C-R1 independent lot mismatch")
    core, attribution, common, joint, bridges = portfolio.bond_controls(data)
    annual, endpoints = portfolio.official_years(data,common,data.tracked(REF,dtype={"code":str}))
    audits = portfolio.supplemental_audit(data)
    action = data.tracked("project/results_stage6/multi_asset_data/verified_action_bridges.csv")
    if len(action)!=1 or not np.isclose(action.return_economic.iloc[0],.01645338208409508,atol=1e-13,rtol=0):
        raise ValueError("Historical 513500 bridge changed")
    outputs = {
        "product_sources": sources,
        "tool_candidates": tools,
        "stage_channel_summary": summaries,
        "stage_asset_details": details,
        "fee_sensitivity": list(horizon_costs(tools,scenarios,prices)),
        "core_bond_controls": core,
        "core_risk_contributions": attribution,
        "core_joint_stress": joint,
        "core_verified_bridges": bridges,
        "short_annual_audit": annual,
        "short_mixed_annual_endpoints": endpoints,
        "extension_cross_checks": audits,
        "market_point_and_volume": market_sample(data),
        "branch_admission": [dict(branch=a,state=b,reason=c) for a,b,c in portfolio.BLOCKED],
        "rotation_exposure": [portfolio.rotation_exposure(x) for x in ("waiting","G","V")],
    }
    for name, result in outputs.items():
        pd.DataFrame(result).to_csv(output / (name+".csv"), index=False, lineterminator="\n", encoding="utf-8-sig")
    inputs = {str(f.relative_to(ROOT)):digest(f) for f in (HERE/"tools.json",HERE/"sources.json",cr1.EVIDENCE,
                                                         CR1/"check_feasibility.py",CR1/"八阶段本金可行性数表.md",
                                                         *(HERE.glob("*.py")))}
    manifest = dict(research="6.3.4-D", review_base="81178093b0196e2e479e94840ed2145967497fa8",
                    intake="3e46f5609dcddbf4f3dde3961bf745f66ec23d1b", cutoff=CUTOFF, product_query="2026-12-07",
                    versions=dict(numpy=np.__version__,pandas=pd.__version__),
                    protected_count=data.freeze_count, checked_input_hashes={**data.hashes,**inputs},
                    result_files={name+".csv":hashlib.sha256((output/(name+".csv")).read_bytes()).hexdigest() for name in outputs},
                    rows={name:len(result) for name,result in outputs.items()})
    (output/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    text = (f"verified frozen files: {data.freeze_count}; verified source hashes: {len(manifest['checked_input_hashes'])}\n"
            f"products: {len(tools)}; references: {len(sources)}; stage scenarios: {len(summaries)}\n"
            f"fee scenarios: {len(outputs['fee_sensitivity'])}; valid complete short fund years: {len(annual)}\n"
            f"official daily path for short, gold and overseas: paused\n"
            f"strict both-down days: {core[0]['stock_bond_both_down']}; market paths for approved red/mid/cash only\n")
    (output/"run.log").write_text(text,encoding="utf-8")
    print(text,end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True,type=Path)
    parser.add_argument("--output", required=True,type=Path)
    args = parser.parse_args()
    run(args.cache,args.output)
