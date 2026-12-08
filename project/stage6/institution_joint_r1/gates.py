"""Versioned, synthetic C-R1 observation and risk checks."""
from datetime import date, timedelta

from ..institution_joint import gates as original


def clock(start, as_of, calendar_verified, missing_offsets=(), stale_offsets=(),
          invalid_offsets=(), restart_offsets=()):
    first, current = date.fromisoformat(start), date.fromisoformat(as_of)
    span = (current - first).days
    if span < 0:
        raise ValueError("observation end precedes start")
    lost = set(missing_offsets) | set(stale_offsets)
    invalid, restarts = set(invalid_offsets), set(restart_offsets)
    if any(type(offset) is not int or not 0 <= offset <= span for offset in lost | invalid | restarts):
        raise ValueError("observation event outside the declared calendar")

    origin = None
    state = "indeterminate"
    if calendar_verified is True:
        origin = first
        state = "insufficient"
        for offset in range(span + 1):
            if offset in lost or offset in invalid:
                origin = None
                state = "indeterminate" if offset in lost else "interrupted"
            elif offset in restarts:
                origin = first + timedelta(days=offset)
                state = "insufficient"
    elapsed = (current - origin).days if origin is not None else None
    qualified = elapsed is not None and elapsed >= 30
    return {
        "initial_start": start, "as_of": as_of, "origin": origin.isoformat() if origin else None,
        "elapsed": elapsed, "qualified": qualified,
        "state": "eligible" if qualified else state,
        "calendar_verified": calendar_verified is True,
    }


def stage(*, observation=None, claimed_days=None, approval, **conditions):
    # Obtain the original non-time eligibility checks without ever feeding in a day claim.
    result = original.stage(**conditions, days=0, approval=False)
    evidence = clock(**observation) if observation is not None else None
    qualified = evidence is not None and evidence["qualified"]
    qualification = result["qualification"]
    if qualification == "waiting":
        if qualified:
            qualification = "eligible"
        elif evidence is None or evidence["state"] in {"interrupted", "indeterminate"}:
            qualification = "observation_indeterminate"
    return result | {
        "qualification": qualification, "enabled": qualification == "eligible" and approval is True,
        "observation_qualified": qualified, "observation": evidence,
        "claimed_days": claimed_days, "approval": approval,
    }


def change(pair):
    if pair is None or not isinstance(pair, (tuple, list)) or len(pair) != 2:
        return None
    if any(type(value) is not int or not 0 <= value <= 10000 for value in pair):
        return None
    return pair[1] - pair[0]


def trade(*, exposure, kind, authorized, permission_verified=False, **checks):
    equity_change = change(exposure.get("equity_actual_bp"))
    dynamic_change = change(exposure.get("dynamic_actual_bp"))
    over = exposure.get("dynamic_over")
    equity_target = exposure.get("equity_target_bp")
    dynamic_target = exposure.get("dynamic_target_bp")
    evidence = {
        "equity_target_bp": equity_target, "equity_actual_bp": exposure.get("equity_actual_bp"),
        "dynamic_target_bp": dynamic_target, "dynamic_actual_bp": exposure.get("dynamic_actual_bp"),
        "equity_change_bp": equity_change, "dynamic_change_bp": dynamic_change,
        "dynamic_over": over, "review": over is True, "executed": False,
    }
    # A negative change in aggregate equities does not prove a fall in the related dynamic sleeve.
    if over is True and dynamic_change is not None and dynamic_change > 0:
        return evidence | {"decision": "blocked_increased_risk"}
    if type(over) is not bool or (over and dynamic_change is None):
        return evidence | {"decision": "indeterminate_risk_evidence"}
    relevant = dynamic_change if over else equity_change
    if kind == "reduce" and relevant is None:
        return evidence | {"decision": "indeterminate_risk_evidence"}
    if kind == "reduce" and relevant >= 0:
        return evidence | {"decision": "blocked_no_risk_reduction"}
    if type(equity_target) is not int or not 0 <= equity_target <= 10000:
        return evidence | {"decision": "indeterminate_target_budget"}
    # Old checks still enforce user authority, available funds, product and fees. Feed only the target,
    # since their actual-exposure shortcut is precisely what this version replaces.
    common = original.trade(kind=kind, equity_target_bp=equity_target,
                            authorized=authorized is True and permission_verified is True, **checks)
    if over and kind in {"maintenance", "migration"} and common["decision"] == "precheck_pass":
        common = common | {"decision": "pending_separate_contract",
                           "remaining_checks": [*common["remaining_checks"], "operation_specific_contract"]}
    return evidence | common
