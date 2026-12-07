"""Confirmed fills, rights and cash settlement. Handlers return economic deltas."""
from dataclasses import dataclass, field

from .contract import Fill, Invalid, Waiting, ZERO, flag, key, money, tick, value
from .orders import order, release_unused, retire
from .precision import gross_amount


@dataclass(frozen=True)
class Change:
    economy: object = ZERO
    units: dict = field(default_factory=dict)
    alerts: tuple = ()


def submitted(b, e):
    o = order(b, e, external=True)
    if o.submitted_at is None:
        raise Waiting("submission evidence missing")
    if e["at"] < o.submitted_at:
        raise Invalid("execution predates submission")
    return o


def identity(o, e):
    if key(e["code"]) != o.code or e["side"] != o.side:
        raise Invalid("confirmed asset or direction differs from order")


def fill(b, e):
    o = submitted(b, e)
    identity(o, e)
    instrument, position = b.instruments[o.code], b.positions[o.code]
    if instrument.channel == "fund" and o.side == "buy":
        raise Invalid("fund subscription uses paid claim and confirmation")
    units = value(e["units"], "units", positive=True, step=instrument.share_step)
    price = value(e["price"], "execution price", positive=True)
    gross = gross_amount(units, price, money(e["gross"], positive=True), e.get("rounding"))
    fee, fee_final = money(e["fee"]), flag(e["fee_final"])
    if fee > gross and o.side == "sell":
        raise Invalid("sell fee exceeds proceeds")
    alerts = []
    if position.tradable != "open" and e["at"] >= position.market_at:
        alerts.append("confirmed execution while latest market status is not open")
    terminal = o.status in ("canceled", "rejected", "filled")
    if terminal:
        if o.status == "rejected" or o.status == "filled" or e["at"] > o.terminal_at:
            alerts.append("confirmed fill contradicts terminal order")
        else:
            alerts.append("late fill after local cancellation")
    if o.filled + units > o.limit_size:
        alerts.append("confirmed fill exceeds requested units")
    if not b.grants[o.grant].start <= e["at"] <= b.grants[o.grant].end:
        alerts.append("confirmed fill outside authorization time")
    if e["ref"].startswith("refund/"):
        raise Invalid("external fill reference uses reserved domain")
    session = tick(e.get("session", e["at"]))
    f = Fill(e["order"], units, price, gross, fee, fee_final, e["at"], session)
    if o.side == "buy":
        f.pending_units, f.pay = units, gross + fee
        signed = units
        if price > o.price_cap:
            alerts.append("confirmed fill above authorized price cap")
        if f.pay + sum((x.pay for x in b.fills.values() if x.order == e["order"]), ZERO) > sum(o.reserve.values()):
            alerts.append("confirmed payable exceeds locked cash")
    else:
        if units > position.sellable or units > b.sell_remaining(o.code) + o.sell_commitment:
            raise Invalid("credible sell exceeds safely attributable sellable shares")
        position.settled -= units
        position.sellable -= units
        o.sell_commitment = max(ZERO, o.sell_commitment - units)
        signed = -units
        f.receive = gross - fee
    b.fills[e["ref"]] = f
    o.filled += units
    o.uncertain = False
    consumed, committed = b.grant_totals(o.grant)
    if consumed + committed > b.grants[o.grant].cap:
        alerts.append("actual execution exceeds shared authorization")
    if not terminal:
        if o.filled >= o.limit_size:
            last_fill = max(x.at for x in b.fills.values() if x.order == e["order"])
            retire(b, o, "filled", last_fill)
        else:
            o.status = "partial"
    expected = (signed * position.mark + (-gross if signed > 0 else gross) - fee
                if position.mark is not None else None)
    return Change(expected, {o.code: signed}, tuple(alerts))


def lookup(b, e):
    reference = key(e["fill"])
    if reference not in b.fills:
        raise Waiting("confirmed fill evidence missing")
    f = b.fills[reference]
    if e["at"] < f.at:
        raise Invalid("settlement or correction predates fill")
    return reference, f, b.orders[f.order]


def discharge(o, amount):
    if amount > sum(o.reserve.values()):
        raise Waiting("payable lacks confirmed reserve; explicit reconciliation required")
    for source in sorted(o.reserve):
        debit = min(amount, o.reserve[source])
        o.reserve[source] -= debit
        amount -= debit


def settle_fill(b, e):
    reference, f, o = lookup(b, e)
    position = b.positions[o.code]
    for field_name in ("pay", "receive"):
        if field_name in e:
            amount = money(e[field_name], positive=True)
            if amount > getattr(f, field_name):
                raise Invalid("confirmed transfer exceeds outstanding settlement")
            setattr(f, field_name, getattr(f, field_name) - amount)
            if field_name == "pay":
                discharge(o, amount)
                f.paid += amount
            else:
                b.credit(f"held:{reference}", amount, at=e["at"])
                f.received_cash += amount
    if "units" in e:
        amount = value(e["units"], "settled units", positive=True,
                       step=b.instruments[o.code].share_step)
        if amount > f.pending_units:
            raise Invalid("confirmed units exceed pending")
        f.pending_units -= amount
        position.settled += amount
        if flag(e.get("sellable", False)):
            if not b.instruments[o.code].same_day_sell and tick(e.get("session", e["at"])) <= f.session:
                raise Invalid("same session sale permission not allowed")
            position.sellable += amount
        else:
            f.unreleased_units += amount
    if not {"pay", "receive", "units"}.intersection(e):
        raise Invalid("empty settlement")
    release_unused(b, o)


def adjust_fee(b, e):
    _, f, o = lookup(b, e)
    fee, old = money(e["fee"]), money(e["previous_fee"])
    last = f.fee_at if f.fee_at is not None else f.at
    if old != f.fee or e["at"] < last or (o.side == "sell" and fee > f.gross):
        raise Invalid("fee evidence fails prior-amount or timing reconciliation")
    delta = fee - old
    if delta > 0:
        net = min(f.receive, delta)
        f.receive -= net
        f.pay += delta - net
    else:
        net = min(f.pay, -delta)
        f.pay -= net
        f.receive += -delta - net
    f.fee, f.fee_final, f.fee_at = fee, flag(e["fee_final"]), e["at"]
    release_unused(b, o)
    alerts = []
    if sum(x.pay for x in b.fills.values() if b.orders[x.order] is o) > sum(o.reserve.values()):
        alerts.append("confirmed fee leaves unfunded payable")
    consumed, committed = b.grant_totals(o.grant)
    if consumed + committed > b.grants[o.grant].cap:
        alerts.append("confirmed fee exceeds shared authorization")
    return Change(-delta, alerts=tuple(alerts))


def fund_payment(b, e):
    o = submitted(b, e)
    if (b.instruments[o.code].channel != "fund" or o.side != "buy" or o.fund_paid
            or o.status in ("canceled", "rejected", "filled")):
        raise Invalid("invalid fund payment state")
    amount = money(e["amount"], positive=True)
    if amount > o.limit_size:
        raise Invalid("confirmed fund remittance exceeds safely attributable authorization")
    discharge(o, amount)
    o.fund_paid = o.claim = amount
    o.paid_at = e["at"]


def finish_fund(b, e):
    o = submitted(b, e)
    if b.instruments[o.code].channel != "fund" or o.side != "buy" or o.fund_final:
        raise Invalid("invalid fund confirmation state")
    if not o.claim:
        raise Waiting("fund payment evidence missing")
    if e["at"] < o.paid_at:
        raise Invalid("fund confirmation predates payment")
    instrument, position = b.instruments[o.code], b.positions[o.code]
    failed = e["kind"] == "fund_fail"
    refund = money(e["refund"])
    if failed:
        units, net, fee = ZERO, ZERO, money(e.get("fee", 0))
    else:
        identity(o, e)
        units = value(e["units"], "confirmed units", positive=True, step=instrument.share_step)
        nav = value(e["nav"], "confirmed NAV", positive=True)
        net = gross_amount(units, nav, money(e["net"], positive=True), e.get("rounding"))
        fee = money(e["fee"])
    if o.claim != net + fee + refund:
        raise Invalid("fund claim, NAV, fees and refund do not reconcile")
    o.claim, o.refund, o.fund_final = ZERO, refund, True
    o.fund_net, o.fund_fee = net, fee
    o.filled = units
    o.confirmed_at = e["at"]
    position.settled += units
    if instrument.same_day_sell:
        position.sellable += units
    else:
        o.fund_units_unreleased = units
    was_terminal = o.status in ("canceled", "rejected")
    retire(b, o, "rejected" if failed else "filled", e["at"])
    expected = -fee if failed else (units * position.mark - net - fee if position.mark is not None else None)
    return Change(expected, {} if failed else {o.code: units},
                  ("fund confirmed after terminal order",) if was_terminal and not failed else ())


def refund(b, e):
    o = order(b, e, external=True)
    if not o.fund_final:
        raise Waiting("fund refund amount not yet confirmed")
    amount = money(e["amount"], positive=True)
    if e["at"] < o.confirmed_at or amount > o.refund:
        raise Invalid("refund receipt exceeds confirmed claim")
    o.refund -= amount
    o.refunded += amount
    b.credit(f"held:refund/{e['order']}", amount, at=e["at"])


def release_cash(b, e):
    reference = key(e["source"])
    amount = money(e["amount"], positive=True)
    availability = e["availability"]
    origin = e.get("origin", "held")
    if origin not in ("held","trade") or availability not in ("trade","withdraw") or origin == availability:
        raise Invalid("invalid cash capability transition")
    if reference.startswith("refund/"):
        oid = reference.removeprefix("refund/")
        if oid not in b.orders or not b.orders[oid].fund_final:
            raise Waiting("fund refund evidence missing")
        o = b.orders[oid]
    else:
        if reference not in b.fills:
            raise Waiting("cash permission predates local fill evidence")
        o = b.orders[b.fills[reference].order]
    instrument = b.instruments[o.code]
    if availability == "trade" and not instrument.trade_proceeds or (
            availability == "withdraw" and not instrument.withdraw_proceeds):
        raise Invalid("channel contract does not confirm requested availability")
    source = f"{origin}:{reference}"
    if source not in b.cash:
        raise Waiting("settled cash not yet recorded")
    if e["at"] < b.cash_at.get(source, 0):
        raise Invalid("availability predates confirmed cash settlement")
    if amount > b.cash[source]:
        raise Invalid("cash permission exceeds confirmed unspent source")
    b.cash[source] -= amount
    b.credit(f"{availability}:{reference}", amount, at=e["at"])


def release_shares(b, e):
    if "fill" in e:
        _, f, o = lookup(b, e)
        source, attr = f, "unreleased_units"
        instrument = b.instruments[o.code]
        if not instrument.same_day_sell and tick(e.get("session", e["at"])) <= f.session:
            raise Invalid("same session sale permission not allowed")
    else:
        o = order(b, e, external=True)
        source, attr = o, "fund_units_unreleased"
        if o.confirmed_at is None:
            raise Waiting("fund confirmation missing")
        if e["at"] < o.confirmed_at:
            raise Invalid("sale permission predates fund confirmation")
    p = b.positions[o.code]
    units = value(e["units"], "available shares", positive=True, step=b.instruments[o.code].share_step)
    if units > getattr(source, attr) or p.sellable + units > p.settled:
        raise Invalid("availability exceeds settled owned shares")
    setattr(source, attr, getattr(source, attr) - units)
    p.sellable += units


def flow(b, e):
    amount = money(e["amount"], positive=True)
    if e["kind"] == "deposit":
        b.credit("base", amount)
        return Change(amount)
    eligible = {k:v for k,v in b.cash.items() if k == "base" or k.startswith("withdraw:")}
    if amount > sum(eligible.values()):
        raise Invalid("insufficient withdrawable funds")
    remaining = amount
    for source, balance in sorted(eligible.items()):
        debit = min(remaining, balance)
        b.cash[source] -= debit
        remaining -= debit
    return Change(-amount)


def market(b, e):
    code = key(e["code"])
    if code not in b.positions:
        raise Invalid("unknown instrument")
    p = b.positions[code]
    if e["tradable"] not in ("open", "halted", "unknown"):
        raise Invalid("unknown market state")
    if e["at"] < p.market_at:
        raise Invalid("older market evidence cannot override a current mark")
    p.market_at = e["at"]
    original = p.mark
    p.tradable = e["tradable"]
    if "mark" in e:
        p.mark = value(e["mark"], "market mark", positive=True) if e["mark"] is not None else None
    units = b.holdings(code)
    expected = ZERO if not units else ((p.mark - original) * units
                                       if p.mark is not None and original is not None else None)
    return Change(expected)


LEDGER_HANDLERS = {
    "fill": fill, "settle": settle_fill, "fee": adjust_fee, "fund_pay": fund_payment,
    "fund_confirm": finish_fund, "fund_fail": finish_fund, "refund": refund,
    "cash_available": release_cash, "shares_available": release_shares,
    "deposit": flow, "withdraw": flow, "market": market,
}
