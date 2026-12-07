"""Evidence maps retain identifiers and original result units."""
import pandas as pd
from .protocol import CAPITALS


def feasibility(d):
    path="project/results_stage6/portfolio_feasibility/portfolios.csv.gz"
    grid=d.tracked(path,low_memory=False)
    cols=["scenario_id","case","capital","target","system","method","scope","real_account_status",
          "cash_ratio","l1_error","coverage_count","target_count","orders","channels","fee_rules",
          "buy_fee","modeled_cycle_cost","unresolved_conditions"]
    mask=(grid.capital.isin(CAPITALS)&grid.target.isin(["T2","T3","T6","T7"])&
          grid["method"].eq("min_error")&
          (grid["case"].eq("core")&grid.system.isin(["etf","mixed"]) |
           grid["case"].isin(["low_fee","high_fee"])&grid.system.eq("etf")&grid.target.eq("T3")))
    f=grid.loc[mask,cols].copy()
    f["basis"]="fixed quote snapshot 2026-12-04; modeled; no permanent threshold"
    f["source"]=path
    path2="project/results_stage6/portfolio_feasibility/tool_evidence.csv"
    t=d.tracked(path2,dtype={"code":str})
    t=t.loc[t.code.isin(["159915","512890","511010","518880","513500","007364","510300"])].copy()
    t["illustrative_one_lot_gross"]=t.price.where(t.kind.eq("etf"))*100
    t["mapping_source"]=path2
    return f,t


def execution(d):
    p1="project/results_stage5/execution_supplement/individual_event_delay.csv"
    t=d.tracked(p1)
    out=[]
    for q in t.loc[t["group"].eq("single")].itertuples():
        out.append(dict(test=f"single sleeve {q.delay}-session delay",prior_id=q.case,horizon="original full sleeve",
                        metric="cagr_delta",value=q.cagr_delta,trade_date=q.original_date,source=p1,
                        applicability="single sleeve only; no R2/R4 CAGR scaling"))
    p2="project/results_stage5/execution_supplement/paired_event_execution_results.csv"
    t=d.tracked(p2)
    for q in t.loc[t.capital.eq(10000)&t.minimum.eq(5)&t.duration.eq(5)&t.window.eq("60")&
                   t.policy.eq("lock")&t.method.eq("down")&t.cash_rate.eq(0)].itertuples():
        out.append(dict(test="partial execution with floor",prior_id=f"{q.event}:10000/5/5/lock/down",
                        horizon="60 sessions",metric="relative_nav_end",value=q.q_final,trade_date=q.event,source=p2,
                        applicability="single sleeve, integer path; no R2/R4 portfolio CAGR scaling"))
    p3="project/results_stage5/execution/signal_error_stress.csv"
    errors=d.tracked(p3)
    return (pd.DataFrame(out),errors.assign(source=p3,applicability="earlier single sleeve; no CAGR scaling"))


def real_portfolio(d):
    path="project/results_stage5/portfolio_rebalancing/cases.csv"
    x=d.tracked(path,low_memory=False)
    cols=["case_id","capital","basis","group","rule","mode","minimum","family","cash_average",
          "actual_equity_average","bond_first","initial_debt_cash_blocked","orders","fees","external_unmet","mdd","cagr"]
    active=x.group.isin(["A","C","E"])
    keep=(x.family.eq("ideal")&x.basis.eq("economic")&x.rule.isin(["R0","R2"]) |
          x.family.eq("integer")&x.capital.isin(CAPITALS)&x.rule.eq("R0")&x.minimum.eq(5))
    x=x.loc[active&keep,cols].copy()
    x["comparison_scope"]="5.4.4 A/C/E map to R0/R2/R4 at initial module budgets; other mechanisms remain separate"
    x["source"]=path
    flow_src="project/results_stage5/portfolio_rebalancing/funding_vs_control.csv"
    flow=d.tracked(flow_src)
    # Keep a small deterministic set of earlier examples in addition to the linked table.
    flow=flow.iloc[:12].copy()
    flow["source"]=flow_src
    stress_src="project/results_stage5/portfolio_stress/execution/paired_differences.csv"
    stress=d.tracked(stress_src).query("group in ['C','E'] and variant in ['fee','lock','combined','fault']")
    return x,flow,stress.assign(source=stress_src)
