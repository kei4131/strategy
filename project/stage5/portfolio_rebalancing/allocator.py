"""Cash-feasible fractional and integer reallocations across four economic positions."""
from dataclasses import dataclass
from itertools import product
import numpy as np

from stage5.capital.allocation import charges, legal_delta
from .inputs import OWNER

EPS=1e-8
LOT=100
AGG=np.eye(3)[OWNER]

@dataclass(frozen=True)
class Plan:
    quantity: np.ndarray
    cash: np.ndarray
    commission: np.ndarray
    slippage: np.ndarray
    market_notional: np.ndarray
    error: float
    requested: np.ndarray
    min_fee_omitted: int=0

def weights_of(marked,cash,blocked):
    nav=marked.sum()+cash.sum()+blocked.sum()
    return np.r_[marked,cash,blocked]/nav

def charges_for(delta,price,fees,net=False):
    signed=delta*price
    market=abs(signed)
    if net and signed[1]*signed[2]<0:
        cross=min(market[1],market[2])
        market[[1,2]]-=cross
    fee,slip=charges(market,fees)
    return fee,slip,market

def nominal_target(module_values,weight,mode):
    if mode=="full":
        return weight.copy()
    if mode!="stock_bond":
        raise ValueError(mode)
    subtotal=module_values[:2].sum()
    equities=module_values[:2]/subtotal if subtotal>EPS else weight[:2]/.5
    return np.r_[.5*equities,.5]

def request_scale(q,p,cash,blocked,total,w,integer=False,substitute=False):
    invested=q*p
    liq=invested@AGG+cash
    desired=np.maximum(total*w-blocked,0.)
    if desired.sum()>total-blocked.sum() and desired.sum()>EPS:
        desired *= max(0.,total-blocked.sum())/desired.sum()
    risky=np.zeros(4)
    c=desired.copy()
    if liq[0]>EPS and (invested[:2]>EPS).any():
        risky[:2]=invested[:2]*desired[0]/liq[0]
        c[0]-=risky[:2].sum()
    for j,m in ((2,1),(3,2)):
        if m==2 and substitute:
            continue
        if integer or liq[m]<EPS:
            risky[j]=desired[m]
        else:
            risky[j]=invested[j]*desired[m]/liq[m]
        c[m]-=risky[j]
    return risky/p,np.maximum(c,0.)

def fractional(q,p,cash,blocked,w,fees,*,net=False):
    if fees.minimum:
        raise ValueError("Fractional study uses proportional costs.")
    start=float(q@p+cash.sum()+blocked.sum())
    limit=start
    for _ in range(32):
        request,c=request_scale(q,p,cash,blocked,limit,w)
        fee,slip,market=charges_for(request-q,p,fees,net)
        if abs(start-limit-fee.sum()-slip.sum())<1e-9:
            break
        limit=start-fee.sum()-slip.sum()
    else:
        raise AssertionError("Fractional fee and allocation equation did not converge")
    return Plan(request,c,fee,slip,market,0.,request)

def candidates(old,request,method):
    old=int(round(old))
    goal=float(request)-old
    if abs(goal)<EPS:
        return (old,)
    sign=1 if goal>0 else -1
    mags=[]
    if sign>0:
        mags.append((0,np.inf))
    else:
        mags.extend([(0,old),(old%LOT,old)])
    options=[old]
    for residue,cap in mags:
        x=(abs(goal)-residue)/LOT
        steps=(np.floor(x),) if method=="down" else (np.floor(x),np.ceil(x))
        for k in steps:
            size=residue+k*LOT
            if k>=0 and 0<=size<=cap:
                new=int(old+sign*size)
                if legal_delta(old,new,LOT):
                    options.append(new)
    return tuple(dict.fromkeys(options))

def _rank(grid,q,p,cash,blocked,w,fees,goal,desired,method,pool):
    """Inspect all preregistered legal lots jointly, including the zero-trade candidate."""
    diff=grid-q
    signed=diff*p
    gross=abs(signed)
    fee,slip=charges(gross,fees)
    spend=signed+fee+slip
    post_own=cash-spend@AGG
    left=post_own.sum(axis=1)
    total=q@p+cash.sum()+blocked.sum()-np.sum(fee+slip,axis=1)
    assets=grid*p
    base=assets@AGG+blocked
    if pool:
        gap=np.maximum(total[:,None]*w-base,0.)
        size=gap.sum(axis=1)
        share=np.divide(gap,size[:,None],out=np.zeros_like(gap),where=size[:,None]>EPS)
        c=gap+np.maximum(left-size,0.)[:,None]*w
        short=left<size
        c[short]=share[short]*left[short,None]
        feasible=left>=-EPS
    else:
        c=post_own.copy()
        feasible=np.min(c,axis=1)>=-EPS
    feasible&=total>EPS
    if not feasible.any():
        raise AssertionError("Even the zero-order portfolio is infeasible")
    norm=np.divide(np.c_[assets,c,np.broadcast_to(blocked,c.shape)],total[:,None],
                   out=np.zeros((len(total),10)),where=total[:,None]>EPS)
    score=.5*abs(norm-desired).sum(axis=1)
    priority=abs((grid-goal)*p).sum(axis=1) if method=="down" else score
    cost=(fee+slip).sum(axis=1)
    notional=gross.sum(axis=1)
    key=np.flatnonzero(feasible)[np.lexsort((notional[feasible],cost[feasible],score[feasible],
                                            np.round(priority[feasible],12)))[0]]
    return key,np.maximum(c[key],0.),fee[key],slip[key],gross[key],score[key]

def discrete(q,p,cash,blocked,w,goal,want_cash,fees,method,*,pool,sellable=None):
    limits=q if sellable is None else np.minimum(q,sellable)
    feasible_goal=np.maximum(goal,q-limits)
    legs=(tuple(v for v in candidates(h,t,method) if v>=h-cap-EPS)
          for h,t,cap in zip(q,feasible_goal,limits,strict=True))
    grid=np.array(list(product(*legs)),dtype=float)
    desired=weights_of(goal*p,want_cash,blocked)
    selected,c,f,s,m,error=_rank(grid,q,p,cash,blocked,w,fees,goal,desired,method,pool)
    miss=0
    if fees.minimum:
        # Same legal choices and objective, accounting for the marginal effect of the minimum fee.
        from dataclasses import replace
        alt,*_=_rank(grid,q,p,cash,blocked,w,replace(fees,minimum=0),goal,desired,method,pool)
        miss=int(np.count_nonzero((grid[selected]==q)&(grid[alt]!=q)))
    return Plan(grid[selected],c,f,s,m,error,goal,miss)

def integer_external(q,p,cash,blocked,w,fees,method,substitute=False,sellable=None):
    nav=float(q@p+cash.sum()+blocked.sum())
    goal,c=request_scale(q,p,cash,blocked,nav,w,integer=True,substitute=substitute)
    return discrete(q,p,cash,blocked,w,goal,c,fees,method,pool=True,sellable=sellable)

def purchase(q,p,cash,blocked,which,fees,method,*,substitute=False):
    goal=q.copy()
    c=cash.copy()
    for k in which:
        if k==2 and substitute:
            continue
        j=k+1
        goal[j]+=cash[k]/(p[j]*(1+fees.rate))
        c[k]=0.
    if 0 in which and np.any(q[:2]>EPS):
        x=q[:2]*p[:2]
        goal[:2]+=cash[0]/(1+fees.rate)*x/(x.sum()*p[:2])
        c[0]=0.
    if method is None:
        fee,slip,gross=charges_for(goal-q,p,fees)
        return Plan(goal,c,fee,slip,gross,0.,goal)
    w=(q*p@AGG+cash+blocked)/(q@p+cash.sum()+blocked.sum())
    return discrete(q,p,cash,blocked,w,goal,c,fees,method,pool=False)
