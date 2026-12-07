"""Research-only continuous allocations. No orders or ledger mutation."""
from dataclasses import dataclass
from itertools import groupby

from .state import Basis, InvalidInput, Q, State, deviations, read

METHODS = ("M0", "M1", "M2", "M3", "M4_L1", "M4_L2", "M4_Linf", "M5")
M4 = METHODS[4:7]
ZERO = Q(0)


class SolverFailure(RuntimeError):
    """A controlled mathematical-plan failure with an otherwise valid state."""


@dataclass(frozen=True)
class Projection:
    deltas: tuple[Q, ...]
    after: tuple[Q, ...]
    free: Q
    used_old: Q
    used_received: Q
    buy: Q
    sell: Q
    transfer: Q
    residual: Q

    @property
    def orders(self):
        return sum(d != 0 for d in self.deltas[:-1])


@dataclass(frozen=True)
class Plan:
    method: str
    status: str
    reason: str
    original: State
    basis: Basis | None = None
    projection: Projection | None = None

    @property
    def metrics(self):
        if self.basis is None or self.projection is None:
            return None
        b, p = self.basis, self.projection
        return deviations(p.after, p.free + b.restricted, b.weights, b.total)


def gap_vectors(b):
    target_money = (w * b.total for w in b.weights)
    signed = tuple(w - v for v, w in zip(b.targetable, target_money, strict=True))
    return signed, tuple(max(g, ZERO) for g in signed)


def exact_buy_only(b):
    signed, _ = gap_vectors(b)
    return bool(b.total and not b.restricted and b.budget == b.free and min(signed) >= 0)


def minimum_new(b):
    """Additional confirmed cash given current state, all confirmed cash authorized and unchanged target."""
    if b.restricted or any(v and not w for v, w in zip(b.targetable, b.weights, strict=True)):
        return None
    threshold = max(v/w for v, w in zip(b.targetable, b.weights, strict=True) if w)
    required = max(ZERO, threshold-b.total)
    # If the existing budget is smaller than available, a positive amount
    # could work only when the caller also expands authority to the full pool.
    return required


def proportional(deficits, budget):
    amount = sum(deficits)
    if not amount:
        return (ZERO,) * len(deficits)
    ratio = min(budget, amount) / amount
    return tuple(g * ratio for g in deficits)


def low_first(deficits, budget):
    result = [ZERO] * len(deficits)
    remaining = budget
    ranked = sorted(range(len(deficits)), key=lambda i: -deficits[i])
    for gap, group in groupby(ranked, key=lambda i: deficits[i]):
        ids = tuple(group)
        if gap == 0 or remaining == 0:
            break
        each = min(gap, remaining / len(ids))
        for i in ids:
            result[i] = each
        remaining -= each * len(ids)
    return tuple(result)


def waterline(deficits, amount):
    """Residual gap that gives a specified sum of one-sided gap reductions."""
    ranked = sorted((g for g in deficits if g), reverse=True)
    prefix = ZERO
    for k, g in enumerate(ranked, 1):
        prefix += g
        level = (prefix - amount) / k
        following = ranked[k] if k < len(ranked) else ZERO
        if level >= following:
            return level
    if amount == 0:
        return ZERO
    raise SolverFailure("No residual waterline for positive budget")


def optimize(b, method):
    signed, holes = gap_vectors(b)
    spend = min(b.budget, sum(holes))
    if method == "M4_L1":
        return proportional(holes, spend)
    theta = waterline(holes, spend)
    if method == "M4_L2":
        return tuple(max(ZERO, g - theta) for g in holes)
    if method != "M4_Linf":
        raise SolverFailure("Unknown objective")
    ceiling = max(-min(signed), b.free + b.restricted - spend, theta)
    needed = tuple(max(ZERO, g-ceiling) for g in holes)
    remainder = proportional(tuple(g-n for g, n in zip(holes, needed, strict=True)), spend-sum(needed))
    return tuple(n+r for n, r in zip(needed, remainder, strict=True))


def candidate(b, method, optimizer):
    if method == "M0":
        return (ZERO,) * len(b.weights)
    if method == "M1":
        return tuple(b.budget * w for w in b.weights)
    if method in M4:
        return optimizer(b, method)
    if method == "M5":
        controlled = b.total - b.restricted - (b.free - b.budget)
        return tuple(controlled * w - v for v, w in zip(b.targetable, b.weights, strict=True))
    _, holes = gap_vectors(b)
    if method == "M2":
        return low_first(holes, b.budget)
    return proportional(holes, b.budget)


def project(b, delta, permits_sales):
    try:
        delta = tuple(Q(str(x)) for x in delta)
    except (ValueError, TypeError, ZeroDivisionError) as error:
        raise SolverFailure("Plan amounts are not finite rational numbers") from error
    if len(delta) != len(b.weights) or (not permits_sales and min(delta) < 0):
        raise SolverFailure("Allocation violates size or buy-only constraint")
    final = tuple(x + d for x, d in zip(b.targetable, delta, strict=True))
    spent = sum(delta)
    if spent > b.budget or min(final) < 0:
        raise SolverFailure("Allocation violates maintenance budget or holdings constraint")
    available = b.free - spent
    external = max(ZERO, spent)
    new_used = min(b.received, external)
    old_used = external - new_used
    sale = sum(-x for x in delta[:-1] if x < 0)
    purchase = sum(x for x in delta[:-1] if x > 0)
    residual = sum(final) + available + b.restricted - b.total
    if residual or available < 0 or old_used > b.old:
        raise SolverFailure("Cash or economic value failed to reconcile")
    return Projection(delta, final, available, old_used, new_used, purchase, sale, delta[-1], residual)


def make_plan(state, target, method, budget=None, *, optimizer=optimize):
    """Retain raw input on validation errors, confirmed cash on solver failures."""
    try:
        b = read(state, target, budget)
    except InvalidInput as error:
        return Plan(method, "invalid_input", str(error), state)
    zero = (ZERO,) * len(b.weights)
    if method not in METHODS:
        return Plan(method, "invalid_method", "Unknown method", state, b, project(b, zero, False))
    if not b.budget and method not in ("M0", "M5"):
        return Plan(method, "no_budget", "No authorized free cash", state, b, project(b, zero, False))
    try:
        result = project(b, candidate(b, method, optimizer), method == "M5")
    except (ArithmeticError, RuntimeError, ValueError) as error:
        return Plan(method, "failed_retained", str(error), state, b, project(b, zero, False))
    status = "planned" if any(result.deltas) else "no_trade"
    return Plan(method, status, "", state, b, result)
