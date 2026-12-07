"""B1 plan adapter. Simulated projections do not write holdings or give permission."""
from .contract import Invalid


def proposed_intents(plan, *, etf_limits):
    if plan.projection is None or plan.context is None or plan.status not in ("conditional_plan", "optimal_proxy", "optimal_proxy_partial_tie", "time_limit_incumbent"):
        raise Invalid("B1 plan has no eligible projection")
    terms = {t.code: t for t in plan.context.tools if t is not None}
    intents = []
    for ticket in plan.projection.tickets:
        if ticket.code not in terms:
            raise Invalid("B1 ticket does not identify supported tool")
        tool = terms[ticket.code]
        intent = {"code": ticket.code, "side": ticket.direction, "size": str(ticket.shares)}
        if ticket.direction == "buy":
            if tool.channel == "fund":
                intent["size"] = str(ticket.cash)
            else:
                if ticket.code not in etf_limits:
                    raise Invalid("explicit ETF price cap and reserve required")
                price_cap, reserve, fee_buffer = etf_limits[ticket.code]
                intent.update(price_cap=price_cap, amount=reserve, fee_buffer=fee_buffer)
        intents.append(intent)
    return tuple(intents)
