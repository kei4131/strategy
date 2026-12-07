"""Fixed representative matrices and deterministic prices."""
from dataclasses import replace
from datetime import date,timedelta

from ..c3a.market import Point
from ..c3a.trading import Fee
from ..c3b.run import WINDOWS
from .ledger import D6Case
from .policy import Policy, Q, ZERO, assess, sufficient, wait_action

DEFAULT=Policy()
PLAIN=replace(DEFAULT,soft=None,hard=None)
FEE=Fee(Q(".0003"),Q(5),Q(".0002"))
VARIANTS={
    "hold":dict(hold=True,policy=PLAIN),
    "fixed":dict(method="R1",policy=PLAIN),
    "buy":dict(policy=PLAIN),
    "cost":dict(policy=DEFAULT),
    "waiting":dict(policy=replace(PLAIN,wait="fixed",days=10),active="rebalance"),
    "full":dict(policy=replace(DEFAULT,exception=True),active="rebalance"),
    "strict":dict(policy=replace(DEFAULT,ordinary=Q(".03"),severe=Q(".075"),soft=Q(".0025"),
                                 hard=Q(".005"),exception=True,days=5),active="rebalance"),
    "loose":dict(policy=replace(DEFAULT,ordinary=Q(".075"),severe=Q(".15"),soft=Q(".01"),
                                exception=True,days=21),active="rebalance"),
}


def matrix():
    blocks=(("small",1500,10,"100",False),
            ("small3",3000,10,"100",False),
            ("paused",20000,100,"pause",False),
            ("large",100000,100,"none",False),
            ("equity3",20000,100,"irregular",True),
            ("strong",20000,100,"500",False))
    for block,capital,lot,flow,expansion in blocks:
        for name,params in VARIANTS.items():
            if block in ("equity3","strong") and name not in ("buy","cost","full"):
                continue
            yield D6Case(f"V6-{block}-{name}",capital,profile=block,lot_b=lot,flows=flow,
                         expansion=expansion,dividends=True,**params)
    for i,window in enumerate(WINDOWS,1):
        for name in ("buy","cost","full"):
            yield D6Case(f"V6-window{i}-{name}",3000,profile=f"window{i}",lot_b=10,
                         window=window,dividends=True,**VARIANTS[name])
    base=D6Case("V2-base",3000,profile="v2",lot_b=10,dividends=True,policy=PLAIN)
    yield base
    yield replace(base,id="V2-amount500",amount_wait=500)
    yield replace(base,id="V2-monthly",frequency="monthly")
    for limit in (".001",".0025",".005",".01"):
        yield replace(base,id=f"V2-single-{limit}",policy=replace(DEFAULT,soft=Q(limit),hard=Q(limit)))
    for soft,hard in ((".0025",".005"),(".005",".01"),(".0025",".01")):
        yield replace(base,id=f"V2-two-{soft}-{hard}",policy=replace(DEFAULT,soft=Q(soft),hard=Q(hard)))
    yield replace(base,id="V2-risk-exception",policy=replace(DEFAULT,exception=True))
    for floor in (0,1):
        yield replace(base,id=f"V2-floor-{floor}",fee=replace(FEE,floor=Q(floor)),policy=DEFAULT)
    yield replace(base,id="V2-interest",policy=replace(DEFAULT,rate=Q(".02")))
    base=D6Case("V4",20000,flows="pause",lot_b=100,active="rebalance",profile="v4-wait",dividends=True)
    for mode in ("fixed","capacity"):
        for days in (0,5,10,21):
            yield replace(base,id=f"V4-{mode}-{days}",policy=replace(DEFAULT,wait=mode,days=days,exception=True))
    yield replace(base,id="V4-capacity-noearly",policy=replace(DEFAULT,early=False,exception=True))
    base=replace(base,initial=100000,flows="none",profile="v4-recovery")
    for recovery in ("full","middle","partial"):
        yield replace(base,id=f"V4-{recovery}",policy=replace(DEFAULT,recovery=recovery,exception=True))
    for guard in (".0",".005",".01",".02"):
        yield replace(base,id=f"V4-buffer-{guard}",policy=replace(DEFAULT,buffer=Q(guard),exception=True))


def tape(pairs, unavailable=()):
    first=date(2001,1,4)
    return [Point(first+timedelta(days=i),{} if i in unavailable else {"D":Q(d),"B":Q(b),"G":Q(1)},
                  {"D":Q(d),"B":Q(b),"G":Q(1)},i not in unavailable)
            for i,(d,b) in enumerate(pairs)]


def synthetic():
    plateau=[(1,1)]*4+[(2,1)]*40
    base=D6Case("synthetic",2000,flows="none",active="rebalance",fee=Fee(),
                policy=replace(PLAIN,wait="none",frequency="daily",recovery="full"))
    yield replace(base,id="S-equity-up"),tape(plateau),{}, {}, {}
    yield replace(base,id="S-equity-down"),tape([(1,1)]*4+[(".5",1)]*40),{}, {}, {}
    yield replace(base,id="S-both-down"),tape([(1,1)]*4+[(".6",".55")]*40),{}, {}, {}
    yield replace(base,id="S-bond-jump"),tape([(1,1)]*4+[(2,1)]*4+[(2,"1.4")]*36),{}, {}, {}
    yield replace(base,id="S-high-cost",fee=Fee(floor=Q(40))),tape(plateau),{}, {}, {}
    yield replace(base,id="S-paused-cash"),tape(plateau),{}, {7:Q(700)}, {}
    yield replace(base,id="S-unreachable",lot_b=1000),tape([(1,30)]*4+[(2,30)]*40),{}, {}, {}
    yield replace(base,id="S-denied",active="denied"),tape(plateau),{}, {}, {}
    yield replace(base,id="S-unknown"),tape(plateau),{}, {}, {5:"unknown"}
    yield replace(base,id="S-settle-denied",release_permission=False,lag=6),tape(plateau),{}, {}, {}
    yield replace(base,id="S-halting",lag=5),tape(plateau,range(6,10)),{}, {}, {}
    ordinary=[(1,1)]*4+[("1.4",1)]*40
    c=replace(base,policy=replace(base.policy,wait="capacity",days=10))
    yield replace(c,id="S-affordable-arrival"),tape(ordinary),{7:Q(500)},{7:Q(500)},{}
    yield replace(c,id="S-insufficient-flow"),tape(ordinary),{7:Q(50)},{7:Q(50)},{}
    yield replace(c,id="S-cancelled-flow"),tape(ordinary),{},{7:Q(500)},{}
    yield replace(c,id="S-market-recovers"),tape(ordinary[:6]+[(1,1)]*38),{},{7:Q(500)},{}
    yield replace(c,id="S-escalates"),tape(ordinary[:6]+[(2,1)]*38),{},{7:Q(500)},{}


def synthetic_diagnostics():
    weights={"G":Q(".05"),"D":Q(".40"),"B":Q(".35"),"F":Q(".20")}
    for w in (".05",".10",".20",".40",".50"):
        pair={"G":Q(w),"B":1-Q(w)}
        risk=assess({"G":(Q(w)+Q(".01"))*1000,"B":(1-Q(w)-Q(".01"))*1000},pair,Q(1000))
        yield dict(module="V3",scenario=f"target_{w}",absolute=risk.gap["G"],relative=risk.relative["G"],
                   absolute_trigger=abs(risk.gap["G"])>Q(".02"),relative_trigger=abs(risk.relative["G"])>Q(".15"),
                   mixed_trigger=abs(risk.relative["G"])>Q(".15") and abs(risk.gap["G"])>Q(".02"))
    for prices in ({"G":65,"D":386,"B":360,"F":170},{"G":0,"D":0,"B":550,"F":230}):
        a=assess(prices,weights,Q(1000),1000-sum(prices.values()))
        yield dict(module="V6",scenario=f"four_sleeves_{prices['G']}",absolute=a.sleeve,relative=max(map(abs,a.relative.values())),
                   equity=a.equity,internal=a.internal,missing=str(a.missing),free=a.free)
    b=assess({"D":Q(64),"B":Q(36)},{"D":Q(".50"),"B":Q(".50")},Q(100))
    for name in ("positive","absolute","relative","boundary","composite"):
        for e in (Q(".138"),Q(".10"),Q(".049")):
            a=assess({"D":50+100*e,"B":50-100*e},{"D":Q(".50"),"B":Q(".50")},Q(100))
            yield dict(module="V4",scenario=f"improvement_{name}_{e}",accepted=sufficient(
                       b,a,2*(b.sleeve-a.sleeve),2*b.sleeve,replace(DEFAULT,improvement=name)))
    for mode in ("none","fixed","capacity"):
        p=replace(DEFAULT,wait=mode)
        for days in (0,5,10,21):
            for scenario,gap,cash in (("ordinary_ready",Q(".07"),True),("ordinary_short",Q(".07"),False),
                                      ("severe",Q(".11"),True),("market_recovered",Q(".01"),False)):
                r=assess({"D":50+100*gap,"B":50-100*gap},{"D":Q(".5"),"B":Q(".5")},Q(100))
                yield dict(module="V4",scenario=scenario,mode=mode,days=days,state=wait_action(p,r,days,cash,cash))
