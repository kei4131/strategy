"""Locked synthetic scenarios for preregistered research A."""
from dataclasses import dataclass, replace
import random

from .state import Cash, Position, State, Target

SIZES = (500, 1000, 1500, 3000, 7500, 20000, 50000, 100000)
SEED = 63501
N_RANDOM = 120
A = Target((("red", ".5"), ("short", ".5")))
B3 = Target((("red", ".4"), ("growth", ".1"), ("short", ".5")))
B4 = Target((("red", ".4"), ("growth", ".1"), ("short", ".2"), ("mid", ".3")))
CASH = Target((("red", ".4"), ("short", ".4")), ".2")


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    target: Target
    state: State
    budget: object = None
    fault: str = ""


def case(id_, title, target, amounts, *, old=0, received=0, strategic=0, locked=0,
         receivable=0, pending=0, budget=None, fault=""):
    prices = (2, 1, 4, 5, 1)
    pos = tuple(Position(name, f"{v}/{price}", price)
                for (name, _), v, price in zip(target.weights, amounts, prices[:len(amounts)], strict=True))
    items = (("old", old), ("received", received), ("strategic", strategic),
             ("locked", locked), ("receivable", receivable), ("pending", pending))
    cash = tuple(Cash(kind, kind, value) for kind, value in items if value)
    return Case(id_, title, target, State(pos, cash), budget, fault)


def definitions():
    stages = [
        case("S01","500 持仓合规，新增10%",A,(250,250),received=50),
        case("S02","1000 轻度偏离，新增5%",A,(550,450),received=50),
        case("S03","1500 明显超配，固定新增100",A,(1000,500),received=100),
        case("S04","3000 零债券资产，固定新增500",A,(3000,0),received=500),
        case("S05","7500 两个袖套低配，新增10%",B3,(4500,0,3000),received=750),
        case("S06","20000 极端集中，新增1%",B3,(19000,500,500),received=200),
        case("S07","50000 新增25%且预算受限",B4,(22200,3600,9600,8400),old=6200,received=12500,budget=10000),
        case("S08","100000 仅用历史闲置现金",B4,(40000,10000,15000,30000),old=5000),
    ]
    edges = [
        case("E01","差1元达到精确目标",A,(700,300),received=399),
        case("E02","临界额刚好恢复",A,(700,300),received=400),
        case("E03","超过临界额仍可恢复",A,(700,300),received=500),
        case("E04","同一状态三种误差的解不同",B3,(490,80,430),received=100),
        case("E05","三个低配缺口相同",B4,(490,60,170,280),received=100),
        case("E06","仅旧现金可分配",A,(600,250),old=150),
        case("E07","无可用现金而偏配",A,(900,100)),
        case("E08","零经济价值初始化",A,(0,0)),
        case("E09","到账现金初始化",A,(0,0),received=300),
        case("E10","零权重但既有持仓",Target((*A.weights,("legacy",0))),(450,450,100),received=100),
        case("E11","战略现金是目标袖套",CASH,(440,400),strategic=80,received=80),
        case("E12","区分到账、未到账、锁定和应收",A,(500,400),old=30,received=70,
             locked=30,receivable=20,pending=120),
        case("E13","已到账但仅部分获维护授权",A,(630,320),old=50,received=100,budget=45),
        case("E14","注入M4求解失败，新旧现金都已确认",A,(60,40),old=20,received=70,fault="solver"),
        case("E15","预算为零仍保有确认的旧、新现金",A,(600,300),old=100,received=100,budget=0),
    ]
    valid = edges[-2]
    bad = [
        replace(valid,id="F01",title="目标和非100%",target=Target((("red",".5"),("short",".4"))),fault=""),
        replace(valid,id="F02",title="负权重",target=Target((("red","-.1"),("short","1.1"))),fault=""),
        replace(valid,id="F03",title="零报价",state=replace(valid.state,positions=(replace(valid.state.positions[0],mark=0),valid.state.positions[1])),fault=""),
        replace(valid,id="F04",title="重复到账事件",state=replace(valid.state,cash=valid.state.cash+(valid.state.cash[-1],)),fault=""),
        replace(valid,id="F05",title="到账金额未核实",state=replace(valid.state,cash=(valid.state.cash[0],replace(valid.state.cash[1],verified=False))),fault=""),
        replace(valid,id="F06",title="预算大于确认可用现金",budget=91,fault=""),
        replace(valid,id="F07",title="缺少估值",state=replace(valid.state,positions=(replace(valid.state.positions[0],mark=None),valid.state.positions[1])),fault=""),
    ]
    return stages+edges+bad


def synthetic():
    rng = random.Random(SEED)
    for i in range(N_RANDOM):
        target = (A,B3,B4,CASH)[i%4]
        amounts = tuple(rng.randrange(0,2400) for _ in target.weights)
        old, new = rng.randrange(0,300), rng.randrange(0,1000)
        yield case(f"R{i+1:03d}", "固定种子性质与独立复核", target, amounts, old=old, received=new,
                   strategic=rng.randrange(0,500) if target is CASH else 0,
                   locked=rng.randrange(0,100) if i%7==0 else 0,
                   receivable=rng.randrange(0,150) if i%11==0 else 0,
                   pending=rng.randrange(0,200) if i%3==0 else 0,
                   budget=rng.randrange(old+new+1) if i%5==0 else None)
