"""Frozen B1 candidates, exact execution fees and an independent small lot oracle."""
from copy import deepcopy
from dataclasses import dataclass
from itertools import product

from ..b1.contract import Authority,Tool
from ..b1.planner import make_plan
from ..state import Cash,Position,State,Target,Q
from ..c3a.market import SYMBOLS
from ..c3a.trading import Fee
from ..b2.precision import rounded
from .mechanism import LEVY_LIMIT,MIN_DELTA,ZERO


@dataclass(frozen=True)
class Buy:
    asset: str
    units: Q
    tags: dict
    predicted: Q


def value(held,prices):
    return {a:held[a]*prices[a] for a in held}


def error(held,prices,weights,free,strategic=ZERO,receivable=ZERO):
    assets=value(held,prices)
    total=sum(assets.values(),free+strategic+receivable)
    return (sum(abs(assets[a]/total-weights[a]) for a in assets)
            +abs(strategic/total-(1-sum(weights.values())))
            +(free+receivable)/total)


def quote(held,prices,weights,wallet,step,fees,lots,method,strategic=ZERO,claims=ZERO):
    available=[a for a in held if wallet.budget([a],step)>0]
    budget=wallet.budget(available,step)
    s=State(tuple(Position(a,h,prices[a]) for a,h in held.items()),
            (Cash("wallet","old",wallet.total),Cash("strategy","strategic",strategic),
             Cash("claims","receivable",claims)))
    t=Target(tuple(weights.items()),1-sum(weights.values()))
    instruments=tuple(Tool(a,SYMBOLS[a],"ETF",Q(lots[a]),commission=fees.rate,
                           commission_floor=fees.floor,price_deviation=fees.impact) for a in available)
    plan=make_plan(s,t,instruments,Authority(budget,True),method)
    if plan.status=="internal_error":
        raise RuntimeError(str(plan.audit))
    bought=[]
    if plan.projection:
        for p in plan.projection.tickets:
            g,f,s=fees.amounts(p.shares,prices[p.asset])
            bought.append((p.asset,p.shares,g,f,s))
    return bought,plan.status


def budget_orders(orders,wallet,step):
    # All exact quote bases are reserved before assigning headroom.
    prepared=[]
    for a,n,g,f,s in orders:
        w=Q(g+f+s)
        tags=wallet.reserve(a,step,w)
        if tags is not None:
            prepared.append(Buy(a,n,tags,w))
    result=[]
    for item in prepared:
        width=min(wallet.budget([item.asset],step),rounded(item.predicted/100))
        tags=item.tags.copy()
        if width:
            padding=wallet.reserve(item.asset,step,width)
            for source,n in padding.items():
                tags[source]=tags.get(source,ZERO)+n
        result.append(Buy(item.asset,item.units,tags,item.predicted))
    return result


def fee_ratio(orders):
    total=sum((x[2] for x in orders),ZERO)
    return sum((x[3]+x[4] for x in orders),ZERO)/total if total else ZERO


def after_buy(held,orders,cash):
    after=held.copy()
    for a,n,g,f,s in orders:
        after[a]+=n
        cash-=g+f+s
    return after,cash


def preflight(held,prices,weights,wallet,step,fees,lots,method,permit,*,fraction=Q(1),
              strategic=ZERO,limit=LEVY_LIMIT,claims=ZERO,edge=None,purpose="rebalance"):
    initial_error=error(held,prices,weights,wallet.total,strategic,claims)
    total=sum(value(held,prices).values(),wallet.total+strategic+claims)
    amounts={a:held[a]*prices[a]/total-weights[a] for a in held}
    if edge is not None:
        largest=max(map(abs,amounts.values()))
        fraction=max(ZERO,1-edge/largest) if largest else ZERO
    sales=tuple((a,Q(int(max(ZERO,h-total*weights[a]/prices[a])*fraction//lots[a])*lots[a]),prices[a])
                for a,h in held.items())
    sales=tuple(x for x in sales if x[1])
    projected=held.copy()
    wallet_copy=deepcopy(wallet)
    proceeds=cost=turn=ZERO
    if not permit.accepts(sales,held,step,purpose):
        return "no_authorized_sale",(),None
    for a,units,px in sales:
        g,f,s=fees.amounts(units,px)
        if g<=f+s:
            return "cost_gate",(),None
        projected[a]-=units
        proceeds+=g-f-s
        cost+=f+s
        turn+=g
    if purpose=="risk_reduction":
        return "separate_risk_reduction",sales,None
    if not permit.reuse:
        return "proceeds_not_permitted",(),None
    scope=[(a,"buy") for a in held]
    wallet_copy.add("predictive_proceeds",proceeds,"forecast only",scope)
    buys,source=quote(projected,prices,weights,wallet_copy,step,fees,lots,method,strategic,claims)
    if not buys or len(budget_orders(buys,wallet_copy,step))!=len(buys) or any(
        not any(a==key and amounts[key]<0 for key in held) for a,*_ in buys
    ):
        return "no_followup_candidate:"+source,(),None
    after,cash=after_buy(projected,buys,wallet_copy.total)
    delta=initial_error-error(after,prices,weights,cash,strategic,claims)
    turn+=sum(x[2] for x in buys)
    cost+=sum(x[3]+x[4] for x in buys)
    if cost/turn>limit:
        return "cost_gate",(),delta
    if delta<MIN_DELTA:
        return "below_minimum_improvement",(),delta
    return "candidate",sales,delta


def oracle(prices,weights,lots,budget,fees):
    """Independent complete enumeration only for a bounded opening allocation."""
    choices=[]
    for a,px in prices.items():
        choices.append(range(int(budget//(px*lots[a]))+1))
    viable=[]
    for combination in product(*choices):
        used=paid=ZERO
        position={}
        for a,k in zip(prices,combination,strict=True):
            n=k*lots[a]
            nominal=rounded(n*prices[a])
            costs=rounded(max(fees.floor,nominal*fees.rate))+rounded(nominal*fees.impact) if n else ZERO
            position[a]=n*prices[a]
            used+=nominal+costs
            paid+=costs
        if used>budget:
            continue
        free=budget-used
        total=free+sum(position.values())
        l1=sum(abs(position[a]/total-weights[a]) for a in prices)+free/total
        viable.append((l1,paid,sum(k>0 for k in combination),combination,free))
    if not viable:
        raise ArithmeticError("no cash-only oracle state")
    return min(viable),len(viable),sum(all(k>0 for k in x[3]) for x in viable)
