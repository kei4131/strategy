"""Convert continuous maintenance targets to conservative, auditable tickets."""
from itertools import groupby

from .. import engine as a_engine
from ..state import InvalidInput, Q
from . import mip
from .contract import (Authority, InvalidPlan, Plan, TRANSFER_STEP, authorize,
                       context, economics, evaluate, location, maximum_buy, min_steps)

METHODS = ("R0","R1","R2","R3","R4","R5","R6")


def spend(tool,mark,n):
    return economics(tool,mark,n).cash if tool is not None and n else Q(0)


def fixed_conversion(c,target_amount):
    orders = [maximum_buy(t,p,x) for t,p,x in zip(c.tools,c.basis.marks,target_amount[:-1],strict=True)]
    return tuple(orders+[int(target_amount[-1]//TRANSFER_STEP)])


def ranked_conversion(c):
    b = c.basis
    _, holes = a_engine.gap_vectors(b)
    order = sorted(range(len(holes)),key=lambda i:-holes[i])
    marks = b.marks
    left = b.budget
    vector = [0]*len(holes)
    for hole,group in groupby(order,key=lambda i:holes[i]):
        idx = tuple(group)
        if not hole or not left:
            break
        portion = min(hole,left/len(idx))
        for i in idx:
            if i==len(c.tools):
                vector[i]=int(portion//TRANSFER_STEP)
                left-=vector[i]*TRANSFER_STEP
            else:
                vector[i]=maximum_buy(c.tools[i],marks[i],portion)
                left-=spend(c.tools[i],marks[i],vector[i])
    return tuple(vector)


def better_local(c, vector):
    """One-leg additions with deterministic proposals and a fixed iteration cap."""
    current = evaluate(c, vector)
    probes = 0
    for _ in range(40):
        best = current
        left = c.basis.budget-current.paid
        for i,(tool,mark,n) in enumerate(zip(c.tools,c.basis.marks,current.vector[:-1],strict=True)):
            if not tool:
                continue
            available = left+spend(tool,mark,n)
            maximum = maximum_buy(tool,mark,available)
            step_value = economics(tool,mark,1).value
            ideal = (c.basis.weights[i]*current.total-c.basis.values[i])/step_value
            minimum = min_steps(tool,mark)
            variants = {maximum,n+1,minimum,int(ideal),int(ideal)+1}
            for q in sorted(q for q in variants if max(n+1,minimum)<=q<=maximum):
                trial = current.vector[:i]+(q,)+current.vector[i+1:]
                proposal = evaluate(c,trial)
                probes+=1
                if proposal.metrics[0] < current.metrics[0] and score(proposal)<score(best):
                    best=proposal
        if c.basis.weights[-1] and left>=TRANSFER_STEP:
            shortage = c.basis.weights[-1]*current.total-current.strategic
            add = min(left//TRANSFER_STEP,max(0,shortage//TRANSFER_STEP))
            if add:
                proposal = evaluate(c, current.vector[:-1]+(current.vector[-1]+int(add),))
                probes+=1
                if proposal.metrics[0]<current.metrics[0] and score(proposal)<score(best):
                    best=proposal
        if best == current:
            return current.vector,dict(local_probes=probes,local_status="no_tested_addition_improves")
        current=best
    return current.vector,dict(local_probes=probes,local_status="iteration_limit")


def score(p):
    return p.metrics[0], p.fees+p.price_loss, len(p.tickets), p.vector


def two_way(c):
    """Target toward the theoretical projection while retaining committed strategic cash."""
    b = c.basis
    desired = a_engine.candidate(b,"M5",a_engine.optimize)
    vector = [0]*len(desired)
    left = b.budget
    for i,(tool,mark,delta,value) in enumerate(zip(c.tools,b.marks,desired[:-1],b.values,strict=True)):
        if tool and delta<0:
            quantum = tool.step*mark if tool.channel=="ETF" else tool.step
            n = int(min(-delta,value)//quantum)
            if n:
                result=economics(tool,mark,-n)
                if result.cash>0:
                    vector[i]=-n
                    left+=result.cash
    for i in sorted(range(len(c.tools)),key=lambda j:(-desired[j],c.basis.assets[j])):
        if desired[i]<=0:
            continue
        tool,mark=c.tools[i],b.marks[i]
        ticket_count=maximum_buy(tool,mark,min(left,desired[i]))
        vector[i]=ticket_count
        left-=spend(tool,mark,ticket_count)
    vector[-1]=int(min(max(Q(0),desired[-1]),left)//TRANSFER_STEP)
    return tuple(vector)


def make_plan(state,target,tools,authority,method, *, solve=mip.milp):
    """Only validated monetary projections cross the public planning boundary."""
    try:
        c=context(state,target,tools,authority)
    except InvalidInput as error:
        return Plan(state,method,"invalid_input",str(error))
    zero=(0,)*len(c.basis.weights)
    hold=evaluate(c,zero)
    if method not in METHODS:
        return Plan(state,method,"invalid_method","Unknown method",c,hold)
    if authority.budget is None:
        return Plan(state,method,"missing_budget","No explicit budget authority",c,hold)
    try:
        allowed=authorize(c)
        if allowed.basis.budget>c.basis.free:
            raise InvalidInput("Authorized amount exceeds confirmed free cash")
    except InvalidInput as error:
        return Plan(state,method,"invalid_budget",str(error),c,hold)

    c = allowed
    if method=="R6" and not (authority.sell and authority.proceeds_immediate):
        return Plan(state,method,"sales_gate_closed","Missing sell authorization or immediate proceeds assumption",c,hold)
    if method=="R0" or (not c.basis.budget and method!="R6"):
        return Plan(state,method,"hold" if method=="R0" else "no_budget","No tickets generated",c,hold)

    audit={}
    try:
        status="conditional_plan"
        if method=="R5":
            status,vector,audit=mip.choose(c,solve=solve)
            if vector is None:
                return Plan(state,method,status,"No validated solver incumbent",c,hold,audit)
        elif method=="R6":
            vector=two_way(c)
        elif method=="R2":
            vector=ranked_conversion(c)
        else:
            map_to_a={"R1":"M1","R3":"M3","R4":"M4_L2"}
            continuous=a_engine.candidate(c.basis,map_to_a[method],a_engine.optimize)
            vector=fixed_conversion(c,continuous)
            if method=="R4":
                vector,audit=better_local(c,vector)
        booked=evaluate(c,vector,allow_sales=method=="R6")
        reason="Synthetic plan only" if any(vector) else "No feasible or improving action under the selected method"
        final_status=status if method=="R5" or any(vector) else "no_ticket"
        return Plan(state,method,final_status,reason,c,booked,audit)
    except (InvalidPlan,mip.SolverError,ArithmeticError) as error:
        return Plan(state,method,"invalid_candidate_retained",str(error),c,hold,{**audit,**location(error)})
    except Exception as error:
        # At the only public planning boundary, fail closed and make defects
        # visible to the caller. Do not convert a software defect to infeasibility.
        return Plan(state,method,"internal_error","Unexpected program defect; review audit trace",c,hold,
                    {**audit,**location(error),"requires_investigation":True})
