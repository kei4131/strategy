"""Fee-aware fixed-denominator integer optimization, with separately audited incumbents."""
from dataclasses import dataclass, field
from math import inf, isfinite

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from .contract import Q, TRANSFER_STEP, maximum_buy, min_steps

INTEGER_TOL = 1e-6
TIE_CNY = 1e-6
TIME_LIMIT = 1.0


class SolverError(RuntimeError):
    """An explicitly classified solver result cannot be used."""


@dataclass
class Model:
    bounds: list = field(default_factory=list)
    integral: list = field(default_factory=list)
    rows: list = field(default_factory=list)

    def variable(self, maximum=inf, integer=False):
        self.bounds.append(float(maximum))
        self.integral.append(int(integer))
        return len(self.bounds)-1

    def constrain(self, coefficients, maximum):
        self.rows.append((coefficients,float(maximum)))

    def solve(self, objective, solve=milp):
        n = len(self.bounds)
        A = np.zeros((len(self.rows),n))
        for i,(coefficients,_) in enumerate(self.rows):
            for j,x in coefficients.items():
                A[i,j] = float(x)
        c = np.zeros(n)
        for j,x in objective.items():
            c[j]=float(x)
        return solve(c,integrality=self.integral,bounds=Bounds(np.zeros(n),self.bounds),
                     constraints=LinearConstraint(A,-inf,[bound for _,bound in self.rows]),
                     options={"time_limit":TIME_LIMIT,"mip_rel_gap":0.0,"presolve":True})


def regimes(tool,mark,budget):
    """(q min, q max, marked value per step, fee per step, one-time fee)."""
    top = maximum_buy(tool,mark,budget)
    if not top:
        return []
    low = min_steps(tool,mark)
    if tool.channel=="fund":
        value = tool.step/(1+tool.buy_fee)
        return [(low,top,value,tool.step-value,Q(0))]
    value = tool.step*mark
    displacement = value*tool.price_deviation
    rate = value*tool.commission
    threshold = int(tool.commission_floor//rate) if rate else top
    limits = [(low,min(top,threshold),value,displacement,tool.commission_floor),
              (max(low,threshold+1),top,value,displacement+rate,Q(0))]
    return [x for x in limits if x[0]<=x[1]]


def add_abs(model,objective,terms,constant):
    err = model.variable()
    objective[err]=1
    model.constrain({**terms,err:-1},-constant)
    model.constrain({**{j:-v for j,v in terms.items()},err:-1},constant)


def formulation(ctx):
    b = ctx.basis
    model = Model()
    pay, fees, orders, objective = {},{},{},{}
    positions, values = [],[]
    for tool,mark in zip(ctx.tools,b.marks,strict=True):
        qs,vs,ys = [],{},{}
        for lo,hi,book,variable,fixed in regimes(tool,mark,b.budget) if tool else ():
            q,y = model.variable(hi,True),model.variable(1,True)
            model.constrain({q:1,y:-hi},0)
            model.constrain({q:-1,y:lo},0)
            ys[y]=1
            orders[y]=1
            qs.append(q)
            vs[q]=book
            fees[q],fees[y]=variable,fixed
            pay[q],pay[y]=book+variable,fixed
        if len(ys)>1:
            model.constrain(ys,1)
        positions.append(qs)
        values.append(vs)
    # Do not route budget into a zero-target strategic sleeve.
    cap = int(b.budget//TRANSFER_STEP) if b.weights[-1] else 0
    q = model.variable(cap,True)
    pay[q]=TRANSFER_STEP
    positions.append([q])
    values.append({q:TRANSFER_STEP})
    model.constrain(pay,b.budget)
    for v,w,terms in zip(b.targetable,b.weights,values,strict=True):
        coefficients = {j:w*f for j,f in fees.items()}
        for j,value in terms.items():
            coefficients[j]=coefficients.get(j,Q(0))+value
        add_abs(model,objective,coefficients,v-w*b.total)
    add_abs(model,objective,{j:-v for j,v in pay.items()},b.free+b.restricted)
    return model,positions,objective,fees,orders


def quantity_vector(model, positions, outcome):
    if outcome.x is None:
        return None
    if len(outcome.x)!=len(model.bounds) or not np.isfinite(outcome.x).all():
        raise SolverError("Invalid incumbent vector")
    rounded = {}
    for j, flag in enumerate(model.integral):
        if flag:
            x = outcome.x[j]
            n = round(x)
            if abs(n-x)>INTEGER_TOL or not 0<=n<=model.bounds[j]:
                raise SolverError("Numerical incumbent violates integer bounds")
            rounded[j]=n
    for terms,upper in model.rows:
        if all(j in rounded for j in terms) and sum(v*rounded[j] for j,v in terms.items())>upper+TIE_CNY:
            raise SolverError("Numerical incumbent violates ticket activation or budget")
    return tuple(sum(rounded[j] for j in qs) for qs in positions)


def safe_number(x):
    return float(x) if x is not None and isfinite(x) else None


def choose(ctx, *, solve=milp):
    model,positions,objective,fees,orders = formulation(ctx)
    primary = outcome = model.solve(objective,solve)
    vector = quantity_vector(model,positions,outcome)
    audit = dict(solver="SciPy milp / HiGHS",primary_status=int(primary.status),
                 primary_incumbent_cny=safe_number(getattr(primary,"fun",None)),
                 dual_bound_cny=safe_number(getattr(primary,"mip_dual_bound",None)),
                 relative_gap=safe_number(getattr(primary,"mip_gap",None)),
                 nodes=safe_number(getattr(primary,"mip_node_count",None)),
                 tie_passes=0,time_limit_seconds=TIME_LIMIT,integer_tolerance=INTEGER_TOL,
                 tie_cny=TIE_CNY,solver_note=str(primary.message))
    if vector is None:
        status = "time_limit_no_incumbent" if primary.status==1 else "solver_failure"
        return status,None,audit
    if primary.status==1:
        return "time_limit_incumbent",vector,audit
    if primary.status!=0:
        return "solver_failure",None,audit
    if getattr(primary,"fun",None) is None or not isfinite(primary.fun):
        raise SolverError("Missing primary objective")
    model.constrain(objective,primary.fun+TIE_CNY)
    # Sequential ties minimize fees, order count and each quantity in canonical asset order.
    criteria = [fees,orders, *({q:1 for q in group} for group in positions)]
    for criterion in criteria:
        if not any(criterion.values()):
            continue
        result = model.solve(criterion,solve)
        if result.status!=0 or result.x is None or getattr(result,"fun",None) is None:
            audit["tie_note"]=f"Tie solve status {result.status}; preserved previous incumbent"
            return "optimal_proxy_partial_tie",vector,audit
        vector = quantity_vector(model,positions,result)
        model.constrain(criterion,result.fun+TIE_CNY)
        audit["tie_passes"]+=1
    return "optimal_proxy",vector,audit
