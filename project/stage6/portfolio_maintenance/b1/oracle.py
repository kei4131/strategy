"""Independent complete enumeration for bounded research cases."""
from dataclasses import dataclass
from itertools import product
from math import prod

from ..state import Q
from .contract import TRANSFER_STEP
from .scenarios import ENUM_CAP


@dataclass(frozen=True)
class Alternative:
    vector: tuple
    l1: Q
    l2: Q
    linf: Q
    proxy: Q
    costs: Q
    orders: int
    paid: Q
    free: Q

    @property
    def frontier_keys(self):
        return self.l1,self.costs,self.orders,self.paid


def independent_values(tool,mark,n):
    if not n:
        return Q(0),Q(0),Q(0)
    if tool.channel=="fund":
        payment=n*tool.step
        value=payment/(1+tool.buy_fee)
        return value,payment,payment-value
    value=n*tool.step*mark
    cost=max(value*tool.commission,tool.commission_floor)+value*tool.price_deviation
    return value,value+cost,cost


def enumerate_alternatives(c):
    """Use independent upper bounds, charges, holdings and ratio formulas."""
    b = c.basis
    dims=[]
    for tool,mark in zip(c.tools,b.marks,strict=True):
        upper=0 if tool is None else int(b.budget//(tool.step if tool.channel=="fund" else tool.step*mark))
        dims.append(range(upper+1))
    dims.append(range(int(b.budget//TRANSFER_STEP)+1 if b.weights[-1] else 1))
    domain=prod(map(len,dims))
    if domain>ENUM_CAP or not b.total:
        return domain,[]
    choices=[]
    for vector in product(*dims):
        marked,paid,loss,orders=[],Q(0),Q(0),0
        feasible=True
        for i,n in enumerate(vector[:-1]):
            if not n:
                marked.append(b.values[i])
                continue
            tool=c.tools[i]
            value,spend,cost=independent_values(tool,b.marks[i],n)
            if spend<tool.minimum:
                feasible=False
                break
            marked.append(b.values[i]+value)
            paid+=spend
            loss+=cost
            orders+=1
        strategic=vector[-1]*TRANSFER_STEP
        paid+=strategic
        if not feasible or paid>b.budget:
            continue
        total=b.total-loss
        level=(*marked,b.strategic+strategic,b.free-paid+b.restricted)
        if sum(level)!=total or total<=0:
            raise AssertionError("Independent arithmetic fails economic conservation")
        cash=b.free-paid
        dist=tuple(abs(x-total*w) for x,w in zip(level,(*b.weights,Q(0)),strict=True))
        choices.append(Alternative(vector,sum(dist)/total,sum(x*x for x in dist)/(total*total),
                                   max(dist)/total,sum(dist)/b.total,loss,orders,paid,cash))
    return domain,choices


def frontier(choices):
    ranked=sorted(choices,key=lambda v:(v.frontier_keys,v.vector))
    efficient=[]
    for a in ranked:
        if any(all(k<=j for k,j in zip(b.frontier_keys,a.frontier_keys,strict=True)) for b in efficient):
            continue
        efficient.append(a)
    return efficient


def selected(choices):
    primary=min(choices,key=lambda a:(a.l1,a.costs,a.orders,a.vector))
    yield "P1_best_actual_L1",primary
    for increment in (Q(".005"),Q(".02")):
        window=[c for c in choices if c.l1<=primary.l1+increment]
        yield "P2_fee_at_l1_plus_"+str(increment),min(window,key=lambda a:(a.costs,a.orders,a.l1,a.vector))
    for budget in (0,1,5):
        window=[c for c in choices if c.costs<=budget]
        yield f"P3_l1_fee_cap_{budget}",min(window,key=lambda a:(a.l1,a.costs,a.orders,a.vector))
    window=[c for c in choices if c.l1<=primary.l1+Q(".02")]
    yield "P4_fewest_orders_l1_plus_2pp",min(window,key=lambda a:(a.orders,a.costs,a.l1,a.vector))
    yield "P5_hold",next(c for c in choices if not any(c.vector))
    frontier_no_hold=[c for c in frontier(choices) if c.paid]
    if frontier_no_hold:
        yield "P5_smallest_partial_deployment",min(frontier_no_hold,key=lambda a:(a.paid,a.costs,a.l1,a.vector))
    yield "diagnostic_l2",min(choices,key=lambda a:(a.l2,a.costs,a.orders,a.vector))
    yield "diagnostic_linf",min(choices,key=lambda a:(a.linf,a.costs,a.orders,a.vector))
