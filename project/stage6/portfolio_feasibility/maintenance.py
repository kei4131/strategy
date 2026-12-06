"""Apply new cash to the actual prior quantities plus cash, at unchanged prices."""
from allocation import EPS, cost, greedy, independent, optimize, value
from metrics import FAILED, summarize


def add_cash(weights, tools, existing, old_cash, new_cash, fees, method):
    if old_cash < 0 or new_cash < 0 or any(u < 0 for u in existing.values()):
        raise ValueError("negative input to buy-only replay")
    prior = {a: value(tools[a], u) for a, u in existing.items()}
    if not all(u == int(u) for a, u in existing.items() if tools[a].kind == "etf"):
        raise ValueError("noninteger ETF holdings")
    cash = old_cash + new_cash
    total = cash + sum(prior.values())
    if method == "new_cash_budget":
        plan = independent(weights, tools, new_cash, fees)
    elif method == "fill_gaps":
        plan = greedy(weights, tools, cash, fees, prior, total)
    elif method == "buy_only_milp":
        plan = optimize(weights, tools, cash, fees, prior, total)
    else:
        raise ValueError(f"unknown method {method}")
    summary, detail = summarize(weights, tools, fees, total, cash, plan, existing)
    if plan.status in FAILED:
        return plan, existing, old_cash, summary, detail
    holdings = dict(existing)
    for a, u in plan.buys.items():
        holdings[a] = holdings.get(a, 0) + u
    remaining = cash - cost(tools, plan.buys, fees)
    if remaining < -max(EPS, total*1e-9):
        raise ValueError("spent more than cash")
    return plan, holdings, max(0, remaining), summary, detail
