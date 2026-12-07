"""Run the B1 snapshot, produce exact plans, and cross-check bounded cases."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import scipy

from ..run_a import csv_write, digest, freeze_check
from ..state import Q, deviations
from . import mip, oracle, scenarios
from .planner import METHODS, make_plan

ROOT=scenarios.ROOT
START="406bb445e55a21bedb472a1122e33f851bcd19dd"
REVIEW="5578bddb281ca1ead50cfaeb89540e49139078c4"
FRONTIER_CASES={"E04-Z","E04-F","E04-C","V-dual","V-three","V-proxy-gap","V-tolerance","K020-5","K100-1"}
EXPECTED_FAULT={
    "error":"solver_failure","timeout_empty":"time_limit_no_incumbent","timeout_valid":"time_limit_incumbent",
    "overspend":"invalid_candidate_retained","precision":"invalid_candidate_retained","unexpected":"internal_error",
}


def injected(c,method):
    args=(c.state,c.target,c.tools,c.authority,method)
    if method!="R5" or not c.fault:
        return make_plan(*args)
    if c.fault=="overspend":
        # Gross 40 is permitted by the apparent budget; the minimum fee makes it invalid.
        with patch.object(mip,"choose",return_value=("optimal_proxy",(2,0,0),{"injection":"gross_only"})):
            return make_plan(*args)
    def solve(*a,**kw):
        if c.fault=="unexpected":
            raise KeyError("synthetic programming error")
        if c.fault in ("error","timeout_empty"):
            return SimpleNamespace(status=4 if c.fault=="error" else 1,x=None,fun=None,message="injected solver response")
        outcome=mip.milp(*a,**kw)
        if outcome.x is None:
            raise AssertionError("Fixture requires an actual feasible incumbent")
        if c.fault=="timeout_valid":
            outcome.status=1
            outcome.message="injected limit imposed on actual valid incumbent"
        else:
            outcome.x[0]+=.5
            outcome.message="injected half-unit corruption"
        return outcome
    return make_plan(*args,solve=solve)


def pct(x,d):
    return float(x/d) if d else None


def metric_cols(tag,metrics):
    return {f"{tag}_{field}":float(val) if val is not None else None
            for field,val in zip(("l1","l2_squared","linf"),metrics or (None,)*3,strict=True)}


def lines(case,plan):
    r=dict(id=case.id,parent=case.parent,method=plan.method,status=plan.status,reason=plan.reason,
           original_preserved=plan.original==case.state,configured_budget=case.authority.budget,
           fault=case.fault if plan.method=="R5" else "",
           valid_simulated_ticket_vector=plan.status not in {"invalid_input","invalid_method","missing_budget","invalid_budget",
                    "time_limit_no_incumbent","solver_failure","invalid_candidate_retained","internal_error","sales_gate_closed"})
    r.update(plan.audit or {})
    c,p=plan.context,plan.projection
    if c is None:
        return r,[]
    b=c.basis
    before=deviations(b.targetable,b.free+b.restricted,b.weights,b.total)
    expense=p.fees+p.price_loss
    r.update(dict(total_before=b.total,total_after=p.total,free_before=b.free,free_after=p.free,
                  budget=b.budget,pending=b.pending,locked=b.locked,receivable=b.receivable,
                  old_available=b.old,new_available=b.received,
                  old_used=p.old_used,new_used=p.new_used,strategic_transfer=p.transfer,
                  modeled_fees=p.fees,modeled_slippage=p.price_loss,all_costs=expense,
                  cost_over_initial=pct(expense,b.total),cost_over_budget=pct(expense,b.budget),
                  total_gross_purchases=sum(t.gross for t in p.tickets if t.direction=="buy"),
                  gross_sales=sum(t.gross for t in p.tickets if t.direction=="sell"),
                  acquired_asset_value=sum(t.value for t in p.tickets if t.direction=="buy"),
                  paid=p.paid,proceeds=p.proceeds,budget_used=p.budget_used,
                  budget_utilization=pct(p.budget_used,b.budget),nonzero_security_plans=len(p.tickets),
                  l1_improvement=float(before[0]-p.metrics[0]) if before is not None and p.metrics is not None else None,
                  exact_target=not any(p.metrics) if p.metrics is not None else None,
                  proxy_l1=float(p.proxy) if p.proxy is not None else None,
                  residual=p.residual,**metric_cols("before",before),**metric_cols("after",p.metrics)))
    ticket_lookup={t.asset:t for t in p.tickets}
    specs={t.asset:t for t in case.tools}
    details=[]
    for asset, old, new, w, n in zip((*b.assets,"@strategic","@outside_target"),
                                    (*b.values,b.strategic,b.free+b.restricted),
                                    (*p.holdings,p.strategic,p.free+b.restricted),
                                    (*b.weights,0),(*p.vector,0),strict=True):
        ticket=ticket_lookup.get(asset)
        tool=specs.get(asset)
        detail=dict(id=case.id,method=plan.method,asset=asset,step_number=n,
                    code=tool.code if tool else "",channel=tool.channel if tool else "",
                    share_or_amount_step=tool.step if tool else "",availability=tool.availability if tool else "",
                    old_book_value=old,post_book_value=new,target_weight=w,
                    actual_weight=pct(new,p.total),target_post_value=w*p.total,delta_value=new-old)
        if ticket:
            detail.update(asdict(ticket))
        details.append(detail)
    return r,details


def alternative_row(a,c,tag):
    return dict(id=c.id,label=tag,vector=",".join(map(str,a.vector)),l1=float(a.l1),l2_squared=float(a.l2),
                linf=float(a.linf),proxy=float(a.proxy),fee_and_slippage=a.costs,plans=a.orders,
                cash_used=a.paid,cash_remaining=a.free)


def verify_enum(c,plan):
    domain,choices=oracle.enumerate_alternatives(plan.context)
    if not choices:
        return dict(id=c.id,domain=domain,status="not_enumerated"),[],[]
    limit=min(a.proxy for a in choices)
    actual=min(a.l1 for a in choices)
    p=plan.projection
    exact=next((a for a in choices if a.vector==p.vector),None)
    gap=abs(p.proxy-limit)
    matching=bool(exact and (exact.l1, exact.l2,exact.linf)==p.metrics and exact.costs==p.fees+p.price_loss
                  and exact.free==p.free)
    tolerance=Q(str(mip.TIE_CNY))/plan.context.basis.total
    proxy_pass=gap<=tolerance
    summary=dict(id=c.id,domain=domain,feasible=len(choices),status="passed" if matching and proxy_pass else "mismatch",
                 integer_plan_agrees=matching,proxy_gap=float(gap),proxy_tolerance=float(tolerance),
                 best_proxy=float(limit),r5_true_l1=float(p.metrics[0]),true_optimum=float(actual),
                 actual_l1_penalty=float(p.metrics[0]-actual),
                 r5_vector=",".join(map(str,p.vector)), best_actual_vector=",".join(map(str,
                   min(choices,key=lambda a:(a.l1,a.costs,a.orders,a.vector)).vector)))
    if c.id in FRONTIER_CASES:
        return summary,[alternative_row(a,c,tag) for tag,a in oracle.selected(choices)],[
            alternative_row(a,c,"frontier") for a in oracle.frontier(choices)]
    return summary,[],[]


def run(output):
    frozen=freeze_check()
    output.mkdir(parents=True,exist_ok=True)
    cases=scenarios.registered()
    sample=list(scenarios.synthetic())
    matrix,plans,tickets,checks,frontiers,tradeoffs,faults,unscheduled=[],[],[],[],[],[],[],[]
    for case in cases:
        matrix.append(dict(id=case.id,parent=case.parent,description=case.detail,enums=case.enumerate_all,
                           budget=case.authority.budget,channels="+".join(sorted(set(t.channel for t in case.tools))),
                           fault=case.fault))
        for method in METHODS:
            plan=injected(case,method)
            r,d=lines(case,plan)
            plans.append(r)
            tickets.extend(d)
            if case.enumerate_all and method=="R5":
                audit,alts,fr=verify_enum(case,plan)
                checks.append(audit)
                tradeoffs.extend(alts)
                frontiers.extend(fr)
            if case.fault and method=="R5":
                p=plan.projection
                expected=EXPECTED_FAULT[case.fault]
                held=not any(p.vector) and p.free==plan.context.basis.free if p else False
                good=plan.status==expected and p is not None and p.residual==0 and (
                    held or case.fault=="timeout_valid" and bool(p.tickets))
                faults.append(dict(id=case.id,expected=expected,status=plan.status,original_preserved=plan.original is case.state,
                                   confirmed_cash_before=plan.context.basis.free,free_after=p.free,tickets=len(p.tickets),
                                   held=held,passed=good,**(plan.audit or {})))
            if not case.fault and plan.status in ("internal_error","invalid_candidate_retained","solver_failure","time_limit_no_incumbent"):
                unscheduled.append(r)
    for case in sample:
        plan=injected(case,"R5")
        audit,_,_=verify_enum(case,plan)
        checks.append(audit)
    sensitivity=[row for row in plans if row["id"].startswith("K")]
    files=dict(scenario_matrix=matrix,method_comparison=plans,asset_plan_details=tickets,
               sensitivity=sensitivity,complete_enum_audit=checks,pareto_frontier=frontiers,
               selected_tradeoffs=tradeoffs,failure_checks=faults,unexpected_failures=unscheduled,
               frozen_hashes=frozen)
    for name, rows in files.items():
        csv_write(output/(name+".csv"),rows if rows else [{"status":"none"}])
    (output/"scenario_inputs.json").write_text(json.dumps([asdict(c) for c in cases+sample],
                                                 ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
    max_difference=max((r.get("actual_l1_penalty",0.) for r in checks),default=0)
    mismatches=[r for r in checks if r["status"]!="passed"]
    notes=(f"registered {len(cases)}; methods {len(plans)}; detail rows {len(tickets)}; seed {scenarios.SEED}; synthetic {len(sample)}\n"
           f"complete enumerations {len(checks)}; mismatches {len(mismatches)}; maximum actual L1 proxy penalty {max_difference:.12g}\n"
           f"fault branches {len(faults)}; passed {sum(x['passed'] for x in faults)}; unsolicited solver or program failures {len(unscheduled)}\n"
           f"exact economic reconciliation for {sum(r.get('residual')==0 for r in plans)} verified state projections; frozen match {len(frozen)}\n"
           f"frontier rows {len(frontiers)}; selected tradeoff rows {len(tradeoffs)}; sensitivity rows {len(sensitivity)}\n")
    (output/"run.log").write_text(notes,encoding="utf-8")
    print(notes,end="")
    output_names=sorted([*(name+".csv" for name in files),"scenario_inputs.json","run.log"])
    inputs=[*sorted(Path(__file__).parent.glob("*.py")),scenarios.D_SOURCE,scenarios.POINT_SOURCE,
            ROOT/"project/results_stage4/frozen_baseline.json",
            *(ROOT/"project/stage6/portfolio_maintenance"/f for f in ("state.py","engine.py","scenarios.py","run_a.py")),
            ROOT/"06-第六阶段/6.3.5-B1/实验预登记.md",
            ROOT/"06-第六阶段/历史档案/6.3.5-B1原始任务.md"]
    m=dict(research="6.3.5-B1",review_base=REVIEW,preregistration=START,
           data_quote_date="2026-12-04",holdings_are_synthetic=True,seed=scenarios.SEED,
           enum_cap=scenarios.ENUM_CAP,accounting="Fraction exact; fund gross step; no cent rounding of model costs",
           python=sys.version.split()[0],numpy=np.__version__,scipy=scipy.__version__,solver="HiGHS via scipy.optimize.milp",
           seconds_per_mip=mip.TIME_LIMIT,tie_tolerance_cny=mip.TIE_CNY,integrality_tolerance=mip.INTEGER_TOL,
           files={p:digest(output/p) for p in output_names},
           inputs={p.relative_to(ROOT).as_posix():digest(p) for p in inputs})
    (output/"manifest.json").write_text(json.dumps(m,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if mismatches or unscheduled or not all(row["passed"] for row in faults):
        raise ValueError("Investigate output mismatches or unexpected failed plans")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    run(parser.parse_args().output)
