"""Preregistered policy matrix and independent synthetic stress paths."""
from dataclasses import dataclass, replace

from ..c1.market import synthetic
from ..c1.protocol import Case, PROXY, registered


@dataclass(frozen=True)
class Rule:
    name: str
    clock: str = "flow"
    mode: str = "inflow"
    info: str = "I"
    allocation: str = "L2"
    rb: str = "RB1"
    metric: str = "equity"
    band: float = .05
    streak: int = 1
    duration: int = 0
    hysteresis: float = 1.
    partial: float = .5
    wait: int = 0
    severe: float = 0.
    merge: str = "retain"
    age: int = 20


def calendar_key(day, clock):
    if clock == "daily":
        return day
    if clock == "weekly":
        return day.isocalendar()[:2]
    period = {"monthly":1, "quarterly":3, "semiannual":6, "annual":12}[clock]
    return day.year,(day.month-1)//period


W0 = Rule("W0")
FULL = Rule("RB1_monthly", "monthly", "threshold", "II")
PART = replace(FULL, name="RB4_50", rb="RB4", partial=.5)
MIX = replace(FULL, name="W4_20_2x", clock="daily", mode="hybrid", wait=20, severe=2.)
BUY = replace(FULL, name="RB0_monthly", mode="threshold", rb="RB0")


def main_rules():
    yield W0
    yield Rule("L0",mode="idle")
    for allocation in ("L1","L3","L4_L2"):
        yield Rule(allocation,allocation=allocation)
    for info in ("I","II"):
        yield Rule(f"{info}_buy",info=info)
        yield Rule(f"{info}_sell",mode="flow_sell",info=info)
    for clock in ("daily","weekly","monthly","quarterly","semiannual","annual"):
        yield Rule("period_"+clock,clock,"period","II")
        yield replace(FULL,name="check_"+clock,clock=clock)
    yield FULL
    yield BUY
    yield Rule("RB0_period", "monthly", "period", "II", rb="RB0")
    for band in (.01,.02,.03,.075,.10):
        yield replace(FULL,name=f"equity_{band:g}",band=band)
    for metric,band in (("l1",.06),("l1",.10),("asset",.05)):
        yield replace(FULL,name=f"{metric}_{band:g}",metric=metric,band=band)
    yield replace(FULL,name="three_points",streak=3)
    yield replace(FULL,name="five_sessions",duration=5)
    yield replace(FULL,name="hysteresis",hysteresis=.8)
    for rb in ("RB2","RB3"):
        yield replace(FULL,name=rb,rb=rb)
    for rb in ("RB2","RB3","RB4"):
        yield replace(FULL,name=f"diagnostic_2pp_{rb}",band=.02,rb=rb)
    yield PART
    for alpha in (.25,.75):
        yield replace(PART,name=f"RB4_{int(alpha*100)}",partial=alpha)
    yield Rule("W1_300_or_quarter","quarterly","accumulate","I")
    for horizon in (0,5,20,60,-1):
        yield replace(FULL,name=f"W3_{horizon}",clock="daily",mode="hybrid",wait=horizon)
    yield MIX
    yield replace(MIX,name="W4_20_1.5x",severe=1.5)


def historical(markets):
    ids = {"H-main-monthly100","H-main-none","H-main-monthly5pct","H-main-irregular","H-main-pause12",
           "H-main-once500","H-initial-70-30","H-cash","H-growth","T-full","H-fixed-500",
           "H-fixed-1500","H-fixed-7500","H-fixed-20000","H-fixed-100000"}
    for case in registered(markets):
        if case.id == "H-main-monthly100":
            yield case,tuple(main_rules())
        elif case.id in ids or case.id.startswith("H-block-"):
            yield case,(W0,FULL,PART,MIX,*(replace(FULL,name=f"W3_{n}",clock="daily",mode="hybrid",wait=n)
                                         for n in (0,20)))


def stresses():
    z = (0.,0.,0.)
    def moves(values):
        return [(x,x*.7,0.) for x in values]
    scenarios = [
        ("up", moves([.025]*20), (), {}, {}, None),
        ("down", moves([-.025]*20), (), {}, {}, None),
        ("oscillate", moves([.24]+[x for _ in range(8) for x in (-.025,.028)]), (), {}, {}, None),
        ("jump", moves([0.,.45,0.,-.1,0.]), (), {}, {}, None),
        ("revert", moves([.25,-.2,0.,0.]), (), {}, {}, None),
        ("no_flows", moves([.02]*30), (), {}, {}, None),
        ("missed_cash", moves([.26]+[0.]*24), (), {}, {3:500.}, None),
        ("obsolete_forecast", moves([.22,.32,.1]+[0.]*17), (), {4:250.}, {4:250.}, None),
        ("pending_overlap", [z]*8, (2,3,4), {1:100.,2:80.,3:50.}, {}, None),
        ("overlap", moves([.3,0.,0.]), (), {1:100.}, {}, None),
        ("repeat_boundary", moves([.28]+[.012]*12), (), {}, {}, None),
        ("infeasible_sleeves", [(0.,.45,0.)]+[z]*5, (), {}, {}, ("0","0",".5",".5")),
        ("unknown", [z]*7, (), {1:100.,3:90.}, {}, None),
    ]
    for name,returns,blocked,actual,forecasts,initial in scenarios:
        market = synthetic(name,returns,blocked=blocked)
        if name == "pending_overlap":
            # Administrative receipts are observed even when the quote is non-executable.
            market = replace(market,label="synthetic_pending_overlap")
        weight = (".4",".1",".5","0") if name == "infeasible_sleeves" else PROXY
        case = Case("S-"+name,"SYNTHETIC",market,weight,1000,"none",initial)
        rules = [W0, replace(FULL,clock="daily"),replace(FULL,name="RB2",clock="daily",rb="RB2"),
                 replace(FULL,name="RB3",clock="daily",rb="RB3"),MIX]
        if name in ("pending_overlap","overlap"):
            rules.extend((replace(W0,name="merge",merge="replace"),replace(FULL,name="daily_full",clock="daily",mode="period")))
        yield (case,rules,{market.calendar[i]:v for i,v in actual.items()},
               {market.calendar[i]:v for i,v in forecasts.items()},
               (2,) if name == "unknown" else (),
               ("growth","cash") if name == "infeasible_sleeves" else ())
