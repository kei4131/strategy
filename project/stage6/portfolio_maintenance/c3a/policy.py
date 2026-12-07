"""Separable risk triggers and testable limited-wait hypotheses."""
from dataclasses import dataclass

from ..state import Q
from .funding import ZERO


@dataclass(frozen=True)
class Watch:
    equity_signed: Q
    sleeve: Q
    internal: Q

    def triggers(self, band):
        return tuple(k for k,gap in (("equity",abs(self.equity_signed)),
                    ("sleeve",self.sleeve),("internal",self.internal)) if gap>band)


def monitor(values,weights,total):
    eq=sum((v for a,v in values.items() if a in ("D","G")),ZERO)
    target=sum((w for a,w in weights.items() if a in ("D","G")),ZERO)
    sleeve=max(abs(v/total-weights[a]) for a,v in values.items())
    internal=max((abs(values.get(a,ZERO)/eq-weights.get(a,ZERO)/target)
                  for a in ("D","G")),default=ZERO) if eq and target else ZERO
    return Watch(eq/total-target,sleeve,internal)


def extra_needed(values,weights,total,band=ZERO):
    """Necessary continuous cash lower bound under buy-only, fixed marks."""
    if any(not weights[a] and v and not band for a,v in values.items()):
        return None
    need=ZERO
    for a,v in values.items():
        upper=min(Q(1),weights[a]+band)
        lower=max(ZERO,weights[a]-band)
        if upper:
            need=max(need,v/upper-total)
        if lower<1:
            need=max(need,(lower*total-v)/(1-lower))
    eq=sum((values.get(a,ZERO) for a in ("D","G")),ZERO)
    target=sum((weights.get(a,ZERO) for a in ("D","G")),ZERO)
    if target+band:
        need=max(need,eq/min(Q(1),target+band)-total)
    if target-band<1:
        need=max(need,(max(ZERO,target-band)*total-eq)/(1-max(ZERO,target-band)))
    return need


def timing(mode, risk, current, predicted, need, executable_now, executable_later, elapsed):
    if risk.triggers(Q(".10")):
        return "severe_candidate"
    if not risk.triggers(Q(".05")):
        return "within_boundary"
    if executable_now:
        return "buy_now"
    if elapsed>=5:
        return "expired_candidate"
    if mode=="F":
        return "fixed_wait"
    if predicted<=0:
        return "no_known_cash_candidate"
    if need is None or predicted<need or not executable_later:
        return "insufficient_forecast_candidate"
    return "capacity_wait"
