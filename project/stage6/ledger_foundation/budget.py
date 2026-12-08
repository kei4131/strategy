"""Independent consumption budgets backed by confirmed life-pool cash."""
from dataclasses import dataclass, field
from fractions import Fraction

from .ledger import nonnegative


@dataclass
class Budget:
    period: str
    status: str = "active"
    reserved: dict = field(default_factory=dict)


class BudgetBook:
    def __init__(self, cash):
        self.cash = {key: nonnegative(value) for key, value in cash.items()}
        self.budgets = {}
        self.payments = {}
        self.reversed_payments = set()

    def reserved(self):
        return {
            account: sum(budget.reserved.get(account, 0) for budget in self.budgets.values())
            for account in self.cash
        }

    def create(self, budget_id, account, amount, period):
        if budget_id in self.budgets:
            return "budget_conflict"
        amount = nonnegative(amount)
        if self.cash[account] - self.reserved()[account] < amount:
            return "insufficient_free"
        self.budgets[budget_id] = Budget(period=period, reserved={account: amount})
        return "ok"

    def spend(self, budget_id, account, amount, payment_id):
        budget = self.budgets[budget_id]
        amount = nonnegative(amount)
        if payment_id in self.payments:
            return "payment_conflict"
        if budget.status != "active" or budget.reserved.get(account, 0) < amount:
            return "unfunded_budget"
        budget.reserved[account] -= amount
        self.cash[account] -= amount
        self.payments[payment_id] = (budget_id, account, amount)
        return "ok"

    def defer(self, budget_id, period):
        budget = self.budgets[budget_id]
        if budget.status != "active":
            return "budget_closed"
        budget.period = period
        return "ok"

    def move(self, budget_id, source, destination, amount):
        budget = self.budgets[budget_id]
        amount = nonnegative(amount)
        if destination not in self.cash:
            return "unknown_account"
        if budget.status != "active" or budget.reserved.get(source, 0) < amount:
            return "unfunded_budget"
        if source != destination:
            budget.reserved[source] -= amount
            budget.reserved[destination] = budget.reserved.get(destination, 0) + amount
            self.cash[source] -= amount
            self.cash[destination] += amount
        return "ok"

    def close(self, budget_id, status):
        budget = self.budgets[budget_id]
        if budget.status != "active":
            return "budget_closed"
        budget.status = status
        budget.reserved.clear()
        return "ok"

    def undo_spend(self, payment_id):
        if payment_id not in self.payments or payment_id in self.reversed_payments:
            return "invalid_payment_reversal"
        budget_id, account, amount = self.payments[payment_id]
        self.reversed_payments.add(payment_id)
        self.cash[account] += amount
        budget = self.budgets[budget_id]
        if budget.status == "active":
            budget.reserved[account] = budget.reserved.get(account, 0) + amount
        return "ok"

    def check(self, initial_cash):
        reserved = self.reserved()
        if any(value < 0 or value > self.cash[account] for account, value in reserved.items()):
            raise AssertionError("budget reservations exceed cash")
        if sum(self.cash.values()) + self.net_spent() != initial_cash:
            raise AssertionError("budget action violated cash conservation")

    def net_spent(self):
        return sum(amount for key, (_, _, amount) in self.payments.items()
                   if key not in self.reversed_payments)


def budget(cash, actions):
    book = BudgetBook(cash)
    initial_cash = sum(book.cash.values(), Fraction(0))
    methods = {"create": book.create, "spend": book.spend, "defer": book.defer,
               "move": book.move, "undo_spend": book.undo_spend}
    outcomes, cash_path, reserved_path = [], [], []
    for action, *args in actions:
        if action in {"cancel", "expire"}:
            outcome = book.close(*args, "cancelled" if action == "cancel" else "expired")
        else:
            outcome = methods[action](*args)
        book.check(initial_cash)
        outcomes.append(outcome)
        cash_path.append(sum(book.cash.values()))
        reserved_path.append(sum(book.reserved().values()))
    return {
        "cash": book.cash, "reserved": book.reserved(),
        "budgets": {key: value.status for key, value in book.budgets.items()},
        "periods": {key: value.period for key, value in book.budgets.items()},
        "spent": book.net_spent(), "outcomes": outcomes,
        "cash_path": cash_path, "reserved_path": reserved_path,
    }
