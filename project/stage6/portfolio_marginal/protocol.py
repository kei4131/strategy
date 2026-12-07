"""B2 preregistration. This module reads no market data."""
from dataclasses import dataclass

BASE = "127e9923cf2d630d18e78116728201ec7b1f4165"
CUTOFF = "2026-12-04"
CAPITAL = 100000.
FEES = (3, 2)
ANNUAL_FACTOR = {"daily": 252, "weekly": 52}
MAIN_START, MAIN_END = "2019-01-02", "2026-12-03"
ETF_START = "2019-01-18"
ETF_COMMON = "2021-10-25"
GOLD_BLOCKS = (
    ("2019-01-02", "2020-12-31"), ("2021-01-01", "2023-12-31"), ("2024-01-01", MAIN_END),
)
ASSETS = ("D", "G", "W", "B", "C", "A")
EQUITY = dict(zip(
    (f"E{i:02d}" for i in range(1, 13)),
    ((1,0,0),(0,1,0),(0,0,1),(.75,.25,0),(.5,.5,0),(.25,.75,0),
     (.75,0,.25),(.5,0,.5),(0,.5,.5),(.5,.25,.25),(.375,.375,.25),(.25,.5,.25)), strict=True))
Q = {"Q1":"E01","Q2":"E05","Q3":"E03","Q4":"E10"}
L1 = {"D":"DIV_TR","G":"GROWTH_TR","W":"CN300_TR","B":"GOV_WEALTH","C":"CASH_ZERO","A":"CN_GOLD"}
L3 = {"D":"ETF_512890","G":"ETF_159915","B":"ETF_511010"}
CONDITIONAL = {"POLICY":"NAV_007364","GOLD_SPOT":"CN_GOLD","GOLD_FUND":"NAV_518880",
               "US_PRICE":"SP500","US_CNY_PRICE":"SP500_CNY"}
REUSED = {"R0":"A","S5_B":"B","R2":"C","S5_D":"D","R4":"E"}
PAUSED = {
    "F2_ETF_510300":"行动及历史执行条件未完成核验",
    "F4_GOLD_ETF_EXEC":"黄金工具行动及执行条件不完整",
    "F5_F6_OVERSEAS_EXEC_AND_RANK":"无海外日频全收益及点时披露，暂停正式组合和工具执行",
    "F5_STRICT_SYNC":"双边估值、发布和历史可得时点未充分核验",
    "ETF_M2":"ETF 层保留 5.4.2 无外层调拨逐笔口径，年度场内调拨不补做",
    "L2_POLICY_TOOL":"场外披露和执行证据不足，保留条件净值及核验年度",
}
REPLAY_IDS = {"R0":(0,.5,0,.5),"R1":(0,.25,.25,.5),"R2":(.25,.25,0,.5),
              "R3":(.25,.125,.125,.5),"R4":(.5,0,0,.5),
              "S5_B":(.125,.375,0,.5),"S5_D":(.375,.125,0,.5)}
for rid in ("R2","R3","R4"):
    rot, dividend, growth, bond = REPLAY_IDS[rid]
    for label, d in (("D75",.75),("G75",.25),("EQ",.5)):
        REPLAY_IDS[f"{rid}_{label}"] = (0, dividend + rot*d, growth + rot*(1-d), bond)


@dataclass(frozen=True)
class Trial:
    id: str
    family: str
    panel: str
    mechanism: str
    weights: tuple


def weights(equity, equity_size=1., bond=0., cash=0., gold=0.):
    return tuple(round(x * equity_size, 10) for x in EQUITY[equity]) + (bond, cash, gold)


def design():
    trials, pairs = [], []
    for mode in ("M1","M2"):
        def add(id_, family, panel, w):
            trials.append(Trial(f"{id_}_{mode}", family, panel, mode, w))
        def pair(candidate, base, cause):
            pairs.append((f"{candidate}_{mode}",f"{base}_{mode}",cause))
        for id_ in EQUITY:
            add(id_, "style", "domestic", weights(id_))
        for candidate, base, cause in [
            ("E04","E01","growth_for_dividend_25"),("E07","E01","broad_for_dividend_25"),
            ("E10","E04","broad_for_dividend_25"),("E10","E05","broad_for_growth_25"),
            ("E11","E05","broad_for_proportional_equity_25"),("E12","E06","broad_for_growth_25"),
        ]:
            pair(candidate, base, cause)
        for q, e in Q.items():
            add(q+"_EQ100","bond","domestic",weights(e))
            for n in (25,50,75):
                x=n/100
                add(f"{q}_B{n}","bond","domestic",weights(e,1-x,bond=x))
                add(f"{q}_C{n}","bond","domestic",weights(e,1-x,cash=x))
                pair(f"{q}_B{n}",f"{q}_C{n}","bond_for_cash_same_equity")
                pair(f"{q}_B{n}",q+"_EQ100","bond_for_equity")
                pair(f"{q}_C{n}",q+"_EQ100","cash_for_equity")
            if q!="Q1":
                pair(f"{q}_B50","Q1_B50","equity_structure_same_bond_share")
        add("B100","bond","domestic",(0,0,0,1,0,0))
        add("C100","bond","domestic",(0,0,0,0,1,0))
        for panel in ("gold_label","gold_week"):
            for gq,e in (("GQ1","E01"),("GQ2","E10")):
                stem=f"{panel}_{gq}"
                add(stem+"_BASE","gold",panel,weights(e,.5,bond=.5))
                for n in (5,10,20):
                    x=n/100
                    for sub, eq, bond in (("B",.5,.5-x),("E",.5-x,.5),("P",.5-x/2,.5-x/2)):
                        ids=f"{stem}_{sub}{n}"
                        add(ids+"_AU","gold",panel,weights(e,eq,bond=bond,gold=x))
                        add(ids+"_C","gold",panel,weights(e,eq,bond=bond,cash=x))
                        pair(ids+"_AU",stem+"_BASE","gold_replacement_"+sub)
                        pair(ids+"_AU",ids+"_C","gold_for_cash_same_other_weights")
                        pair(ids+"_C",stem+"_BASE","cash_replacement_"+sub)
    for id_,w in (("E05",weights("E05")),("E11",weights("E11")),("Q2_B50",weights("E05",.5,bond=.5))):
        trials.append(Trial(id_+"_Q","frequency_sensitivity","domestic","Q",w))
        pairs.append((id_+"_Q",id_+"_M2","quarterly_vs_annual"))
    pairs.extend((t.id,t.id[:-2]+"M1","annual_vs_drift") for t in trials if t.mechanism=="M2")
    return trials,pairs


def key(t):
    # A single asset is identical under natural drift and target maintenance.
    mode = t.mechanism if sum(w > 0 for w in t.weights) > 1 else "M1"
    return t.panel, mode, t.weights


def size():
    trials,pairs=design()
    return {"theory_paths":len({key(t) for t in trials if t.panel=="domestic"}),
            "conditional_gold_paths":len({key(t) for t in trials if t.family=="gold"}),
            "references":len(L1)-1+len(L3)*2+len(CONDITIONAL),
            "reused_full_etf_groups":len(REUSED),
            "new_full_etf_groups":len({w for name,w in REPLAY_IDS.items() if name not in REUSED}),
            "registered_pairs_before_etf":len(pairs),"paused_branches":len(PAUSED)}
