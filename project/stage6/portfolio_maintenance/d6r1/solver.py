"""Bounded auxiliary diagnostics on the original B1/C3-B lot contract."""
from itertools import product
from ..c3a.funding import Wallet
from ..c3b.allocation import error, oracle, quote
from ..d6.policy import Q, ZERO, assess
from .ledger import single


def diagnose(prices,weights,lots,budget,fee,policy,*,default=None,scope=None,
             risk_ok=lambda _:True,limit=30000,key_assets=()):
    if not prices or prices.keys()!=weights.keys() or prices.keys()!=lots.keys() or (
            any(prices[a]<=0 or lots[a]<=0 for a in prices)):
        return "missing_data",[],0
    if scope is None or not set(key_assets)<=set(scope):
        return "insufficient_authority",[],0
    holdings=dict.fromkeys(prices,ZERO)
    wallet=Wallet()
    wallet.add("available",budget,"confirmed",[(a,"buy") for a in scope])
    if default is None:
        default=quote(holdings,prices,weights,wallet,0,fee,lots,"R2")[0]

    def affordable(tickets):
        allocated={t[0] for t in tickets}
        return (bool(tickets) and set(key_assets)<=allocated<=set(scope)
                and len(allocated)==len(tickets)
                and all(n>0 and n%lots[a]==0 and (g,f,s)==fee.amounts(n,prices[a])
                        for a,n,g,f,s in tickets)
                and sum(g+f+s for _,_,g,f,s in tickets)<=budget)

    def policy_ok(tickets):
        accepted=all(single(g,f+s,policy,None,False)=="ordinary" for _,_,g,f,s in tickets)
        return accepted and (sum(f+s for _,_,g,f,s in tickets)
                             <=policy.complete_cost*sum(g for _,_,g,f,s in tickets)) and risk_ok(tickets)

    if affordable(default) and policy_ok(default):
        return "default_sufficient",[default],0
    ranges=[range(int(budget//(prices[a]*lots[a]))+1) if a in scope else range(1) for a in prices]
    permitted=[]
    visited=structural=0
    for x in product(*ranges):
        if visited==limit:
            return "search_limit",permitted,structural
        visited+=1
        ticket=[(a,n*lots[a],*fee.amounts(n*lots[a],prices[a])) for a,n in zip(prices,x,strict=True) if n]
        if not affordable(ticket):
            continue
        structural+=1
        if policy_ok(ticket):
            permitted.append(ticket)
    def ranking(t):
        holdings.update(dict.fromkeys(prices,ZERO))
        holdings.update({a:n for a,n,*_ in t})
        return error(holdings,prices,weights,budget-sum(g+f+s for _,_,g,f,s in t))
    return ("alternative_found",sorted(permitted,key=ranking),structural) if permitted else (
        "policy_excludes_all" if structural else "proven_infeasible",[],structural)
