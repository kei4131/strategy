"""Registered configurations and price-independent paired cash-flow schedules."""
from dataclasses import dataclass
from datetime import date
import random

from .market import CUTOFF, Market, synthetic


SEED = 63501
METHODS = ("L0","L1","L2","L3","L4_L1","L4_L2","L5")
SCALES = (500,1000,1500,3000,7500,20000,50000,100000)
PROXY = (".5","0",".5","0")
CASH = (".5","0","0",".5")
GROWTH = (".4",".1",".5","0")
SCHEDULES = ("none","monthly100","monthly5pct","irregular","pause12","once500")


@dataclass(frozen=True)
class Case:
    id: str
    config: str
    market: Market
    weights: tuple[str, ...]
    initial: float
    flow: str
    initial_weights: tuple[str, ...] | None = None
    locked: float = 0.
    receivable: float = 0.
    pending: float = 0.
    history_net: float | None = None
    historic_high: float | None = None


def plan_flows(case):
    opening = case.market.points[0].day
    first = {}
    for dt in case.market.calendar:
        first.setdefault((dt.year,dt.month),dt)
    candidates = [d for d in first.values() if d > opening]
    rng = random.Random(SEED)
    flows = {}
    for i, dt in enumerate(candidates):
        amount = 0.
        if case.flow == "monthly100":
            amount = 100.
        elif case.flow == "monthly5pct":
            amount = case.initial*.05
        elif case.flow == "irregular":
            amount = rng.choice((0.,0.,50.,100.,200.,500.))
        elif case.flow == "pause12":
            amount = 0. if 24 <= i < 36 else 100.
        elif case.flow == "once500":
            amount = 500. if i == 11 else 0.
        if amount:
            flows[dt] = amount
    fixed = {"synthetic_support": {1:150.,5:200.,8:200.},
             "synthetic_out": {1:150.,3:-40.,4:-200.},
             "synthetic_timing": {1:100.}}
    if case.flow in fixed:
        return {case.market.calendar[i]: x for i,x in fixed[case.flow].items()}
    return flows


def registered(markets):
    main, theory = (markets[k] for k in ("etf_main","theory_main"))
    for flow in SCHEDULES:
        yield Case("H-main-"+flow,"H_PROXY",main,PROXY,3000,flow)
    for capital in SCALES:
        if capital != 3000:
            yield Case(f"H-fixed-{capital}","H_PROXY",main,PROXY,capital,"monthly100")
    for capital in (500,100000):
        yield Case(f"H-scaled-{capital}","H_PROXY",main,PROXY,capital,"monthly5pct")
    for config, name, weights in (("cash","H_CASH",CASH),("growth","H_GROWTH",GROWTH)):
        yield Case("H-"+config,name,main,weights,3000,"monthly100")
    yield Case("H-initial-70-30","H_PROXY",main,PROXY,3000,"monthly100",(".7","0",".3","0"))
    for start, end in ((2019,2020),(2021,2023),(2024,2026)):
        sliced = main.window(date(start,1,1),min(CUTOFF,date(end,12,31)))
        yield Case(f"H-block-{start}-{end}","H_PROXY",sliced,PROXY,3000,"monthly100")
    yield Case("T-full","T_PROXY",theory,PROXY,3000,"monthly100")
    yield Case("T-start2021","T_PROXY",theory.window(date(2021,1,1),CUTOFF),PROXY,3000,"monthly100")
    flat = synthetic("synthetic_flat", [(0.,0.,0.)]*10)
    cycle = synthetic("synthetic_cycle", [(.12,.16,0.)]*4+[(-.10,-.14,-.02)]*6)
    delay = synthetic("synthetic_blocked", [(0.,0.,0.)]*10, blocked=(2,))
    yield Case("S-flat","S_FIXED",flat,PROXY,1000,"synthetic_support")
    yield Case("S-concentrated","S_BIAS",cycle,PROXY,1000,"synthetic_support",(".7","0",".3","0"))
    yield Case("S-exit","S_EXIT",flat,PROXY,1000,"synthetic_out",history_net=920,historic_high=1000)
    yield Case("S-strategic","S_CASH",cycle,CASH,1000,"synthetic_support",
               locked=50,receivable=25,pending=100)
    yield Case("S-delayed","S_TIMING",delay,PROXY,1000,"synthetic_timing")
