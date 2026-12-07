"""Immutable research input and accounting basis for an ideal maintenance plan."""
from dataclasses import dataclass
from fractions import Fraction

Q = Fraction
STRATEGIC = "@strategic"
IDLE = "@outside_target"
RECOGNIZED = ("old", "received", "strategic", "locked", "receivable")
CASH_KINDS = (*RECOGNIZED, "pending")


class InvalidInput(ValueError):
    """Do not recognize unverified input or calculate balances from it."""


def number(value, label):
    if isinstance(value, bool):
        raise InvalidInput(f"{label}: Boolean amount")
    try:
        result = Q(str(value))
    except (ValueError, ZeroDivisionError, TypeError) as error:
        raise InvalidInput(f"{label}: missing or invalid amount") from error
    if result < 0:
        raise InvalidInput(f"{label}: negative amount")
    return result


@dataclass(frozen=True)
class Position:
    asset: str
    units: object
    mark: object


@dataclass(frozen=True)
class Cash:
    event_id: str
    kind: str
    amount: object
    verified: bool = True


@dataclass(frozen=True)
class State:
    positions: tuple[Position, ...]
    cash: tuple[Cash, ...] = ()


@dataclass(frozen=True)
class Target:
    weights: tuple[tuple[str, object], ...]
    strategic: object = 0


@dataclass(frozen=True)
class Basis:
    assets: tuple[str, ...]
    units: tuple[Q, ...]
    marks: tuple[Q, ...]
    values: tuple[Q, ...]
    weights: tuple[Q, ...]
    strategic: Q
    old: Q
    received: Q
    locked: Q
    receivable: Q
    pending: Q
    budget: Q

    @property
    def free(self):
        return self.old + self.received

    @property
    def restricted(self):
        return self.locked + self.receivable

    @property
    def total(self):
        return sum(self.values) + self.strategic + self.free + self.restricted

    @property
    def targetable(self):
        return (*self.values, self.strategic)


def read(state, target, proposed_budget=None):
    if not isinstance(state, State) or not isinstance(target, Target):
        raise InvalidInput("Use immutable State and Target objects")
    if (not isinstance(state.positions, tuple) or not isinstance(state.cash, tuple)
            or not all(isinstance(p, Position) for p in state.positions)
            or not all(isinstance(c, Cash) for c in state.cash)):
        raise InvalidInput("State requires immutable position and cash tuples")
    if not isinstance(target.weights, tuple) or any(not isinstance(row, tuple) or len(row) != 2 for row in target.weights):
        raise InvalidInput("Target requires immutable (asset, weight) tuples")
    ids = [p.asset for p in state.positions]
    if any(not isinstance(a, str) or not a.strip() or a.startswith("@") for a in ids) or len(ids) != len(set(ids)):
        raise InvalidInput("Invalid or duplicated asset code")
    codes = [a for a, _ in target.weights]
    if any(not isinstance(a, str) for a in codes) or set(codes) != set(ids) or len(codes) != len(ids) or not ids:
        raise InvalidInput("Target must cover the known asset universe once, including zero weights")
    weights = {a: number(w, f"weight {a}") for a, w in target.weights}
    strategic_weight = number(target.strategic, "strategic cash weight")
    if sum(weights.values()) + strategic_weight != 1:
        raise InvalidInput("Target weights must sum to exactly one")
    cash_totals = dict.fromkeys(CASH_KINDS, Q(0))
    seen = set()
    for item in state.cash:
        if not isinstance(item.event_id, str) or not item.event_id.strip() or item.event_id in seen:
            raise InvalidInput("Invalid or duplicated cash event")
        if not isinstance(item.kind, str) or item.kind not in cash_totals or item.verified is not True:
            raise InvalidInput("Unknown cash status or unverified cash event")
        cash_totals[item.kind] += number(item.amount, f"cash {item.event_id}")
        seen.add(item.event_id)
    positions = sorted(state.positions, key=lambda p: p.asset)
    assets = tuple(p.asset for p in positions)
    units = tuple(number(p.units, f"units {p.asset}") for p in positions)
    marks = tuple(number(p.mark, f"mark {p.asset}") for p in positions)
    if not all(marks):
        raise InvalidInput("Marks must be positive, including zero-unit positions")
    available = cash_totals["old"] + cash_totals["received"]
    budget = available if proposed_budget is None else number(proposed_budget, "maintenance budget")
    if budget > available:
        raise InvalidInput("Budget exceeds confirmed free cash")
    return Basis(
        assets, units, marks, tuple(u * p for u, p in zip(units, marks, strict=True)),
        tuple(weights[a] for a in assets) + (strategic_weight,), cash_totals["strategic"],
        cash_totals["old"], cash_totals["received"], cash_totals["locked"],
        cash_totals["receivable"], cash_totals["pending"], budget,
    )


def deviations(values, outside, weights, total):
    if not total:
        return None
    delta = tuple(v / total - w for v, w in zip(values, weights, strict=True)) + (outside / total,)
    return (sum(map(abs, delta)), sum(d*d for d in delta), max(map(abs, delta)))
