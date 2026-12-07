"""Detached synthetic admission, monitoring and exception checks."""
from datetime import date
from decimal import Decimal as D

from ..admission_validation.policy import fee_reason, stage_candidate, strategy_budget
from .cash import coverage


def stage(h, nav, node, living, living_goal, reserve, reserve_goal, budget_gap, product, approval,
          days, strategy="L1", below_days=None):
    ratios = [coverage(living, living_goal), coverage(reserve, reserve_goal)]
    result = {"enabled": False, "real_trade": False, "strategy": strategy, "h": h, "coverage_bp": ratios}
    result["downgrade_review"] = bool(
        nav is not None and 5 * nav < 4 * node and below_days is not None and below_days >= 30
    )
    if None in (h, nav, living, living_goal, reserve, reserve_goal, budget_gap, product):
        qualification = "unknown"
    elif 0 in (living_goal, reserve_goal):
        qualification = "pending_policy_zero_target"
    elif budget_gap and min(ratios) >= 10000 and min(h, nav) >= node:
        qualification = "blocked_budget"
    else:
        # Use the existing review path on the fixed milestone applicable to the registered cases.
        if node != 500:
            raise ValueError("the joint fixture uses only the S1 amount gate")
        legacy = stage_candidate(h, nav, 1, livelihood=D(living) / D(living_goal),
                                 reserve=D(reserve) / D(reserve_goal), planned_clear=not budget_gap,
                                 maintainable=product, budget_ok=True)
        qualification = {
            "amount_gate": "blocked_amount", "higher_pool_priority": "blocked_coverage",
            "maintenance_gate": "blocked_product",
        }.get(legacy)
        if legacy == "eligible_for_observation":
            qualification = "unknown" if days is None else "eligible" if days >= 30 else "waiting"
    result.update(qualification=qualification, enabled=qualification == "eligible" and approval is True)
    return result


def trade(**x):
    result = {"executed": False}
    blockers = []
    if x.get("unknown_order") and x.get("retry"):
        blockers.append("unknown_retry")
    if x.get("source_demand") and x["source_demand"] != x.get("demand"):
        blockers.append("cross_demand")
    if x.get("authorized") is not True or x.get("permission_matches") is False:
        blockers.append("authorization")
    if "strategy_amount" in x:
        strategy = strategy_budget(
            x.get("stage", 8), [(int(x["level"][1:]), D(x["strategy_amount"]) / D(10000))],
            equity_after=D(x.get("equity_target_bp", 5000)) / D(10000),
        )
        if strategy != "budget_scope_pass":
            return result | {"decision": "blocked_strategy"}
    if "actual_before_bp" in x:
        result["risk_change_bp"] = x["actual_after_bp"] - x["actual_before_bp"]
    if blockers:
        return result | {"decision": "blocked_execution", "blockers": blockers}
    if x.get("dynamic_over") and (
        x.get("kind") == "increase" or result.get("risk_change_bp", 0) > 0
    ):
        return result | {"decision": "blocked_increased_risk"}
    if x.get("equity_target_bp", 5000) > 5000:
        return result | {"decision": "blocked_target_equity"}
    prerequisites = (x.get("tool_ok"), x.get("available"))
    if any(value is False for value in prerequisites):
        return result | {"decision": "blocked_prerequisites"}
    if any(value is not True for value in prerequisites):
        return result | {"decision": "indeterminate_prerequisites"}
    if "ticket_cost" in x:
        ticket, nominal, spent, future, initial, revised = (
            D(x[k]) for k in ("ticket_cost", "ticket_notional", "spent", "future",
                              "approved_notional", "reestimated_notional")
        )
        fee = fee_reason(ticket, nominal, spent + future, initial, revised,
                         exception=x.get("exception") is True,
                         improve=D(x.get("improvement_bp", 0)) / D(10000),
                         risk_ok=x.get("risk_ok") is True)
        if nominal > 0 and min(initial, revised) > 0:
            result.update(ticket_bp=float(10000 * ticket / nominal),
                          cumulative_bp=float(10000 * (spent + future) / min(initial, revised)))
        if fee != "within_synthetic_fee_contract":
            return result | {"decision": {
                "ticket_hard_stop": "blocked_ticket_hard", "aggregate_hard_stop": "blocked_cumulative",
                "ticket_exception_required": "pending_fee_exception",
            }.get(fee, "indeterminate_fee")}
    return result | {"decision": "precheck_pass",
                     "remaining_checks": [] if "ticket_cost" in x else ["fees_and_execution_evidence"]}


def risk_pair(dynamic_over, **checks):
    return {
        kind: trade(kind=kind, dynamic_over=dynamic_over, **checks)["decision"]
        for kind in ("increase", "reduce")
    } | {"review": dynamic_over, "executed": False}


def wait(ordinary, expected_funding, session, event, dedup):
    waiting = ordinary and expected_funding and session < 10
    state = "waiting" if waiting else "review"
    if event == "severe":
        state = "immediate_review"
    elif event in {"cancel", "natural_recovery"} or session >= 10:
        state = "exit_wait"
    return {"initial": "waiting" if waiting else "review", "state": state,
            "new_order": False, "dedup": dedup, "expected_cash_available": 0}


def partial(l1_improvement_bp, major_risk_down, other_protected, residual, authorized):
    if l1_improvement_bp < 50 or not major_risk_down or not other_protected:
        decision = "blocked_improvement"
    elif authorized is not True:
        decision = "pending_authorization"
    else:
        decision = "partial_reviewable"
    return {"decision": decision, "residual_warning": residual, "success": False, "executed": False}


def clock(start, as_of, missing_offsets, invalid_offsets, restart_offsets):
    # The supplied every-day grid is an explicit synthetic calendar, not a real exchange clock.
    first, end = date.fromisoformat(start), date.fromisoformat(as_of)
    streak = 0
    unresolved = False
    armed = True
    if end < first:
        raise ValueError("observation end precedes start")
    for offset in range((end - first).days + 1):
        if offset in restart_offsets:
            armed = True
            unresolved = False
            streak = 0
        if offset in missing_offsets:
            unresolved = True
            streak = 0
        elif offset in invalid_offsets:
            armed = False
            streak = 0
        elif armed:
            streak += 1
    qualified = streak >= 30 and not unresolved
    return {"state": "indeterminate" if unresolved else "eligible" if qualified else "insufficient",
            "days": streak, "qualified": qualified}
