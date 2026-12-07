"""Money is carried by its authorization source, with a single reserved intent."""
from dataclasses import dataclass, field

from ..state import Q

ZERO=Q(0)


@dataclass
class CashSource:
    amount: Q
    source: str
    scope: frozenset
    expiry: int | None = None
    reserved: Q = ZERO

    def usable(self, asset, step, side="buy"):
        return (self.expiry is None or step <= self.expiry) and (asset,side) in self.scope


@dataclass
class Wallet:
    cash: dict[str,CashSource]=field(default_factory=dict)

    @property
    def total(self):
        return sum((p.amount for p in self.cash.values()),ZERO)

    @property
    def locked(self):
        return sum((p.reserved for p in self.cash.values()),ZERO)

    def add(self, ident, amount, source, scope, expiry=None):
        if ident in self.cash or amount<0:
            raise ValueError("duplicate or negative receipt")
        self.cash[ident]=CashSource(amount,source,frozenset(scope),expiry)

    def budget(self, assets, step):
        return sum((p.amount-p.reserved for p in self.cash.values()
                    if any(p.usable(a,step) for a in assets)),ZERO)

    def reserve(self, asset, step, amount):
        if amount<0:
            raise ValueError("invalid reserve")
        pending=amount
        tags={}
        for k,p in self.cash.items():
            if p.usable(asset,step):
                take=min(p.amount-p.reserved,pending)
                if take:
                    tags[k]=take
                    pending-=take
                if not pending:
                    break
        if pending:
            return None
        for k,take in tags.items():
            self.cash[k].reserved+=take
        return tags

    def release(self, tags):
        for k,n in tags.items():
            p=self.cash[k]
            if n>p.reserved:
                raise ArithmeticError("cannot release nonexistent reservation")
            p.reserved-=n

    def pay(self, asset, step, tags, amount):
        if amount<0 or amount>sum(tags.values()) or any(
            not self.cash[k].usable(asset,step) or n>self.cash[k].reserved for k,n in tags.items()
        ):
            return False
        due=amount
        for k,n in tags.items():
            take=min(due,n)
            self.cash[k].amount-=take
            due-=take
        self.release(tags)
        self.validate()
        return True

    def validate(self):
        if any(not 0<=p.reserved<=p.amount for p in self.cash.values()):
            raise ArithmeticError("cash source or lock does not reconcile")
