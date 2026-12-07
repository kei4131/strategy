"""Synthetic cash, budget attribution and necessary withdrawal checks."""
from ..institution.funds import Ledger, distribution, emergency


def allocate(income, living, goal, reserve, reserve_goals, planned_gap):
    proposal = distribution(
        income, living, 0, sum(goal),
        sum(max(0, target - balance) for balance, target in zip(reserve, reserve_goals, strict=True)),
        planned_gap,
    )
    remainder = proposal["reserve"]
    reserve_adds = []
    for balance, target in zip(reserve, reserve_goals, strict=True):
        amount = min(remainder, max(0, target - balance))
        reserve_adds.append(amount)
        remainder -= amount
    adds = [proposal["living"], *reserve_adds, proposal["planned_spending"], proposal["investment"]]
    return {"allocation": adds, "unallocated": income - sum(adds), "executed": 0}


def coverage(balance, goal):
    return None if balance is None or goal in (None, 0) else (10000 * balance) // goal


def cycle(living, goal, expense, trigger):
    if not 0 <= expense <= min(living, goal[0]):
        raise ValueError("expense must be covered and attributable to remaining fixed needs")
    target = sum(goal) - expense
    balance = living - expense
    return {
        "balance": balance, "target": target, "coverage_bp": coverage(balance, target),
        "release": 0, "carried": living if trigger == "new_cycle" else 0,
    }


def income_event(event, amount, posted, living, target, allocation=None):
    actual = None if posted is None or (posted and amount is None) else amount if posted else 0
    result = {
        "actual_income": actual, "reset": False, "reassess": True,
        "investment_hold": target is None or living is None or living < target,
        "unexecuted_optional_hold": event in {"delayed", "interrupted"},
    }
    if allocation is not None and actual is not None and posted:
        result.update(allocate(actual, **allocation))
    return result


def ledger_replay(accounts, allocations, events):
    ledger = Ledger(accounts, {(account, pool): amount for account, pool, amount in allocations})
    budget = {}
    targets = {}
    deferred = {}
    seen = set()
    result = {"external_income": 0, "reserve_return": 0, "released": 0, "due_cycle": 0}
    rejected = []
    audit = []
    for ident, kind, amount, account, pool, *extra in events:
        if ident in seen:
            rejected.append(f"{ident}:duplicate")
            continue
        before = sum(ledger.accounts.values())
        key = (account, pool)
        tagged = budget.get(account, 0)
        if kind.startswith("budget_"):
            if pool != "living":
                raise ValueError("budget needs a living allocation")
            if kind in {"budget_create", "budget_fund"}:
                target = (extra[0] if extra else amount) if kind == "budget_create" else targets[account]
                if (kind == "budget_create" and account in targets) or not (
                    0 <= tagged + amount <= min(ledger.allocations.get(key, 0), target)
                ):
                    rejected.append(f"{ident}:reserved")
                    continue
                targets[account] = target
                budget[account] = tagged + amount
            elif kind == "budget_defer" and account in targets:
                if amount < deferred.get(account, 0):
                    raise ValueError("budget deferral must be forward")
                deferred[account] = amount
                result["due_cycle"] = amount
            elif kind == "budget_cancel" and account in targets:
                result["released"] += budget.pop(account)
                targets.pop(account)
                deferred.pop(account, None)
            else:
                raise ValueError("invalid budget event")
        else:
            if pool == "living" and kind in {"spend", "pool_transfer", "account_transfer"} and (
                amount > ledger.allocations.get(key, 0) - tagged
            ):
                rejected.append(f"{ident}:reserved")
                continue
            ledger.post(ident, kind, amount, account=account, pool=pool,
                        destination=extra[0] if extra else None)
            if kind == "income":
                result["external_income"] += amount
            elif kind == "reserve_return":
                result["reserve_return"] += amount
        seen.add(ident)
        after = sum(ledger.accounts.values())
        audit.append({"id": ident, "kind": kind, "amount": amount, "before": before, "after": after})
    tagged = sum(budget.values())
    result.update({
        "account_total": sum(ledger.accounts.values()),
        "pools": [ledger.total(pool) for pool in ("living", "reserve", "investment")],
        "protection_living": ledger.total("living") - tagged,
        "reserved_budget": tagged, "rejected": rejected, "event_audit": audit,
    })
    return result


def draw(expense, living, reserve, necessary, buckets, assets=(), emergency_case=None, **extra):
    if not necessary:
        return {"proposal": "blocked_optional", "executed": 0}
    assessment = emergency(expense, living, reserve, 0)
    gap = assessment["gap"]
    maintenance = extra.get("maintenance")
    urgent = extra.get("emergency", emergency_case)
    unknown = extra.get("order") == "unknown"
    terminated = bool(maintenance and not unknown and extra.get("termination_authorized") is True)
    release = set(extra.get("release", ())) if terminated else set()
    seen = set()
    available = 0
    excluded = []
    for bucket in buckets:
        ident = bucket["id"]
        if ident in seen:
            raise ValueError("duplicate funding bucket")
        seen.add(ident)
        right = bucket["state"] == "withdrawable" and (
            not bucket.get("purpose") or (bucket["purpose"] == maintenance and ident in release)
        )
        if right:
            available += bucket["amount"]
        else:
            excluded.append(ident)
    # This ordering only compares homogeneous candidate attributes in the registered case.
    comparable = bool(assets) and len({(a["delay"], a["fee"], a["risk"]) for a in assets}) == 1
    result = {
        "gap": gap, "available": available, "remaining": max(0, gap - available),
        "proposal": "living_reserve" if gap == 0 else "evaluate_investment",
        "maintenance_paused": bool(urgent and maintenance and gap),
        "status": "unknown_order" if unknown else "pending_checks",
        "terminated": terminated, "confirmed_fill": extra.get("confirmed_fill", 0),
        "retry_blocked": bool(unknown and extra.get("retry")),
        "excluded": excluded, "executed": 0,
    }
    if comparable:
        result["asset_order"] = [a["id"] for a in sorted(assets, key=lambda a: (not a["overweight"], a["id"]))]
    return result


def withdraw_fact(amount, n, h, nav, living, living_goal, reserve, reserve_goal, active_stage, major, confirmed):
    if confirmed is not True:
        return {"status": "indeterminate", "fact_amount": None}
    return {
        "n": n - amount, "h": h, "nav": nav - amount,
        "living": living + amount, "active_stage": active_stage,
        "coverage_bp": [coverage(living + amount, living_goal), coverage(reserve, reserve_goal)],
        "review": "immediate" if major else "review", "fact_amount": amount,
    }
