"""Artificial cents-only fund attribution model, with explicit decision boundaries."""
from copy import deepcopy

POOLS = ('living', 'reserve', 'investment')


def money(value):
    if type(value) is not int or value < 0:
        raise ValueError('amount must be nonnegative integer cents')
    return value


class Ledger:
    def __init__(self, accounts, allocations):
        self.accounts = dict(accounts)
        self.allocations = dict(allocations)
        self.events = []
        self.ids = set()
        self.capital = self.total('investment')
        self.earnings = {'reserve': 0, 'investment': 0}
        self.validate()

    def total(self, pool):
        return sum(v for (account, key), v in self.allocations.items() if key == pool)

    def validate(self):
        for value in (*self.accounts.values(), *self.allocations.values()):
            money(value)
        for (account, pool) in self.allocations:
            if account not in self.accounts or pool not in POOLS:
                raise ValueError('unknown attribution')
        for account, value in self.accounts.items():
            if value != sum(v for (a, _), v in self.allocations.items() if a == account):
                raise ValueError('account and unique pool attributions disagree')

    def post(self, ident, kind, amount, *, account, pool=None, destination=None):
        money(amount)
        if ident in self.ids:
            raise ValueError('duplicate event')
        if account not in self.accounts:
            raise ValueError('unknown account')
        if pool is not None and pool not in POOLS:
            raise ValueError('unknown pool')
        before = deepcopy(self.__dict__)
        try:
            key = (account, pool)
            if kind in ('income', 'reserve_return', 'investment_return'):
                if kind.endswith('_return') and pool != kind.removesuffix('_return'):
                    raise ValueError('return ownership mismatch')
                self.accounts[account] += amount
                self.allocations[key] = self.allocations.get(key, 0) + amount
                if kind.endswith('_return'):
                    self.earnings[pool] += amount
                elif pool == 'investment':
                    self.capital += amount
            elif kind == 'pool_transfer':
                if destination not in POOLS or pool == destination:
                    raise ValueError('invalid destination pool')
                self.allocations[key] = self.allocations.get(key, 0) - amount
                to = (account, destination)
                self.allocations[to] = self.allocations.get(to, 0) + amount
                self.capital += amount * ((destination == 'investment') - (pool == 'investment'))
            elif kind == 'account_transfer':
                if destination not in self.accounts or account == destination:
                    raise ValueError('invalid destination account')
                self.accounts[account] -= amount
                self.accounts[destination] += amount
                self.allocations[key] = self.allocations.get(key, 0) - amount
                to = (destination, pool)
                self.allocations[to] = self.allocations.get(to, 0) + amount
            elif kind == 'spend':
                self.accounts[account] -= amount
                self.allocations[key] = self.allocations.get(key, 0) - amount
                if pool == 'investment':
                    self.capital -= amount
            else:
                raise ValueError('unknown event type')
            self.validate()
            self.ids.add(ident)
            self.events.append(dict(id=ident, kind=kind, cents=amount, account=account, pool=pool, destination=destination))
        except Exception:
            self.__dict__ = before
            raise


def distribution(income, living, reserve, living_target, reserve_target, planned_spending=0):
    """Proposal: essential living, necessary reserve, planned optional spending, investment.

    ``planned_spending`` is a budget line, not a fourth logical pool. If confirmed,
    its cash is attributed to the living pool with a distinct budget record.
    Targets and spendable income are supplied artificial inputs, not policy values.
    """
    for value in (income, living, reserve, living_target, reserve_target, planned_spending):
        money(value)
    living_add = min(income, max(0, living_target-living))
    reserve_add = min(income-living_add, max(0, reserve_target-reserve))
    planned_add = min(income-living_add-reserve_add, planned_spending)
    return dict(living=living_add, reserve=reserve_add, planned_spending=planned_add,
                investment=income-living_add-reserve_add-planned_add)


def release_review(balance, target):
    money(balance)
    money(target)
    return dict(status='pending_decision', reviewable_surplus=max(0, balance-target), executed=0)


def emergency(expense, living_available, reserve_available, investment_available, *, assessed=False):
    for value in (expense, living_available, reserve_available, investment_available):
        money(value)
    gap = max(0, expense-living_available-reserve_available)
    return dict(status='pending_execution_details' if assessed else 'pending_assessment',
                gap=gap, investment_shortfall=max(0, gap-investment_available), executed=0)
