"""Preregistered deterministic fixtures and independent expected end states."""
from copy import deepcopy
from dataclasses import dataclass, field
import random

from .contract import Instrument, Q
from .engine import EXTERNAL, Machine

SEED = 63502
N_RANDOM = 120
ETF = Instrument("ETF", "ETF", allow_odd_exit=True, trade_proceeds=True, withdraw_proceeds=True)
FUND = Instrument("FUND", "fund", share_step=Q(".01"), trade_proceeds=True, withdraw_proceeds=True)


def opening(cash=1000, *, etf=0, fund=0, locked=0):
    return dict(instruments=(ETF, FUND), cash=cash, cash_locked=locked,
                positions={"ETF": {"settled": etf, "sellable": etf, "mark": 2},
                           "FUND": {"settled": fund, "sellable": fund, "mark": 2}})


def fail_at(point):
    def injected(step):
        if step == point:
            raise RuntimeError(f"synthetic defect at {point}")
    return injected


@dataclass
class Scenario:
    id: str
    description: str
    raw: dict = field(default_factory=opening)
    events: list = field(default_factory=list)
    expected: dict = field(default_factory=dict)

    def add(self, kind, *, result="applied", at=None, ref=None, evidence=None,
            fault=None, **fields):
        n = len(self.events) + 1
        e = dict(id=f"{self.id}-{n:03}", kind=kind, at=n if at is None else at, received=n,
                 evidence=evidence or ("synthetic_confirmed" if kind in EXTERNAL else "local"),
                 **fields)
        if kind in EXTERNAL:
            e["ref"] = ref or f"ref/{e['id']}"
        self.events.append((e, fault, result))
        return e

    def repeat(self, event, *, structural=True, **changes):
        e = deepcopy(event)
        e.update(changes)
        if not structural:
            e.update(id=f"{self.id}-{len(self.events) + 1:03}", received=len(self.events) + 1)
        self.events.append((e, None, "conflict" if changes else "duplicate"))

    def authority(self, cap=900, *, grant="g", scope=None, sale_cash=False, expires=100):
        p = f"plan-{grant}"
        self.add("plan", plan=p, version="1")
        self.add("authorize", plan=p, version="1", grant=grant, cap=cap, expires=expires,
                 scope=scope or [("ETF","buy"), ("ETF","sell"), ("FUND","buy"), ("FUND","sell")],
                 allow_sell=True, sale_cash=sale_cash)

    def order(self, oid="o", *, grant="g", code="ETF", side="buy", size=100,
              amount=None, price="2.10", fee=8, accept=True):
        fields = dict(order=oid, grant=grant, code=code, side=side, size=size)
        if code == "ETF" and side == "buy":
            fields.update(price_cap=price, amount=amount or str(int(size) * Q(price) + fee),
                          fee_buffer=fee)
        self.add("reserve", **fields)
        self.add("submit", order=oid, request=f"request/{oid}")
        if accept:
            self.add("accept", order=oid)

    def execution(self, ref="fill", *, oid="o", code="ETF", side="buy", units=100,
                  price=2, fee=5, final=True, **fields):
        gross = fields.pop("gross", str(Q(units) * Q(price)))
        return self.add("fill", ref=ref, order=oid, code=code, side=side, units=units,
                        price=price, gross=gross, fee=fee, fee_final=final, **fields)

    def settle(self, ref="fill", **fields):
        return self.add("settle", fill=ref, **fields)

    def run(self, *, check=True):
        machine = Machine.start(self.raw)
        if machine.initialization.status != "applied":
            raise AssertionError(machine.initialization)
        states = []
        for raw, fault, expected in self.events:
            result = machine.apply(raw, fault=fail_at(fault) if fault else None)
            if check and result.status != expected:
                raise AssertionError((self.id, raw["id"], expected, result))
            states.append((result, machine.snapshot(), machine.pending, machine.alerts))
        if check:
            for name, observed in summarize(machine).items():
                if name in self.expected and observed != self.expected[name]:
                    raise AssertionError((self.id, name, observed, self.expected[name]))
        return machine, states


def summarize(m):
    book = m.snapshot()
    out = dict(book.totals())
    out.update(etf=book.holdings("ETF"), fund=book.holdings("FUND"),
               etf_sellable=book.positions["ETF"].sellable, fund_sellable=book.positions["FUND"].sellable,
               fees=(sum((f.fee for f in book.fills.values()), Q(0)) +
                     sum((o.fund_fee for o in book.orders.values()), Q(0))),
               pending=len(m.pending), alerts=len(m.alerts))
    return out


def registered():
    s = Scenario("N01", "One buy, pay and receive shares, then separately permit sale",
                 expected=dict(free_base=795, economic_value=995, etf=100, etf_sellable=100))
    s.authority()
    s.order()
    s.execution(session=10)
    s.settle(pay=205, units=100, session=10)
    s.add("shares_available", fill="fill", units=100, session=11)
    yield s

    s = Scenario("N02", "Two purchases sharing one limited grant; third exceeds cap",
                 expected=dict(etf=200, free_base=590, economic_value=990))
    s.authority(cap=450)
    for i in (1, 2):
        s.order(f"o{i}")
    s.add("reserve", order="o3", grant="g", code="ETF", side="buy", size=100,
          price_cap=2, amount=205, fee_buffer=5, result="rejected")
    for i in (1, 2):
        s.execution(f"f{i}", oid=f"o{i}")
        s.settle(f"f{i}", units=100, pay=205)
    yield s

    s = Scenario("N03", "Multiple partial executions with final total order commission",
                 expected=dict(etf=100, free_base=795, economic_value=995, fees=5))
    s.authority()
    s.order()
    s.execution("f1", units=40, fee=0, final=False)
    s.settle("f1", pay=80, units=40)
    s.execution("f2", units=60, fee=0, final=False)
    s.add("fee", fill="f1", previous_fee=0, fee=0, fee_final=True)
    s.add("fee", fill="f2", previous_fee=0, fee=5, fee_final=True)
    s.settle("f2", pay=125, units=60)
    yield s

    s = Scenario("N04", "Sell with separate receivable, trade and withdrawal dates", opening(cash=0, etf=100),
                 expected=dict(etf=0, payable=0, receivable=0, free_for_trade=195,
                               free_base=0, withdrawable=95, economic_value=195))
    s.authority(cap=400)
    s.order(side="sell")
    s.execution(side="sell")
    s.add("reserve", order="bad", grant="g", code="ETF", side="buy",
          size=100, price_cap=1, amount=105, fee_buffer=5, result="rejected")
    s.settle(receive=100)
    s.settle(receive=95)
    s.add("cash_available", source="fill", amount=195, availability="trade")
    s.add("cash_available", source="fill", origin="trade", amount=95, availability="withdraw")
    s.add("reserve", order="no-reuse", grant="g", code="ETF", side="buy",
          size=100, price_cap=1, amount=105, fee_buffer=5, result="rejected")
    yield s

    s = Scenario("N05", "Fund subscription: cash, temporary right, units, partial refund",
                 expected=dict(fund=Q("49.50"), held_settlement_cash=Q(".40"),
                               receivable=Q(".10"), economic_value=Q("999.5"), fund_sellable=0))
    s.authority()
    s.order(code="FUND")
    s.add("fund_pay", order="o", amount=100)
    s.add("fund_confirm", order="o", code="FUND", side="buy", units="49.50", nav=2,
          net=99, fee=".50", refund=".50")
    s.add("refund", order="o", amount=".40")
    yield s

    s = Scenario("N06", "Fund redemption: confirm NAV, fee, partial arrival", opening(cash=0, fund=50),
                 expected=dict(fund=20, receivable=Q("19.5"), held_settlement_cash=40,
                               economic_value=Q("99.5")))
    s.authority()
    s.order(code="FUND", side="sell", size=30)
    s.execution(code="FUND", side="sell", units=30, fee=".50")
    s.settle(receive=40)
    yield s

    s = Scenario("P01", "Execution price differs within cap and fee is lower",
                 expected=dict(etf=100, free_base=789, economic_value=989))
    s.authority()
    s.order()
    s.execution(price="2.09", fee=2)
    s.settle(pay=211, units=100)
    yield s

    s = Scenario("P02", "Late fee decrease after payment becomes explicit refund",
                 expected=dict(etf=100, free_base=792, held_settlement_cash=5,
                               economic_value=997, fees=3))
    s.authority()
    s.order()
    s.execution(fee=8, final=False)
    s.settle(pay=208, units=100)
    s.add("fee", fill="fill", previous_fee=8, fee=3, fee_final=True)
    s.settle(receive=5)
    yield s

    s = Scenario("P03", "Confirmed overfill beyond price, quantity and authorization",
                 expected=dict(etf=101, economic_value=Q("975.89"), free_base=782, payable=Q("226.11"), alerts=1))
    s.authority(cap=218)
    s.order()
    s.execution(units=101, price="2.11", fee=13, result="applied_with_alert")
    yield s

    s = Scenario("P04", "Confirmed fund NAV produces fractional units and residual refund",
                 expected=dict(fund=Q("47.37"), receivable=Q(".02"), economic_value=Q("994.76")))
    s.authority()
    s.order(code="FUND")
    s.add("fund_pay", order="o", amount=100)
    s.add("fund_confirm", order="o", code="FUND", side="buy", units="47.37", nav="2.10",
          net="99.48", fee=".50", refund=".02", rounding="half_up")
    yield s

    s = Scenario("P05", "Price times quantity gives fractional cents, distinct from market mark",
                 expected=dict(etf=100, free_base=Q("799.99"), economic_value=Q("999.99")))
    s.authority()
    s.order()
    s.execution(price="2.00005", gross="200.01", fee=0, rounding="half_up")
    s.settle(pay="200.01", units=100)
    yield s

    s = Scenario("P06", "Unauditable and locked money cannot cover reservation; confirmed deposit can",
                 opening(cash=100, locked=1000), expected=dict(initial_locked=1000, order_locked=218,
                   economic_value=1250, free_base=32))
    s.authority(cap=300)
    s.add("reserve", order="bad", grant="g", code="ETF", side="buy", size=100,
          price_cap=2, amount=205, fee_buffer=5, result="rejected")
    s.add("deposit", amount=150, evidence="unverified", result="rejected")
    s.add("deposit", amount=150)
    s.order()
    yield s

    s = Scenario("E01", "Confirmed rejection releases reserve and gives conditional retry eligibility",
                 expected=dict(etf=0, free_base=1000))
    s.authority()
    s.order(accept=False)
    s.add("reject", order="o")
    s.add("retry_check", order="o")
    yield s

    s = Scenario("E02", "Cancel request holds funds until confirmation; duplicates have no effect",
                 expected=dict(etf=0, free_base=1000))
    s.authority()
    s.order()
    s.add("cancel", order="o")
    notice = s.add("cancel_confirm", order="o")
    s.repeat(notice, structural=False)
    yield s

    s = Scenario("E03", "Partial fill after cancel request; resize reserve only on confirmation",
                 expected=dict(etf=40, free_base=915, economic_value=995))
    s.authority()
    s.order()
    s.add("cancel", order="o")
    s.execution(units=40)
    s.add("cancel_confirm", order="o")
    s.settle(pay=85, units=40)
    yield s

    s = Scenario("E04", "Unknown submission, no blind retry; expiry preserves outstanding locks",
                 expected=dict(etf=0, free_base=782, order_locked=218))
    s.authority(expires=5)
    s.order(accept=False)
    s.add("timeout", order="o")
    s.add("retry_check", order="o", result="rejected")
    s.add("expire", plan="plan-g", version="1")
    s.add("accept", at=5, order="o")
    yield s

    s = Scenario("E05", "Cancellation confirmation followed by late credible fill and manual funding",
                 expected=dict(etf=40, free_base=915, economic_value=995, alerts=1, payable=0))
    s.authority()
    s.order()
    requested = s.add("cancel", order="o")
    s.add("cancel_confirm", order="o")
    s.execution(units=40, at=requested["at"], result="applied_with_alert")
    s.add("fund_due", order="o", amount=85)
    s.settle(pay=85, units=40)
    yield s

    s = Scenario("E06", "Failed subscription: confirm refund claim; receive only confirmed parts",
                 expected=dict(fund=0, receivable=40, held_settlement_cash=60, economic_value=1000))
    s.authority()
    s.order(code="FUND")
    s.add("fund_pay", order="o", amount=100)
    s.add("fund_fail", order="o", refund=100)
    s.add("refund", order="o", amount=60)
    yield s

    s = Scenario("E07", "Partial pay and shares settle at different times",
                 expected=dict(etf=100, etf_sellable=0, order_locked=105, payable=105, economic_value=995))
    s.authority()
    s.order()
    s.execution()
    s.settle(pay=100, units=40)
    yield s

    s = Scenario("E08", "Receipt before fill evidence, review replays it once",
                 opening(cash=0, etf=100), expected=dict(etf=0, held_settlement_cash=195,
                                                        receivable=0, pending=0))
    s.authority()
    s.order(side="sell")
    early = s.settle(receive=195)
    s.events[-1] = (early, None, "deferred")
    s.execution(side="sell", at=5)
    s.add("review", evidence="reviewed", target=early["id"])
    yield s

    s = Scenario("D01", "Repeat deposit, acceptance, fill, settlement and fee correction",
                 expected=dict(etf=100, free_base=890, economic_value=1090, fees=10))
    deposit = s.add("deposit", amount=100)
    s.repeat(deposit, structural=False)
    s.authority()
    s.order()
    s.repeat(s.events[-1][0])
    fill = s.execution(fee=5, final=False)
    s.repeat(fill)
    s.repeat(fill, structural=False)
    fee = s.add("fee", fill="fill", previous_fee=5, fee=10, fee_final=True)
    s.repeat(fee, structural=False)
    settle = s.settle(pay=210, units=100)
    s.repeat(settle, structural=False)
    yield s

    s = Scenario("D02", "Same event ID and same external reference both detect conflicts",
                 expected=dict(free_base=1100, economic_value=1100, alerts=2))
    event = s.add("deposit", amount=100)
    s.repeat(event, amount=200)
    s.repeat(event, structural=False, amount=500)
    s.add("plan", plan="blocked", version="1", result="rejected")
    yield s

    s = Scenario("D03", "Invalid settlement precision and illegal fractional ETF share",
                 expected=dict(etf=0, free_base=782, economic_value=1000, alerts=2))
    s.authority()
    s.order()
    s.execution("bad-unit", units="1.5", result="rejected")
    s.execution("bad-amount", gross="200.001", result="rejected")
    yield s

    s = Scenario("D04", "Undocumented notice followed by fill before acceptance and event-time inversion",
                 expected=dict(etf=100, free_base=795, pending=0, economic_value=995))
    s.authority()
    s.order(accept=False)
    s.execution("unknown", evidence="unverified", result="rejected")
    s.execution("f2", units=60, fee=5, at=6)
    s.execution("f1", units=40, fee=0, at=5)
    s.add("accept", order="o", at=4)
    s.settle("f2", pay=125, units=60)
    s.settle("f1", pay=80, units=40)
    yield s

    s = Scenario("D05", "External fact retained after mutation interrupted, reviewed retry",
                 expected=dict(etf=100, free_base=795, payable=0, pending=0, alerts=0))
    s.authority()
    s.order()
    ev = s.execution(fault="mutated", result="fault")
    s.add("retry_check", order="o", result="rejected")
    s.add("review", evidence="reviewed", target=ev["id"])
    s.settle(pay=205, units=100)
    yield s

    s = Scenario("D06", "Execution replay includes a market mark and confirmed withdrawal",
                 opening(cash=1000, etf=100), expected=dict(etf=100, free_base=950,
                                                       economic_value=1130, pending=0))
    s.add("market", code="ETF", mark="1.8", tradable="open")
    s.add("withdraw", amount=50)
    yield s


def pressure():
    rng = random.Random(SEED)
    for index in range(N_RANDOM):
        s = Scenario(f"S01-{index+1:03}", "Seeded valid fragmented execution")
        cut = rng.randint(1,99)
        ticks = [rng.randint(190,209), rng.randint(190,209)]
        fee = rng.randint(0,8)
        p1, p2 = (Q(x,100) for x in ticks)
        total = cut*p1+(100-cut)*p2+fee
        s.expected = dict(etf=100, free_base=1000-total, economic_value=1200-total, fees=fee)
        s.authority()
        s.order()
        fills = [("f1", cut, p1, 0, 6), ("f2", 100-cut, p2, fee, 7)]
        if rng.choice((False, True)):
            fills.reverse()
            # Keep occurred time <= received when the later fill is observed first.
            s.add("accept", order="o", at=5)
        for ref, units, price, paid_fee, at in fills:
            ev = s.execution(ref, units=units, price=str(price), fee=paid_fee, at=at)
            if rng.choice((False, True)):
                s.repeat(ev, structural=False)
        s.settle("f1", pay=str(cut*p1), units=cut)
        s.settle("f2", pay=str((100-cut)*p2+fee), units=100-cut)
        yield s
