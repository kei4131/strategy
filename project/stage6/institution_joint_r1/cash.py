"""C-R1 synthetic funding attribution and limited cash-state probes."""
from ..institution_joint.cash import allocate, coverage


def independent_permission(grant, source, scope):
    return bool(grant and grant.get("id") and grant.get("source") == source and
                grant.get("scope") == scope and grant.get("approved") is True and
                grant.get("independent") is True)


def proceeds(fill_id, amount, declared_source, events):
    if not fill_id or type(amount) is not int or amount < 0 or declared_source != "independent_risk_reduction":
        raise ValueError("invalid synthetic independent-risk-reduction proceeds")
    clearing = None
    release = None
    examined, rejected, history = [], [], []
    scoped = 0
    for kind, *detail in events:
        if kind == "settle" and detail[0] and clearing is None:
            clearing = detail[0]
        elif kind == "release" and release is None and independent_permission(detail[0], fill_id, "release"):
            release = detail[0]["id"]
        elif kind == "check":
            scope, grant = detail
            if clearing is None:
                decision = "blocked_unsettled"
            elif release is not None or (scope != "routine" and independent_permission(grant, fill_id, scope)):
                decision = "eligible_for_scope_checks"
                if scope != "routine":
                    scoped = amount
            else:
                decision = "blocked_restricted"
            examined.append(decision)
        else:
            rejected.append(kind)
        history.append({"kind": kind, "detail": detail, "clearing": clearing, "release": release})
    return {
        "fill_id": fill_id, "amount": amount, "source": declared_source, "purpose": "investment",
        "state": ("settled" if clearing else "unsettled") + ("_released" if release else "_restricted"),
        "restricted": release is None, "routine_available": amount if clearing and release else 0,
        "scoped_available": scoped, "checks": examined, "rejected": rejected, "history": history,
        "clearing_ref": clearing, "release_authority": release, "executed": False,
    }


def income(event, posted, living, target, reserve, reserve_goals, planned_gap, amount, applied=None):
    if posted is False:
        receipt = 0
    else:
        receipt = amount if posted is True else None
    complete = (living is not None and target is not None and reserve is not None
                and reserve_goals is not None
                and all(value is not None for value in [*reserve, *reserve_goals]))
    proposal = None
    state = "indeterminate_receipt" if receipt is None else "posted" if posted else "not_posted"
    if complete and posted is True and receipt is not None:
        proposal = allocate(receipt, living, [target], reserve, reserve_goals, planned_gap)["allocation"]
        state = "proposal_only"
    living_after = living
    reserve_after = list(reserve) if reserve is not None else None
    candidate = 0
    event_id = None
    unapplied = receipt
    if applied and applied.get("confirmed") is True:
        allocations = applied.get("allocation")
        usable = (posted is True and proposal is not None and applied.get("id")
                  and isinstance(allocations, (tuple, list)) and len(allocations) == 6
                  and all(type(value) is int and value >= 0 for value in allocations))
        if usable and sum(allocations) <= receipt:
            policy_order = allocate(sum(allocations), living, [target], reserve, reserve_goals,
                                    planned_gap)["allocation"]
            usable = list(allocations) == policy_order
        else:
            usable = False
        if usable:
            living_after += allocations[0]
            reserve_after = [old + add for old, add in zip(reserve, allocations[1:4], strict=True)]
            candidate = allocations[5]
            unapplied = receipt - sum(allocations)
            state, event_id = "confirmed", applied["id"]
        else:
            state = "inconsistent_allocation"
    covered = (complete and living_after >= target
               and all(value >= goal for value, goal in zip(reserve_after, reserve_goals, strict=True)))
    hold = not covered or receipt is None or state == "inconsistent_allocation"
    return {"event": event, "actual_income": receipt, "suggested_allocation": proposal,
            "distribution_state": state, "distribution_ref": event_id, "unapplied": unapplied,
            "living_after": living_after, "reserve_after": reserve_after, "investment_hold": hold,
            "candidate": 0 if hold else candidate, "authorized": False}


def cycle(living, goal, expense, category, remaining_floating_estimate):
    if category != "floating" or not 0 <= expense <= living or remaining_floating_estimate < 0:
        raise ValueError("expected valid synthetic necessary floating expense")
    fixed, prior_floating, buffer = goal
    balance = living - expense
    target = fixed + remaining_floating_estimate + buffer
    return {"balance": balance, "target": target, "actual_expense": expense,
            "forecast_change": remaining_floating_estimate - prior_floating,
            "coverage_bp": coverage(balance, target)}


def budgets(balance, events):
    tags = {}
    rejected, journal = [], []
    released = 0
    for seq, (action, budget_id, amount) in enumerate(events, 1):
        if not budget_id or type(amount) is not int or amount < 0:
            raise ValueError("invalid synthetic budget event")
        if action == "fund" and amount <= balance - sum(tags.values()):
            tags[budget_id] = tags.get(budget_id, 0) + amount
        elif action == "cancel" and amount == 0 and budget_id in tags:
            released += tags.pop(budget_id)
        else:
            rejected.append(seq)
        journal.append({"seq": seq, "action": action, "id": budget_id, "tagged": sum(tags.values())})
    return {"balance": balance, "tagged": sum(tags.values()), "available": balance - sum(tags.values()),
            "budgets": tags, "released": released, "rejected": rejected, "journal": journal}
