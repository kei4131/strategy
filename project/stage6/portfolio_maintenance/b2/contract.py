"""Explicit synthetic cash, authority, instrument and event contracts."""
from dataclasses import dataclass, field
from fractions import Fraction

Q = Fraction
ZERO = Q(0)
CENT = Q(".01")
LOCAL = frozenset(("plan", "authorize", "invalidate", "expire", "revoke", "reserve",
                   "submit", "cancel", "timeout", "fund_due", "retry_check", "unsent"))
TERMINAL = frozenset(("filled", "canceled", "rejected"))


class Invalid(ValueError):
    """Invalid command or evidence requiring inspection."""


class Waiting(Invalid):
    """Known dependency missing; evidence needs explicit replay."""


def value(x, name="amount", *, positive=False, step=None):
    if type(x) not in (str, int, Q):
        raise Invalid(f"{name}: expected exact decimal or rational")
    try:
        n = Q(x)
    except (ValueError, ZeroDivisionError) as exc:
        raise Invalid(f"{name}: malformed number") from exc
    if n < 0 or (positive and not n) or (step and (n / step).denominator != 1):
        raise Invalid(f"{name}: range or precision")
    return n


def money(x, *, positive=False):
    return value(x, positive=positive, step=CENT)


def key(x):
    if not isinstance(x, str) or not x.strip() or x != x.strip():
        raise Invalid("missing or invalid identifier")
    return x


def tick(x):
    if type(x) is not int or x < 0:
        raise Invalid("invalid time")
    return x


def flag(x):
    if type(x) is not bool:
        raise Invalid("expected boolean")
    return x


@dataclass(frozen=True)
class Instrument:
    code: str
    channel: str
    buy_lot: int = 100
    share_step: Q = Q(1)
    allow_odd_exit: bool = False
    trade_proceeds: bool = False
    withdraw_proceeds: bool = False
    same_day_sell: bool = False

    def validate(self):
        key(self.code)
        if self.channel not in ("ETF", "fund") or type(self.buy_lot) is not int or self.buy_lot < 1:
            raise Invalid("invalid channel or lot")
        step = value(self.share_step, positive=True)
        if type(self.share_step) is not Q or (self.channel == "ETF" and step != 1):
            raise Invalid("invalid share step")
        for field_value in (self.allow_odd_exit, self.trade_proceeds,
                            self.withdraw_proceeds, self.same_day_sell):
            flag(field_value)
        return self


@dataclass
class Position:
    settled: Q = ZERO
    sellable: Q = ZERO
    mark: Q | None = None
    tradable: str = "open"
    market_at: int = 0


@dataclass
class Plan:
    phase: str = "awaiting_authorization"


@dataclass
class Grant:
    plan: str
    version: str
    cap: Q
    scope: tuple[tuple[str, str], ...]
    start: int
    end: int
    allow_sell: bool
    sale_cash: bool
    state: str = "effective"


@dataclass
class Order:
    grant: str
    code: str
    side: str
    limit_size: Q
    price_cap: Q | None
    fee_buffer: Q
    reserve: dict[str, Q] = field(default_factory=dict)
    status: str = "ready"
    request: str | None = None
    submitted_at: int | None = None
    terminal_at: int | None = None
    cancel_requested: bool = False
    uncertain: bool = False
    filled: Q = ZERO
    sell_commitment: Q = ZERO
    fund_paid: Q = ZERO
    paid_at: int | None = None
    confirmed_at: int | None = None
    fund_units_unreleased: Q = ZERO
    fund_fee: Q = ZERO
    fund_net: Q = ZERO
    claim: Q = ZERO
    refund: Q = ZERO
    refunded: Q = ZERO
    fund_final: bool = False


@dataclass
class Fill:
    order: str
    units: Q
    price: Q
    gross: Q
    fee: Q
    fee_final: bool
    at: int
    session: int
    fee_at: int | None = None
    unreleased_units: Q = ZERO
    pay: Q = ZERO
    receive: Q = ZERO
    pending_units: Q = ZERO
    paid: Q = ZERO
    received_cash: Q = ZERO

    def settlement(self, order):
        if self.pending_units and self.pending_units != self.units:
            return "partial"
        if self.pay or self.receive or self.pending_units:
            return "partial" if (self.paid or self.received_cash
                    or (order.side == "buy" and not self.pending_units)) else "pending"
        return "complete" if self.fee_final else "fee_pending"


@dataclass
class Book:
    instruments: dict[str, Instrument]
    positions: dict[str, Position]
    cash: dict[str, Q]
    cash_locked: Q
    plans: dict[tuple[str, str], Plan] = field(default_factory=dict)
    grants: dict[str, Grant] = field(default_factory=dict)
    orders: dict[str, Order] = field(default_factory=dict)
    fills: dict[str, Fill] = field(default_factory=dict)
    requests: dict[str, str] = field(default_factory=dict)
    cash_at: dict[str, int] = field(default_factory=dict)

    def holdings(self, code):
        return self.positions[code].settled + sum(
            f.pending_units for f in self.fills.values() if self.orders[f.order].code == code)

    def grant_totals(self, grant):
        orders = {k: o for k, o in self.orders.items() if o.grant == grant and o.side == "buy"}
        fills = [f for f in self.fills.values() if f.order in orders]
        consumed = sum((o.fund_paid for o in orders.values()), ZERO) + sum(
            (f.gross + f.fee for f in fills), ZERO)
        committed = sum((max(ZERO, sum(o.reserve.values()) -
                             sum(f.pay for f in fills if f.order == k))
                         for k, o in orders.items()), ZERO)
        return consumed, committed

    def sell_remaining(self, code):
        return self.positions[code].sellable - sum(
            o.sell_commitment for o in self.orders.values() if o.code == code)

    def available(self, sale_cash):
        return sum((v for k, v in self.cash.items() if k == "base" or
                    sale_cash and k.startswith(("trade:", "withdraw:"))), ZERO)

    def take_cash(self, amount, sale_cash=False):
        if amount > self.available(sale_cash):
            raise Invalid("insufficient eligible free cash")
        taken = {}
        for source in sorted(self.cash):
            if source != "base" and not (sale_cash and source.startswith(("trade:", "withdraw:"))):
                continue
            used = min(self.cash[source], amount)
            if used:
                taken[source] = used
                self.cash[source] -= used
                amount -= used
        return taken

    def credit(self, source, amount, *, at=None):
        self.cash[source] = self.cash.get(source, ZERO) + amount
        if at is not None:
            self.cash_at[source] = max(at, self.cash_at.get(source, 0))

    def totals(self):
        data = {
            "free_for_trade": self.available(True),
            "free_base": self.available(False),
            "withdrawable": sum((v for k, v in self.cash.items()
                                 if k == "base" or k.startswith("withdraw:")), ZERO),
            "held_settlement_cash": sum((v for k, v in self.cash.items()
                                          if k.startswith("held:")), ZERO),
            "initial_locked": self.cash_locked,
            "committed": sum((sum(o.reserve.values()) for o in self.orders.values()
                              if o.status == "ready"), ZERO),
            "order_locked": sum((sum(o.reserve.values()) for o in self.orders.values()
                                 if o.status != "ready"), ZERO),
            "transition_right": sum((o.claim for o in self.orders.values()), ZERO),
            "receivable": (sum((f.receive for f in self.fills.values()), ZERO) +
                           sum((o.refund for o in self.orders.values()), ZERO)),
            "payable": sum((f.pay for f in self.fills.values()), ZERO),
        }
        units = {code: self.holdings(code) for code in self.positions}
        marks_known = all(not qty or self.positions[code].mark is not None
                          for code, qty in units.items())
        data["securities"] = (sum((qty * self.positions[code].mark for code, qty in units.items()
                                   if qty), ZERO) if marks_known else None)
        data["economic_value"] = (sum(self.cash.values()) + self.cash_locked +
                                  data["committed"] + data["order_locked"] +
                                  data["securities"] + data["transition_right"] +
                                  data["receivable"] - data["payable"] if marks_known else None)
        return data

    def validate(self):
        for amount in (*self.cash.values(), self.cash_locked):
            money(amount)
        for code, position in self.positions.items():
            step = self.instruments[code].share_step
            for n in (position.settled, position.sellable, self.sell_remaining(code)):
                value(n, step=step)
            if position.sellable > position.settled:
                raise Invalid("sellable exceeds settled shares")
        for code, position in self.positions.items():
            unreleased = sum(f.unreleased_units for f in self.fills.values()
                             if self.orders[f.order].code == code)
            unreleased += sum(o.fund_units_unreleased for o in self.orders.values() if o.code == code)
            if unreleased + position.sellable > position.settled:
                raise Invalid("share eligibility attribution exceeds settled holdings")
        for order in self.orders.values():
            for amount in (*order.reserve.values(), order.claim, order.refund,
                           order.refunded, order.fund_paid):
                money(amount)
            step = self.instruments[order.code].share_step
            value(order.sell_commitment, step=step)
            value(order.fund_units_unreleased, step=step)
            for amount in (order.fund_net, order.fund_fee):
                money(amount)
            if order.fund_paid != order.claim + order.fund_net + order.fund_fee + order.refund + order.refunded:
                raise Invalid("fund payment, confirmed net and refund do not reconcile")
        for fill in self.fills.values():
            order = self.orders[fill.order]
            for amount in (fill.pay, fill.receive, fill.gross, fill.fee,
                           fill.paid, fill.received_cash):
                money(amount)
            step = self.instruments[order.code].share_step
            value(fill.pending_units, step=step)
            value(fill.unreleased_units, step=step)
            if fill.pending_units + fill.unreleased_units > fill.units:
                raise Invalid("pending shares exceed confirmed fill")
            if fill.pending_units > fill.units:
                raise Invalid("settled units exceed confirmed fill")
            net = fill.paid + fill.pay - fill.receive - fill.received_cash
            expected = fill.fee + (fill.gross if order.side == "buy" else -fill.gross)
            if net != expected:
                raise Invalid("fill settlement does not reconcile")
