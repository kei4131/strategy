"""Adapt B1 candidates to reserved, fixed-quantity conditional orders."""
from dataclasses import dataclass,replace

from ..b1.contract import Authority,Tool
from ..b1.planner import make_plan as discrete
from ..b2.precision import rounded
from ..engine import make_plan as continuous
from ..state import Cash,Position,State,Target,Q
from .funding import ZERO
from .market import SYMBOLS, q


@dataclass(frozen=True)
class Fee:
    rate: Q=ZERO
    floor: Q=ZERO
    impact: Q=ZERO

    def amounts(self, units, px, fraction=False):
        face=units*px
        if not face:
            return ZERO,ZERO,ZERO
        gross=face if fraction else rounded(face)
        fee=rounded(max(self.floor,gross*self.rate))
        loss=rounded(gross*self.impact)
        return gross,fee,loss


@dataclass(frozen=True)
class Order:
    asset: str
    side: str
    units: Q
    maximum: Q
    reservations: dict
    paired_need: str


def b1_plan(holdings,marks,weights,free,budget,fees,method,assets=None,*,restricted=ZERO):
    pos=State(tuple(Position(a,holdings[a],marks[a]) for a in holdings),
              (Cash("wallet","old",free), Cash("claims","receivable",restricted)))
    target=Target(tuple(weights.items()))
    tools=tuple(Tool(a,SYMBOLS[a],"ETF",Q(100),commission=fees.rate,
                     commission_floor=fees.floor,price_deviation=fees.impact)
                for a in holdings if assets is None or a in assets)
    return discrete(pos,target,tools,Authority(budget,True),method)


def fractional(holdings,marks,weights,wallet,step,restricted=ZERO):
    budget=wallet.budget(holdings,step)
    state=State(tuple(Position(a,n,marks[a]) for a,n in holdings.items()),
                (Cash("wallet","old",wallet.total), Cash("claims","receivable",restricted)))
    target=Target(tuple(weights.items()))
    plan=continuous(state,target,"M2",budget=budget)
    if plan.status not in ("planned","no_trade","no_budget"):
        raise ValueError(plan.reason)
    return tuple(zip(plan.basis.assets,plan.projection.deltas[:-1],strict=True))


def plan_orders(holdings,marks,weights,wallet,step,fees,method,*,fraction=False,
                selling=False,alpha=Q(1),need="",restricted=ZERO):
    budget=wallet.budget(holdings,step)
    if selling:
        total=sum((holdings[a]*marks[a] for a in holdings),wallet.total+restricted)
        candidates=[]
        for a,h in holdings.items():
            desired=alpha*max(ZERO,h-total*weights[a]/marks[a])
            lots=int(desired/100)*100
            if weights[a]==0 and alpha==1:
                lots=h  # synthetic full odd-lot exit only
            if lots:
                candidates.append(Order(a,"sell",q(lots),ZERO,{},need))
        if candidates:
            return candidates,"sale_plan"
    if fraction:
        pairs=fractional(holdings,marks,weights,wallet,step,restricted)
        source=[(a,ZERO,x) for a,x in pairs if x]
        status="continuous_bridge"
    else:
        plan=b1_plan(holdings,marks,weights,wallet.total,budget,fees,method,
                     [a for a in holdings if wallet.budget([a],step)>0],restricted=restricted)
        if plan.status=="internal_error":
            raise RuntimeError(f"B1 planner defect: {plan.reason} {plan.audit}")
        if plan.projection is None:
            return [],plan.status
        status=plan.status
        source=[]
        for t in plan.projection.tickets:
            g,f,s=fees.amounts(t.shares,marks[t.asset])
            source.append((t.asset,t.shares,g+f+s))
    orders=[]
    for asset,n,estimate in source:
        if estimate<=0:
            continue
        tags=wallet.reserve(asset,step,estimate)
        if tags is not None:
            orders.append(Order(asset,"buy",n,estimate,tags,need))
    if not fraction:
        # Reserve every ticket's base spend before distributing spare quote cushions.
        for i,order in enumerate(orders):
            extra=min(wallet.budget([order.asset],step),rounded(order.maximum*Q(".01")))
            if extra:
                tags=wallet.reserve(order.asset,step,extra)
                merged=dict(order.reservations)
                for key,amount in tags.items():
                    merged[key]=merged.get(key,ZERO)+amount
                orders[i]=replace(order,maximum=order.maximum+extra,reservations=merged)
    if source and not orders:
        return [],"source_scope_or_rounding"
    return orders,status


def buy_fill(order, wallet, step, px, fees, fraction=False):
    units=order.maximum/px if fraction else order.units
    gross,fee,impact=fees.amounts(units,px,fraction)
    if not wallet.pay(order.asset,step,order.reservations,gross+fee+impact):
        wallet.release(order.reservations)
        return None
    return units,gross,fee,impact
