"""Report exposure, deviation, cash, cost and observable complexity separately."""
from math import sqrt
from allocation import EPS, amounts, buy_fee, cycle_cost, deviations, value

FAILED = {"infeasible", "time_limit_no_solution", "solver_failed",
          "solver_solution_constraint_violation"}


def risk_evidence(matrix=None):
    """Historical risk adjustment requires a compatible, complete covariance input."""
    if matrix is None:
        return "unavailable_common_synchronized_covariance"
    raise ValueError("B supplies descriptive pair evidence only")


def summarize(weights, tools, fees, total, cash, plan, prior_units=None):
    prior_units = prior_units or {}
    if plan.status in FAILED:
        return dict(result_available=False, covariance_status=risk_evidence()), []
    prior = {a: value(tools[a], units) for a, units in prior_units.items()}
    final = amounts(tools, plan.buys, prior)
    new_fees = sum(buy_fee(tools[a], u, fees) for a, u in plan.buys.items())
    new_invested = sum(value(tools[a], u) for a, u in plan.buys.items())
    idle = cash - new_fees - new_invested
    invested = sum(final.values())
    net = total - new_fees
    if abs(total - sum(prior.values()) - cash) > EPS or idle < -max(EPS, total * 1e-9):
        raise ValueError("cash accounting violation")
    idle = max(0, idle)
    target = {a: w for a, w in weights.items() if w > 0}
    gross = {a: v / total for a, v in final.items()} if total else {}
    net_w = {a: v / net for a, v in final.items()} if net else {}
    assets = sorted(weights.keys() | final.keys())
    held_assets = [a for a, v in final.items() if v > EPS]
    held = [tools[a] for a in held_assets]
    hhi = sum((v / invested) ** 2 for v in final.values()) if invested else None
    missing = sorted(set(target) - set(tools))
    unfunded = sorted(set(target) - set(held_assets) - set(missing))
    gaps = [gross.get(a, 0) - target.get(a, 0) for a in assets]
    overlap = set(held_assets) & set(target)
    uncertainty = {(t.code, name) for t in held for name in t.constraints}
    orders = sum(units > EPS for units in plan.buys.values())
    summary = dict(result_available=True, invested=invested, gross_capital=total, net_value=net,
                   cash=idle, cash_ratio=idle / total if total else None,
                   cash_ratio_net=idle / net if net else None,
                   utilization=invested / total if total else None, buy_fee=new_fees,
                   fee_ratio_gross=new_fees / total if total else None,
                   modeled_cycle_cost=sum(cycle_cost(tools[a], units, fees)
                                          for a, units in plan.buys.items()),
                   target_count=len(target), coverage_count=len(overlap),
                   coverage=len(overlap) / len(target) if target else None,
                   covered_target_weight=sum(target[a] for a in overlap),
                   effective_1pct=sum(net_w[a] >= .01 for a in held_assets),
                   effective_5pct=sum(net_w[a] >= .05 for a in held_assets),
                   exposure_count=len(held_assets), held_tools=len(held),
                   orders=orders, channels=len({t.kind for t in held if t.kind != "ideal"}),
                   fee_rules=sum(t.kind != "ideal" for t in held),
                   unresolved_conditions=len(uncertainty),
                   unresolved_constraint_types=";".join(sorted({name for _, name in uncertainty})),
                   evidence_grades=";".join(sorted({tools[a].evidence for a in target if a in tools}
                                                   | ({"E0"} if missing else set()))),
                   missing_tools=";".join(missing), unfilled_assets=";".join(unfunded),
                   max_weight=max(net_w.values(), default=0),
                   max_abs_error=max(map(abs, gaps), default=0),
                   l1_error=sum(map(abs, gaps)), l1_error_net=deviations(target, net_w),
                   squared_error=sum(x*x for x in gaps), rmse=sqrt(sum(x*x for x in gaps)
                                                                  / max(1, len(target))),
                   hhi_excluding_cash=hhi, effective_assets=1/hhi if hhi else None,
                   covariance_status=risk_evidence())
    details = []
    for a in assets:
        if a not in target and a not in final:
            continue
        tool = tools.get(a)
        bought = plan.buys.get(a, 0)
        held_units = prior_units.get(a, 0) + bought
        min_cash = tool.lot_value + buy_fee(tool, 1, fees) if tool and tool.kind == "etf" else None
        if a in missing:
            reason = "matching_modeled_tool_missing"
        elif a not in unfunded:
            reason = None
        elif min_cash is not None and cash + EPS < min_cash:
            reason = "total_available_cash_below_one_lot"
        elif min_cash is not None and plan.status == "independent_budget" and not prior_units and total*target[a] + EPS < min_cash:
            reason = "initial_target_budget_below_one_lot"
        else:
            reason = "unfilled_in_result_under_budget_and_objective"
        details.append(dict(asset=a, tool=tool.code if tool else None,
                            tool_type=tool.kind if tool else None,
                            reference_quote=tool.price if tool else None,
                            minimum_modeled_order_cash=min_cash, uncovered_reason=reason,
                            buy_notional=value(tool, bought) if tool else 0,
                            target_weight=target.get(a, 0), actual_weight_gross=gross.get(a, 0),
                            actual_weight_net=net_w.get(a, 0), actual_value=final.get(a, 0),
                            overshoot_value=max(0, final.get(a, 0)-total*target.get(a, 0)),
                            modeled_units_held=held_units,
                            modeled_units_added=bought,
                            unit="lot_100_shares" if tool and tool.kind == "etf" else "net_value_cny",
                            bought_shares=bought*100 if tool and tool.kind == "etf" else None,
                            holding_shares=held_units*100 if tool and tool.kind == "etf" else None,
                            buy_fee=buy_fee(tool, bought, fees) if tool else 0,
                            evidence=tool.evidence if tool else "E0",
                            asset_status=("missing_tool" if a in missing else
                                          ("unfunded_under_constraints" if a in unfunded else "held")),
                            availability=("artificial_only" if tool and tool.kind == "ideal" else
                                          ("unknown_channel_conditional" if tool else "missing_mapping"))))
    return summary, details
