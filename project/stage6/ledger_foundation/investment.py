"""Single-currency investment replay with exact shares and explicit valuation evidence."""
from collections import defaultdict
from fractions import Fraction

from .ledger import nonnegative, number


class InvestmentPool:
    def __init__(self):
        self.cash = Fraction(0)
        self.restricted = Fraction(0)
        self.positions = defaultdict(Fraction)
        self.inflow = self.outflow = self.high_contribution = Fraction(0)
        self.shares = Fraction(0)
        self.high_price = None
        self.nav = None
        self.unit_price = None
        self.drawdown = None
        self.unit_status = "unestablished"
        self.history_complete = True

    def valuation(self, event):
        prices = event.get("prices")
        if (prices is None or event.get("valuation_status", "confirmed") != "confirmed"
                or ("valuation_as_of" in event and event.get("at") != event["valuation_as_of"])):
            return None
        if any(units and asset not in prices for asset, units in self.positions.items()):
            return None
        return self.cash + sum(units * nonnegative(prices[asset])
                               for asset, units in self.positions.items() if units)

    def observe_price(self, price):
        if self.high_price is None or price > self.high_price:
            self.high_price = price

    def unit_view(self):
        self.unit_price = self.drawdown = None
        if self.shares is None or self.shares == 0:
            return
        if self.nav is None:
            self.unit_status = "missing_current_valuation"
            return
        self.unit_status = "active"
        self.unit_price = self.nav / self.shares
        self.observe_price(self.unit_price)
        if self.high_price > 0:
            self.drawdown = 1 - self.unit_price / self.high_price

    def open(self, amount):
        if amount <= 0 or self.unit_status != "unestablished":
            raise ValueError("opening requires a verified new pool and positive seed")
        self.cash = self.shares = self.nav = self.inflow = amount

    def import_opening(self, amount):
        if self.unit_status != "unestablished":
            raise ValueError("opening import must be first")
        self.cash = self.nav = nonnegative(amount)
        self.history_complete = False
        self.shares = None
        self.unit_status = "opening_history_unknown"

    def flow(self, amount, event):
        if self.unit_status == "unestablished":
            raise ValueError("use an evidenced opening or import first")
        if amount < 0 and -amount > self.cash - self.restricted:
            raise ValueError("withdrawal exceeds available cash in this reference path")
        before = self.valuation(event)
        self.inflow += max(amount, 0)
        self.outflow += max(-amount, 0)
        self.cash += amount
        self.nav = None if before is None else before + amount
        if self.shares is None or amount == 0:
            return
        if self.shares == 0:
            self.shares = None
            self.unit_status = "restart_policy_pending"
        elif before is None:
            self.shares = None
            self.unit_status = "missing_flow_valuation"
        elif before == 0:
            self.shares = None
            self.unit_status = "zero_unit_price"
        else:
            price = before / self.shares
            self.observe_price(price)
            self.shares += amount / price
            if self.shares == 0:
                self.unit_status = "pool_closed"

    def trade(self, event):
        units = number(event["units"])
        gross = number(event["amount"])
        asset = event["asset"]
        if not units or gross != units * nonnegative(event["price"]):
            raise ValueError("inconsistent confirmed trade")
        if self.positions[asset] + units < 0 or gross > self.cash - self.restricted:
            raise ValueError("trade outside funded long-only reference path")
        self.positions[asset] += units
        self.cash -= gross

    def record(self, event):
        mode = event["type"]
        amount = event.get("amount")
        if mode == "open":
            self.open(number(amount))
        elif mode == "import":
            self.import_opening(number(amount))
        elif mode == "flow":
            self.flow(number(amount), event)
        else:
            if self.unit_status == "unestablished":
                raise ValueError("event requires an opening")
            if mode == "trade":
                self.trade(event)
            elif mode == "fee":
                fee = nonnegative(amount)
                if fee > self.cash - self.restricted:
                    raise ValueError("fee outside funded reference path")
                self.cash -= fee
            elif mode == "dividend":
                self.cash += nonnegative(amount)
            elif mode == "restrict":
                restriction = self.restricted + number(amount)
                if not 0 <= restriction <= self.cash:
                    raise ValueError("cash restriction is outside cash balance")
                self.restricted = restriction
            elif mode != "mark":
                raise ValueError("unrecognized investment event")
            self.nav = self.valuation(event)
        self.high_contribution = max(self.high_contribution, self.inflow-self.outflow)
        self.unit_view()

    def summary(self):
        net = self.inflow - self.outflow if self.history_complete else None
        return {
            "I": self.inflow if self.history_complete else None,
            "O": self.outflow if self.history_complete else None,
            "N": net, "H": self.high_contribution if self.history_complete else None,
            "observed_I": self.inflow, "observed_O": self.outflow,
            "NAV": self.nav, "C": self.cash - self.restricted,
            "Q": self.shares, "U": self.unit_price, "high": self.high_price, "DD": self.drawdown,
            "pnl": self.nav - net if self.nav is not None and net is not None else None,
            "units": {asset: units for asset, units in self.positions.items() if units},
            "unit_status": self.unit_status,
        }


def investment(events):
    pool = InvestmentPool()
    timeline = []
    for event in events:
        pool.record(event)
        timeline.append(pool.summary())
    return {
        **pool.summary(),
        "Q_path": [point["Q"] for point in timeline],
        "U_path": [point["U"] for point in timeline],
        "DD_path": [point["DD"] for point in timeline],
        "timeline": timeline,
    }
