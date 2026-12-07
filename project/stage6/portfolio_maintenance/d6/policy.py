"""Point-in-time policy checks shared by the historical and synthetic layers."""
from dataclasses import dataclass
from ..state import Q

ZERO = Q(0)


@dataclass(frozen=True)
class Policy:
    ordinary: Q = Q(".05")
    severe: Q = Q(".10")
    soft: Q | None = Q(".005")
    hard: Q | None = Q(".01")
    exception: bool = False
    wait: str = "capacity"
    days: int = 10
    early: bool = True
    recovery: str = "buffer"
    buffer: Q = Q(".01")
    improvement: str = "composite"
    minimum: Q = Q(".005")
    frequency: str = "weekly"
    complete_cost: Q = Q(".01")
    rate: Q = ZERO


@dataclass(frozen=True)
class Risk:
    equity: Q
    sleeve: Q
    internal: Q | None
    missing: tuple
    gap: dict
    relative: dict
    free: Q

    @property
    def score(self):
        return max(abs(self.equity), self.sleeve, self.internal or ZERO)

    def severity(self, policy):
        if self.score > policy.severe:
            return "severe"
        if self.score > policy.ordinary:
            return "ordinary"
        return "normal"


def assess(values, weights, total, free=ZERO, *, equity=frozenset(("D", "G"))):
    if total <= 0 or values.keys() != weights.keys() or any(v < 0 for v in values.values()):
        return None
    gap = {a: v/total-weights[a] for a, v in values.items()}
    equity_value = sum((values[a] for a in values if a in equity), ZERO)
    equity_target = sum((w for a, w in weights.items() if a in equity), ZERO)
    internal = max(abs(values[a]/equity_value-weights[a]/equity_target)
                   for a in values if a in equity) if equity_value and equity_target else None
    return Risk(equity_value/total-equity_target, max(map(abs, gap.values())),
                internal, tuple(a for a, w in weights.items() if w > 0 and not values[a]),
                gap, {a: g/weights[a] for a,g in gap.items() if weights[a]}, free/total)


def sufficient(before, after, l1_delta, baseline_l1, policy):
    if l1_delta <= 0:
        return False
    if policy.improvement == "positive":
        return True
    if policy.improvement == "absolute":
        return l1_delta >= policy.minimum
    if policy.improvement == "relative":
        return l1_delta >= baseline_l1 * Q(".20")
    if policy.improvement == "boundary":
        return after.score <= policy.ordinary
    return (l1_delta >= policy.minimum and after.score < before.score
            and abs(after.equity) <= max(abs(before.equity),policy.ordinary)
            and (after.internal or ZERO) <= max(before.internal or ZERO,policy.ordinary)
            and all(abs(g) <= max(abs(before.gap[a]),policy.ordinary) for a,g in after.gap.items())
            and set(after.missing) <= set(before.missing))


def ticket_allowed(gross, direct, risk, improvement_ok, policy):
    if gross <= 0:
        return "invalid_amount"
    ratio = direct/gross
    if policy.hard is not None and ratio > policy.hard:
        return "above_hard_limit"
    if policy.soft is None or ratio <= policy.soft:
        return "ordinary"
    if policy.exception and risk.severity(policy) != "normal" and improvement_ok:
        return "authorized_exception"
    return "accumulate"


def wait_action(policy, risk, elapsed, feasible, forecast_present):
    if risk.severity(policy) == "normal":
        return "in_range"
    if risk.severity(policy) == "severe":
        return "severe_review"
    if elapsed >= policy.days or policy.wait == "none":
        return "expired_review"
    if policy.wait == "fixed":
        return "wait"
    if feasible or (not policy.early and elapsed > 0 and forecast_present):
        return "wait"
    return "capacity_insufficient"


@dataclass(frozen=True)
class Costs:
    actual: Q = ZERO
    gross: Q = ZERO
    anchor: Q | None = None

    def allowed(self, extra, turnover, cap):
        denominator = self.gross+turnover
        if self.anchor is not None:
            denominator = min(self.anchor,denominator)
        return denominator > 0 and self.actual+extra <= cap*denominator

    def record(self, cost, gross):
        return Costs(self.actual+cost,self.gross+gross,self.anchor)


def recovery_fraction(risk, policy):
    if policy.recovery == "full":
        return Q(1)
    if policy.recovery == "partial":
        return Q(".65")
    band = policy.ordinary/2 if policy.recovery=="middle" else policy.ordinary-policy.buffer
    return max(ZERO,1-max(ZERO,band)/risk.score) if risk.score else ZERO
