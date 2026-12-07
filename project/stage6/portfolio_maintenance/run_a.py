"""Produce deterministic, independent A-only research artifacts."""
import argparse
import csv
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import scipy

from .audit import ROOT, legacy_probe, properties, verify_objective
from .engine import M4, METHODS, SolverFailure, exact_buy_only, make_plan, minimum_new
from .scenarios import N_RANDOM, SEED, definitions, synthetic
from .state import IDLE, STRATEGIC, deviations


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze_check():
    path = ROOT/"project/results_stage4/frozen_baseline.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    if spec["strategy_version"] != "rotation-75-stage3-frozen-v1":
        raise ValueError("Unexpected frozen strategy identifier")
    frozen = {f"project/runtime/snapshots/{spec['snapshot_id']}/data/{name}":sha
              for name,sha in spec["frozen_input_files"].items()}
    for group in ("code_files_sha256","stage4_files_sha256"):
        frozen.update({"project/"+name:sha for name,sha in spec[group].items()})
    checks = []
    for relative, expected in sorted(frozen.items()):
        actual = digest(ROOT/relative)
        checks.append(dict(path=relative, expected=expected, actual=actual, match=actual==expected))
    if len(checks)!=27 or not all(row["match"] for row in checks):
        raise ValueError("Frozen file protection failed")
    return checks


def csv_write(path, rows):
    data = list(rows)
    columns = dict.fromkeys(k for row in data for k in row)
    with path.open("w",encoding="utf-8-sig",newline="") as file:
        writer = csv.DictWriter(file,fieldnames=list(columns),lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)


def fault(*_):
    raise SolverFailure("controlled synthetic solver failure")


def gap_fields(name, values):
    if values is None:
        return dict.fromkeys([f"{name}_{key}" for key in ("l1","l2_squared","linf")])
    return {f"{name}_{key}":float(v) for key,v in zip(("l1","l2_squared","linf"), values, strict=True)}


def result_rows(case, plan):
    row = dict(case_id=case.id, method=plan.method,status=plan.status,reason=plan.reason,
               original_retained=plan.original is case.state)
    b, p = plan.basis, plan.projection
    if b is None:
        return row, []
    full = exact_buy_only(b)
    objective = {"M4_L1":0,"M4_L2":1,"M4_Linf":2}.get(plan.method)
    row.update(dict(economic_value_before=b.total,economic_value_after=sum(p.after)+p.free+b.restricted,
                    old_available=b.old,received_available=b.received,budget=b.budget,
                    strategic_before=b.strategic,strategic_after=p.after[-1],restricted=b.restricted,
                    locked=b.locked,receivable=b.receivable,pending_excluded=b.pending,
                    old_used=p.used_old,received_used=p.used_received,
                    old_remaining=b.old-p.used_old,received_remaining=b.received-p.used_received,
                    net_release_to_free=p.free-(b.free-p.used_old-p.used_received),
                    free_before=b.free,free_after=p.free,buy_total=p.buy,sell_total=p.sell,
                    strategic_transfer=p.transfer,nonzero_asset_plans=p.orders,residual=p.residual,
                    free_utilization=float((b.free-p.free)/b.free) if b.free else None,
                    exact_buy_only_reachable=full,exact_achieved=bool(plan.metrics is not None and not any(plan.metrics)),
                    min_additional_cash_if_all_free_authorized=minimum_new(b),
                    zero_total_metrics_undefined=not bool(b.total),
                    model_objective_exact=str(plan.metrics[objective]) if plan.metrics is not None and objective is not None else None,
                    **gap_fields("before",deviations(b.targetable,b.free+b.restricted,b.weights,b.total)),
                    **gap_fields("after",plan.metrics)))
    detail = []
    codes = (*b.assets,STRATEGIC,IDLE)
    prior = (*b.targetable,b.free+b.restricted)
    after = (*p.after,p.free+b.restricted)
    weights = (*b.weights,0)
    for i, (code,v,new,w) in enumerate(zip(codes,prior,after,weights,strict=True)):
        is_asset = i<len(b.assets)
        price = b.marks[i] if is_asset else None
        detail.append(dict(case_id=case.id,method=plan.method,dimension=code,initial_amount=v,
                           target_weight=w,target_amount=b.total*w, planned_amount_delta=new-v,
                           simulated_amount_after=new,target_deviation_before=v-b.total*w,
                           target_deviation_after=new-b.total*w,
                           price=price,old_units=b.units[i] if is_asset else None,
                           simulated_units=new/price if is_asset else None,
                           asset_order_candidate=is_asset and new!=v))
    return row, detail


def execute(output):
    output.mkdir(parents=True,exist_ok=True)
    freeze = freeze_check()
    matrix = definitions()
    rows, detail, checks, robustness, failures = [], [], [], [], []
    for c in matrix:
        opts = {"optimizer":fault} if c.fault else {}
        for method in METHODS:
            plan = make_plan(c.state,c.target,method,c.budget,**opts)
            row, children = result_rows(c,plan)
            rows.append(row)
            detail.extend(children)
            if plan.status in ("invalid_input","failed_retained","no_budget"):
                failures.append(row)
            if method in M4:
                checks.append(dict(case_id=c.id,method=method,scope="registered",**verify_objective(plan)))
    for c in synthetic():
        robustness.extend(properties(c))
        for method in M4:
            plan = make_plan(c.state,c.target,method,c.budget)
            checks.append(dict(case_id=c.id,method=method,scope="randomized",**verify_objective(plan)))
    older = legacy_probe()
    recovered = next(r for r in failures if r["case_id"]=="E14" and r["method"]=="M4_L1")
    failure_comparison = dict(legacy=older, validated_new=dict(status=recovered["status"],
                              free_before=str(recovered["free_before"]),free_after=str(recovered["free_after"]),
                              residual=str(recovered["residual"])), treatment="isolated; legacy code and outputs unchanged")
    (output/"scenario_inputs.json").write_text(json.dumps([asdict(c) for c in matrix],indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    (output/"legacy_failure.json").write_text(json.dumps(failure_comparison,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    matrix_rows=[dict(id=c.id,title=c.title,assets=",".join(a for a,_ in c.target.weights),budget=c.budget,
                      fault=c.fault) for c in matrix]
    files = {"scenario_matrix.csv":matrix_rows,"method_comparison.csv":rows,"asset_allocations.csv":detail,
             "independent_optimization.csv":checks,"synthetic_properties.csv":robustness,
             "failed_and_held.csv":failures,"frozen_hashes.csv":freeze}
    for filename,result in files.items():
        csv_write(output/filename,result)
    disagreements = [r for r in checks if r["status"]=="disagreement"]
    missed = [r for r in robustness if not(r["cash_conserved"] and r["scale_exact"] and r["extra_cash_dominance"])]
    accepted = [r for r in checks if r["status"]=="passed"]
    if not (older["status"]=="time_limit_no_solution" and older["returned"]==20 and older["expected"]==90):
        raise ValueError("Legacy minimal reproducer changed")
    if not (recovered["free_before"]==recovered["free_after"]==90 and recovered["residual"]==0):
        raise ValueError("Incoming confirmed funds were not preserved")
    log = (f"registered scenarios {len(matrix)}, method rows {len(rows)}, asset dimension rows {len(detail)}\n"
           f"fixed seed {SEED}; synthetic cases {N_RANDOM}; property rows {len(robustness)}; failed properties {len(missed)}\n"
           f"independent optimality checks passed {len(accepted)}; invalid/failed/undefined skipped {len(checks)-len(accepted)-len(disagreements)}; disagreements {len(disagreements)}\n"
           f"worst independent objective absolute gap {max([r['difference'] for r in accepted],default=0):.14g}\n"
           f"frozen SHA-256 match {len(freeze)}; legacy failure retained {older['returned']} vs expected {older['expected']}; new retained {recovered['free_after']}\n")
    (output/"run.log").write_text(log,encoding="utf-8")
    print(log,end="")
    inputs = [*sorted(Path(__file__).parent.glob("*.py")),
              ROOT/"project/results_stage4/frozen_baseline.json",
              ROOT/"project/stage5/portfolio_contract/ledger.py",
              ROOT/"project/stage6/tool_selection/costs.py",
              *(ROOT/"project/stage6/portfolio_feasibility"/n for n in ("maintenance.py","allocation.py","metrics.py","inputs.py")),
              ROOT/"project/stage6/capital_feasibility/run.py",
              ROOT/"06-第六阶段/6.3.5-A/实验预登记.md",
              ROOT/"06-第六阶段/历史档案/6.3.5-A原始任务.md"]
    published = sorted([*files,"scenario_inputs.json","legacy_failure.json","run.log"])
    manifest = dict(research="6.3.5-A",historical_experiment=False,review_base="d73e1b08d2c19864fb501a8b0bc4f7532434e53c",
                    preregistration="d3072cc7c0a4fc3d8bf461637876dcc715f666ba",seed=SEED,synthetic_cases=N_RANDOM,
                    arithmetic="fractions.Fraction exact",objective_tolerance=1e-8,monetary_tolerance=0,
                    versions=dict(python=sys.version.split()[0],numpy=np.__version__,scipy=scipy.__version__,
                                  linear_solver="HiGHS bundled in SciPy",quadratic_solver="SLSQP"),
                    input_sha256={p.relative_to(ROOT).as_posix():digest(p) for p in inputs},
                    result_sha256={name:digest(output/name) for name in published})
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    if disagreements or missed:
        raise ValueError("At least one independent optimization or property check failed; see output")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    execute(parser.parse_args().output)
