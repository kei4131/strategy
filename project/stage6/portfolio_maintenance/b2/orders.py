"""Plan, grant, order and cash reservation transitions."""
from .contract import (Grant, Invalid, Order, Plan, TERMINAL, Waiting, ZERO,
                       flag, key, money, tick, value)


def plan(b, e):
    ident = e["plan"], e["version"]
    for part in ident:
        key(part)
    if ident in b.plans:
        raise Invalid("plan/version already exists")
    b.plans[ident] = Plan()


def authorize(b, e):
    ident = key(e["grant"])
    pair = key(e["plan"]), key(e["version"])
    if ident in b.grants or pair not in b.plans or b.plans[pair].phase != "awaiting_authorization":
        raise Invalid("plan does not accept new authorization")
    if type(e["scope"]) not in (list, tuple):
        raise Invalid("malformed authorization scope")
    start, end = tick(e["at"]), tick(e["expires"])
    if end < start or end < e["received"]:
        raise Invalid("authorization already expired")
    allow_sell = flag(e.get("allow_sell", False))
    scope = []
    for entry in e["scope"]:
        if type(entry) not in (list, tuple) or len(entry) != 2:
            raise Invalid("malformed authorization scope entry")
        code, side = entry
        if key(code) not in b.instruments or side not in ("buy", "sell"):
            raise Invalid("invalid authorized asset or direction")
        if side == "sell" and not allow_sell:
            raise Invalid("sell permission is absent")
        scope.append((code, side))
    if not scope or len(scope) != len(set(scope)):
        raise Invalid("empty or duplicate scope")
    b.grants[ident] = Grant(*pair, money(e["cap"]), tuple(scope), start, end,
                            allow_sell, flag(e.get("sale_cash", False)))
    b.plans[pair].phase = "authorized"


def grant_for(b, grant_id, at):
    if key(grant_id) not in b.grants:
        raise Invalid("authorization missing")
    grant = b.grants[grant_id]
    if (grant.state != "effective" or b.plans[grant.plan, grant.version].phase != "authorized"
            or not grant.start <= at <= grant.end):
        raise Invalid("authorization is inactive")
    return grant


def release_unused(b, o):
    if o.status not in TERMINAL:
        return
    fills = [f for f in b.fills.values() if b.orders[f.order] is o]
    if any(not f.fee_final for f in fills):
        return
    keep = sum((f.pay for f in fills), ZERO)
    for source in sorted(o.reserve):
        release = max(ZERO, o.reserve[source] - keep)
        keep -= o.reserve[source] - release
        o.reserve[source] -= release
        if release:
            b.credit(source, release)


def retire(b, o, status, at):
    o.status = status
    o.terminal_at = at
    o.uncertain = False
    o.sell_commitment = ZERO
    release_unused(b, o)


def change_plan(b, e):
    pair = key(e["plan"]), key(e["version"])
    if pair not in b.plans:
        raise Invalid("unknown plan")
    grant_ids = {gid for gid, g in b.grants.items() if (g.plan, g.version) == pair}
    if e["kind"] == "expire" and any(e["received"] <= b.grants[gid].end for gid in grant_ids):
        raise Invalid("expiry not reached")
    state = {"expire": "expired", "invalidate": "invalidated", "revoke": "revoked"}[e["kind"]]
    b.plans[pair].phase = state
    for grant_id in grant_ids:
        b.grants[grant_id].state = state
    for o in b.orders.values():
        if o.grant in grant_ids and o.status == "ready":
            retire(b, o, "canceled", e["received"])


def reserve(b, e):
    order_id, grant_id, code = key(e["order"]), key(e["grant"]), key(e["code"])
    side = e["side"]
    g = grant_for(b, grant_id, e["received"])
    if order_id in b.orders or (code, side) not in g.scope:
        raise Invalid("order ID already exists or outside authorized scope")
    instrument, position = b.instruments[code], b.positions[code]
    if position.tradable != "open":
        raise Invalid("instrument is not confirmed tradable")
    if any(o.uncertain for o in b.orders.values()):
        raise Invalid("outstanding execution state requires confirmation")
    amount, fee, cap = ZERO, ZERO, None
    if instrument.channel == "fund" and side == "buy":
        size = money(e["size"], positive=True)
        amount = size  # total remittance, including front-end fee
    else:
        size = value(e["size"], "shares", positive=True, step=instrument.share_step)
        if instrument.channel == "ETF" and size % instrument.buy_lot:
            if not (side == "sell" and instrument.allow_odd_exit and
                    size == b.sell_remaining(code) == position.settled):
                raise Invalid("ETF lot or odd-lot exit condition unmet")
        if side == "buy":
            cap = value(e["price_cap"], "price cap", positive=True)
            fee = money(e.get("fee_buffer", 0))
            amount = money(e["amount"], positive=True)
            if amount < size * cap + fee:
                raise Invalid("reservation insufficient for limit and fee")
    o = Order(grant_id, code, side, size, cap, fee)
    if side == "buy":
        consumed, committed = b.grant_totals(grant_id)
        if consumed + committed + amount > g.cap:
            raise Invalid("shared authorization budget exhausted")
        o.reserve = b.take_cash(amount, g.sale_cash)
    else:
        if size > b.sell_remaining(code):
            raise Invalid("insufficient sellable units")
        o.sell_commitment = size
    b.orders[order_id] = o


def order(b, e, *, external=False):
    oid = key(e["order"])
    if oid not in b.orders:
        if external:
            raise Waiting("order evidence missing locally")
        raise Invalid("unknown local order")
    return b.orders[oid]


def order_lifecycle(b, e):
    kind = e["kind"]
    o = order(b, e, external=kind in ("accept", "reject", "cancel_confirm"))
    if kind == "submit":
        grant_for(b, o.grant, e["received"])
        request = key(e["request"])
        if (o.status != "ready" or request in b.requests or
                b.positions[o.code].tradable != "open" or any(x.uncertain for x in b.orders.values())):
            raise Invalid("cannot submit or reuse request ID")
        b.requests[request] = e["order"]
        o.status, o.request, o.submitted_at = "submitted", request, e["at"]
        return
    if kind == "cancel" and o.status == "ready":
        retire(b, o, "canceled", e["at"])
        return
    if o.submitted_at is None:
        raise Waiting("submission evidence missing") if kind in ("accept","reject","cancel_confirm") else Invalid("order not submitted")
    if e["at"] < o.submitted_at:
        raise Invalid("event predates request")
    if kind == "accept":
        if o.terminal_at is not None and e["at"] > o.terminal_at:
            raise Invalid("acceptance conflicts with terminal order chronology")
        if o.status == "submitted":
            o.status = "accepted"
        o.uncertain = False
    elif kind == "timeout" and o.status not in TERMINAL:
        o.uncertain = True
    elif kind == "cancel" and o.status not in TERMINAL:
        o.cancel_requested = True
    elif kind in ("reject", "unsent"):
        if o.status != "submitted" or o.filled or o.fund_paid:
            raise Invalid("rejection or not-sent acknowledgement conflicts with execution")
        retire(b, o, "rejected", e["at"])
    elif kind == "cancel_confirm":
        if not o.cancel_requested or o.status in ("canceled", "rejected"):
            raise Invalid("cancel evidence conflicts with local order")
        if o.status != "filled":
            retire(b, o, "canceled", e["at"])
    else:
        raise Invalid("operation not legal for current order")


def retry_check(b, e):
    o = order(b, e)
    grant = grant_for(b, o.grant, e["received"])
    if (o.uncertain or o.status not in ("rejected", "canceled") or o.filled or
            o.fund_paid or o.submitted_at is None or o.terminal_at is None or
            b.positions[o.code].tradable != "open" or any(x.uncertain for x in b.orders.values())):
        raise Invalid("cannot establish an unused, terminated request")
    used, committed = b.grant_totals(o.grant)
    if o.side == "buy":
        required = (o.limit_size if b.instruments[o.code].channel == "fund" else
                    o.limit_size * o.price_cap + o.fee_buffer)
        if min(grant.cap - used - committed, b.available(grant.sale_cash)) < required:
            raise Invalid("remaining authorization or confirmed cash inadequate")
    elif b.sell_remaining(o.code) < o.limit_size:
        raise Invalid("remaining confirmed sellable units inadequate")
    # Eligibility only. A new reservation and request identifier are required.


def fund_due(b, e):
    o = order(b, e)
    amount = money(e["amount"], positive=True)
    due = sum((f.pay for f in b.fills.values() if f.order == e["order"]), ZERO)
    if amount > due - sum(o.reserve.values()):
        raise Invalid("no corresponding confirmed liability shortfall")
    for source, used in b.take_cash(amount, flag(e.get("sale_cash", False))).items():
        o.reserve[source] = o.reserve.get(source, ZERO) + used


STATE_HANDLERS = {
    "plan": plan, "authorize": authorize, "reserve": reserve, "retry_check": retry_check,
    **dict.fromkeys(("expire", "invalidate", "revoke"), change_plan),
    **dict.fromkeys(("submit", "accept", "reject", "unsent", "timeout", "cancel",
                     "cancel_confirm"), order_lifecycle),
    "fund_due": fund_due,
}
