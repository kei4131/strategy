"""Preregistered representative cases. Source quotes and fee rates are frozen inputs."""
import csv
from dataclasses import dataclass, replace
import json
from pathlib import Path
import random

from .. import scenarios as a
from ..state import Cash, Position, Q, State, Target
from .contract import Authority, Tool

ROOT = Path(__file__).resolve().parents[4]
D_SOURCE = ROOT/"project/stage6/tool_selection/tools.json"
POINT_SOURCE = ROOT/"project/results_stage6/portfolio_feasibility/tool_evidence.csv"
SEED = 63511
RANDOM_CASES = 18
ENUM_CAP = 30000


@dataclass(frozen=True)
class Case:
    id: str
    parent: str
    detail: str
    state: State
    target: Target
    tools: tuple[Tool,...]
    authority: Authority
    enumerate_all: bool = False
    fault: str = ""


def source_tools():
    catalog = {x["code"]:x for x in json.loads(D_SOURCE.read_text(encoding="utf-8"))}
    with POINT_SOURCE.open(encoding="utf-8-sig",newline="") as file:
        rows = {r["code"]:r for r in csv.DictReader(file)}
    quotes = {symbol:Q(rows[symbol]["price"]) for symbol in ("512890","159915","511010")}
    return catalog,quotes


def etf(asset,code,floor,zero=False):
    return Tool(asset,code,"ETF",100,commission=Q(0 if zero else 3,10000),commission_floor=floor,
                price_deviation=Q(0 if zero else 2,10000))


def fund(asset,code,rules,minimum=1,step=".01",during_days=365,zero=False):
    row=rules[code]
    redemption=max(v[1] for v in row["redemption_steps"] if v[0]<=during_days)
    return Tool(asset,code,"fund",step,minimum,buy_fee=Q(0 if zero else row["entry_bp"],10000),
                sell_fee=Q(0 if zero else redemption,10000))


def after_prices(state,marks,tools):
    """Represent ETF holdings in whole shares, preserve the old marked total via cash."""
    securities = {t.asset for t in tools if t.channel=="ETF"}
    pos,cash,residual=[],list(state.cash),Q(0)
    for p in state.positions:
        value=Q(str(p.units))*Q(str(p.mark))
        if p.asset in securities:
            price=marks[p.asset]
            units=value//price
            residual+=value-units*price
        else:
            price,units=Q(1),value
        pos.append(Position(p.asset,units,price))
    if residual:
        cash.append(Cash("prefunded_ETF_share_remainder","old",residual))
    return State(tuple(pos),tuple(cash))


def toy(id,parent,detail,amounts,tools,budget,*,existing=None, cash=None, target=a.A,
        sell=False, immediate=False, enum=False, fault="",conditional=True, marks=None):
    use_marks = marks or {tool.asset:Q(".2") for tool in tools if tool.channel=="ETF"}
    c=a.case(parent,detail,target,amounts,received=0)
    raw=State(c.state.positions,tuple(cash) if cash is not None else (Cash("confirmed","received",budget),)
              if budget is not None else (Cash("confirmed","received",50),))
    if existing is not None:
        raw=replace(raw,positions=existing)
    return Case(id,parent,detail,after_prices(raw,use_marks,tools),target,tuple(tools),
                Authority(budget,conditional,sell,immediate),enum,fault)


def registered():
    rules,quotes=source_tools()
    code_map=dict(red="512890",growth="159915",mid="511010")
    fund_map=dict(red="007466",growth="004744",short="007364")
    groups=[]
    themes=[
        ("mix",1,None),("ETF",5,None),("fund",0,None),("mix",5,None),
        ("mix",0,None),("fund",0,None),("mix",5,10000),("mix",5,None),
    ]
    for source,(mode,commission,cap) in zip(a.definitions()[:8],themes,strict=True):
        assets={x for x,_ in source.target.weights}
        tools=[]
        for asset in sorted(assets):
            if asset in code_map and mode!="fund":
                tools.append(etf(asset,code_map[asset],commission))
            elif asset in fund_map and mode!="ETF":
                tools.append(fund(asset,fund_map[asset],rules,minimum=10 if mode=="fund" else 1))
        marks={asset:quotes[code] for asset,code in code_map.items()}
        valued=after_prices(source.state,marks,tools)
        explicit=cap if cap is not None else sum(Q(str(c.amount)) for c in source.state.cash if c.kind in ("old","received"))
        groups.append(Case(source.id,source.id,f"前序{source.title}，{mode}",valued,source.target,tuple(tools),
                           Authority(explicit,True,True,True)))

    red=etf("red","512890",5)
    first=Q("129.5249")
    for tag,b in [("below",first-Q(".0001")),("exact",first),("above",first+Q(".0001"))]:
        groups.append(toy("G-"+tag,"S01","红利整手费后边界",(250,250),(red,),b,
                          marks={"red":quotes["512890"]},enum=True))
    groups.extend([
        toy("G-fee","S01","模拟最低佣金超过预算",(250,250),(red,),Q("4.99"),
            marks={"red":quotes["512890"]},enum=True),
        toy("G-none","S01","两类均低于最低支付",(250,250),(red,fund("short","007364",rules,10)),5,
            marks={"red":quotes["512890"]},enum=True),
    ])
    derivative=(etf("growth","toy_growth",0,True),fund("short","007364",rules,20,20,zero=True))
    charge=(etf("growth","toy_growth",5),fund("short","007364",rules,20,20))
    for suffix, tools in (("Z",derivative),("F",charge)):
        groups.append(toy("E04-"+suffix,"E04","三资产缺口，20元研究步长",(490,80,430),tools,100,
                          target=a.B3,enum=True))
    groups.append(toy("E04-C","E04","改变两项缺口，检验分散是否改善平方误差",(490,40,470),
                      derivative,100,target=a.B3,enum=True))
    groups.append(toy("E-exact","E02","离散域内可精确恢复的零费用对照",(60,20),
                      (etf("red","toy_red",0,True),fund("short","007365",rules,10,10,zero=True)),
                      40,enum=True))
    cap_case=(etf("red","toy_red",1),fund("short","007364",rules,10,10))
    groups.append(toy("V-dual","E02","双工具小额完全枚举，留下费用后的权重变化",(72,28),cap_case,55,enum=True))
    tri=Target((("red",".4"),("growth",".1"),("short",".3")), ".2")
    tri_tools=(etf("red","toy_red",1),fund("short","007364",rules,10,10),etf("growth","toy_g",0))
    groups.append(toy("V-three","E11","小预算含战略转移的完全枚举",(28,9,13),tri_tools,8,
                      target=tri,enum=True))
    g=(etf("red","toy_red",1),fund("short","007364",rules,10,10))
    groups.extend([
        toy("E-zero","E07","明确授权零预算",(60,40),g,0,enum=True),
        toy("E-auth","E15","无预算授权但有已到账资金",(60,40),g,None),
        toy("E-pending","E12","未到账现金不能使用",(70,30),g,0,cash=(Cash("p","pending",70),)),
        toy("E-locked","E12","锁定、应收及已到账分离",(70,30),g,15,cash=(
            Cash("l","locked",40),Cash("r","receivable",7),Cash("o","old",5),Cash("n","received",10))),
        toy("E-duplicate","F04","重复资金记录",(70,30),g,10,cash=(
            Cash("n","received",10),Cash("n","old",10))),
        toy("E-unknown","E13","工具状态未知且另一个工具未授权",(85,15),(
            replace(g[0],availability="unknown"),replace(g[1],authorized=False)),45),
        toy("E-blocked","E04","最大缺口不可交易，仍可试其他低配",(0,0,100),(
            replace(etf("red","toy_red",1),availability="blocked"),
            etf("growth","toy_growth",1)),30,target=a.B3,marks={"red":Q(".2"),"growth":Q(".1")}),
        toy("E-conditional","E01","渠道未获得参与假设授权",(30,70),g,40,conditional=False),
        toy("E-legacy","E10","零目标持有，R6有合成即时卖权",(50,30,20),(
            *g,etf("legacy","toy_legacy",1)),25,target=Target((*a.A.weights,("legacy",0))),sell=True,immediate=True),
        toy("E-settle","E10","允许卖但未确认卖出资金可立即使用",(80,20),g,10,sell=True),
        toy("E-r6","E06","合成可卖且所得立即可用",(90,10),g,30,sell=True,immediate=True),
    ])
    for fault in ("error","timeout_empty","timeout_valid","overspend","precision","unexpected"):
        groups.append(toy("X-"+fault,"E14","注入"+fault,(60,40),g,40 if fault=="overspend" else 70,
                          cash=(Cash("old","old",20),Cash("new","received",70)),fault=fault))
    for budget in (20,40,60,100,140):
        for floor in (0,1,5):
            pair=(etf("growth","toy_growth",floor),fund("short","007364",rules,20,20))
            groups.append(toy(f"K{budget:03d}-{floor}","E04","合成费率及预算敏感性",(490,80,430),
                              pair,budget,target=a.B3,enum=True))
    groups.append(toy("V-proxy-gap","V-dual","追加诊断：固定分母代理与真实比例不同",(45,20),
                      (etf("red","toy_24",5),etf("short","toy_23",1)),74,enum=True,
                      marks={"red":Q(".24"),"short":Q(".23")}))
    groups.append(toy("V-tolerance","E04-F","追加诊断：0.5个百分点容忍下的订单与费用",(529,28,436),
                      (etf("growth","toy_growth",5),fund("short","007364",rules,10,10)),
                      109,target=a.B3,enum=True))
    return groups


def synthetic():
    rng=random.Random(SEED)
    rules,_=source_tools()
    for idx in range(RANDOM_CASES):
        tools=(etf("red","toy_red",(0,1,5)[idx%3]),
               fund("short","007364",rules,minimum=10,step=10,zero=idx%2==0))
        yield toy(f"V{idx+1:02d}","E04","种子选取的小型双工具核验",
                  (rng.randrange(0,160),rng.randrange(0,180)),tools,rng.randrange(1,90),enum=True)
