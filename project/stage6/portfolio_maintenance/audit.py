"""Independent optimizer and targeted reproduction of the legacy failure branch."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from scipy.optimize import linprog, minimize

from .engine import M4, make_plan
from .state import Cash, Q, read

TOL = 1e-8
ROOT = Path(__file__).resolve().parents[3]
OBJECTIVE = {"M4_L1":0, "M4_L2":1, "M4_Linf":2}


def verify_objective(plan):
    b = plan.basis
    if not b or not b.total or plan.status == "failed_retained":
        return dict(status="not_applicable", solver_status=None, difference=None)
    n = len(b.weights)
    exposure = np.vstack((np.eye(n), -np.ones(n)))
    offset = np.asarray([float(v/b.total-w) for v, w in zip(b.targetable,b.weights,strict=True)]
                        + [float((b.free+b.restricted)/b.total)])
    cap = float(b.budget/b.total)
    mode = OBJECTIVE[plan.method]
    if mode == 1:
        residual = lambda x: exposure @ x+offset
        def criterion(x):
            r = residual(x)
            return r @ r
        outcome = minimize(criterion, np.full(n,cap/n), method="SLSQP",
                           jac=lambda x: 2*exposure.T @ residual(x),
                           constraints=[dict(type="ineq", fun=lambda x: cap-x.sum(), jac=lambda x: -np.ones(n))],
                           bounds=[(0,cap)]*n, options={"ftol":1e-14,"maxiter":150})
        solver = "SLSQP"
    else:
        errors = np.eye(n+1) if mode == 0 else np.ones((n+1,1))
        k = errors.shape[1]
        outcome = linprog(np.r_[np.zeros(n),np.ones(k)],
                          A_ub=np.vstack((np.column_stack((exposure,-errors)),
                                        np.column_stack((-exposure,-errors)),
                                        np.r_[np.ones(n),np.zeros(k)])),
                          b_ub=np.r_[-offset,offset,cap], bounds=(0,None), method="highs",
                          options={"primal_feasibility_tolerance":1e-9,"dual_feasibility_tolerance":1e-9})
        solver = "HiGHS"
    objective = float(plan.metrics[mode])
    theirs = float(outcome.fun) if outcome.fun is not None else None
    gap = abs(objective-theirs) if theirs is not None else None
    status = "passed" if outcome.success and gap is not None and gap<=TOL else "disagreement"
    return dict(status=status, solver=solver, solver_status=int(outcome.get("status", 0 if outcome.success else -1)),
                solver_message=str(outcome.message), exact_objective=str(plan.metrics[mode]),
                independent_objective=theirs, difference=gap, tolerance=TOL)


def add_available(state, amount):
    return replace(state,cash=state.cash+(Cash("audit_increment","received",amount),))


def scale(state, multiplier):
    return replace(state,
                   positions=tuple(replace(p,units=Q(str(p.units))*multiplier) for p in state.positions),
                   cash=tuple(replace(c,amount=Q(str(c.amount))*multiplier) for c in state.cash))


def properties(case):
    b = read(case.state,case.target,case.budget)
    factor, increment = 7, Q(41)
    for method in M4:
        p = make_plan(case.state,case.target,method,case.budget)
        bigger = make_plan(add_available(case.state,increment),case.target,method,b.budget+increment)
        scaled = make_plan(scale(case.state,factor),case.target,method,b.budget*factor)
        mode = OBJECTIVE[method]
        normalized_limit = p.metrics[mode]*(b.total/(b.total+increment))**(2 if mode==1 else 1)
        yield dict(case_id=case.id,method=method, cash_conserved=p.projection.residual==0,
                   scale_exact=scaled.projection.deltas==tuple(factor*x for x in p.projection.deltas)
                   and p.metrics==scaled.metrics, extra_cash_dominance=bigger.metrics[mode]<=normalized_limit,
                   objective_after=str(bigger.metrics[mode]), upper_bound=str(normalized_limit))


def legacy_probe():
    here = ROOT/"project/stage6/portfolio_feasibility"
    code = """
from types import SimpleNamespace
import json
from unittest.mock import patch
from allocation import Fees
from inputs import Tool
from maintenance import add_cash
tool = dict(r=Tool('R','r','ideal','E4','synthetic',()), b=Tool('B','b','ideal','E4','synthetic',()))
weights, existing = dict(r=.5,b=.5), dict(r=60,b=40)
with patch('allocation.Model.solve',return_value=SimpleNamespace(status=1,x=None,message='injected time limit before incumbent')) as actual:
    plan, holdings, cash, summary, detail = add_cash(weights,tool,existing,20,70,Fees(),'buy_only_milp')
print(json.dumps(dict(original_holdings=existing,old=20,received=70,expected=90,
                      returned=cash,status=plan.status,holdings=holdings,solver_calls=actual.call_count,
                      diagnostics=summary)))
"""
    result = subprocess.run([sys.executable,"-B","-c",code],cwd=here,
                            check=True,text=True,encoding="utf-8",capture_output=True)
    return json.loads(result.stdout)
