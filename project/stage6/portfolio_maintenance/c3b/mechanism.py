"""A research maintenance demand survives until its own terminal event."""
from dataclasses import dataclass
from ..state import Q

ZERO=Q(0)
ORDINARY=Q(".05")
SEVERE=Q(".10")
LEVY_LIMIT=Q(".01")
MIN_DELTA=Q(".005")


@dataclass(frozen=True)
class SellPermit:
    scope: frozenset
    maximum: Q
    expiry: int
    purpose: str = "rebalance"
    reuse: bool = True

    def accepts(self, orders, sellable, step, purpose):
        return (step<=self.expiry and purpose==self.purpose and orders
                and sum((units*px for _,units,px in orders),ZERO)<=self.maximum
                and all((asset,"sell") in self.scope and 0<units<=sellable[asset]
                        for asset,units,_ in orders))


@dataclass
class Need:
    id: str
    created: int
    triggers: tuple
    target: tuple
    permit: SellPermit
    stage: str = "sale_submitted"
    received: int = 0
    filled: int = 0
    purpose: str = "rebalance"


@dataclass
class Gate:
    session: int = -21
    resources: tuple | None = None
    prices: tuple | None = None

    def eligible(self, step, resources, prices, *, active=None):
        if active is not None:
            return False
        elapsed=step-self.session
        if elapsed<5:
            return False
        if self.resources is None or elapsed>=21 or self.resources!=resources:
            return True
        return any(abs(p-old)>=old/20 for p,old in zip(prices,self.prices,strict=True))

    def record(self, step, resources, prices):
        self.session,self.resources,self.prices=step,resources,prices


def waiting_choice(mode, *, severe, elapsed, forecast, forecast_works):
    if severe or elapsed>=5:
        return "review"
    if mode=="F":
        return "fixed_wait"
    if mode=="G" and forecast>0 and forecast_works:
        return "capacity_wait"
    return "review"
