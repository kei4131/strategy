"""Execute all C1 preregistered cases and write deterministic research evidence."""
import argparse
from collections import Counter
from contextlib import contextmanager
import csv
import gzip
import io
import itertools
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd
import scipy

from ..run_a import ROOT, digest, freeze_check
from .equivalence import checks
from .ledger import WEIGHT_EPS, opening, path
from .market import BRIDGES, RELEASE, RETURNS, SUPPORT, audited_markets
from .metrics import summarize
from .protocol import METHODS, SEED, plan_flows, registered


PRECOMMIT = "0d9d8f6f7892a9a180fdee3c8ed6e96061d5fd91"
BASE = "1da3e1cd4ccce8a38c67db4c94d01a2b0cd0faca"
DOCS = "06-第六阶段/6.3.5-C1/"
ARCHIVE = "06-第六阶段/历史档案/6.3.5-C1原始任务.md"
DAY_COLS = ("date","session","span_sessions","executable","value","nav","cash_flow_net",
            "historical_high","pre_flow_value","pooling_units","market_pnl","flow_in","flow_out",
            "free","strategic","locked","receivable","unconfirmed","l1","max_gap","equity",
            "minimum_extra_cash","waiting_cash_budget","residual",
            "dividend_value","growth_value","bond_value")
TRADE_COLS = ("date","executable","decision_date","decision_budget","queued","scheduled_maintenance",
              "execution_wait_sessions","executed","l1_before_trade","l1_after_trade","buy","sell",
              "buys","sells","strategic_move","turnover","dividend_trade_amount","growth_trade_amount",
              "bond_trade_amount")


def csv_write(file, rows):
    rows = list(rows)
    columns = tuple(dict.fromkeys(k for row in rows for k in row))
    with file.open("w",encoding="utf8",newline="") as stream:
        writer = csv.DictWriter(stream,columns,lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


@contextmanager
def gzip_text(path):
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="",fileobj=raw,mode="w",mtime=0,compresslevel=6) as gz:
            with io.TextIOWrapper(gz,encoding="utf8",newline="") as stream:
                yield stream


def regime_rules(market):
    levels = np.cumprod(np.array([np.ones(3)]+[tuple(1+r for r in p.returns)
                                               for p in market.points[1:]]),axis=0)
    lookup = {q.session:i for i,q in enumerate(market.points)}
    tests = {
        "red_up_10": lambda red,bond: red >= .10,
        "red_down_10": lambda red,bond: red <= -.10,
        "joint_negative": lambda red,bond: red <= -.10 and bond < 0,
    }
    result, summary = [],[]
    for name,test in tests.items():
        last = -1
        count = 0
        accepted = 0
        for i,p in enumerate(market.points):
            start = p.session - 20
            if start not in lookup:
                continue
            j = lookup[start]
            red,_,bond = levels[i]/levels[j]-1
            if test(red,bond):
                count += 1
                if start >= last:
                    result.append(dict(regime=name,window_start=market.points[j].day,window_end=p.day,
                                       earliest_index=j,latest_index=i,red=red,bond=bond))
                    last = p.session
                    accepted += 1
        summary.append(dict(regime=name,matching_windows=count,nonoverlapping_intervals=accepted,
                            grid="20 scheduled sessions; observed economic endpoints",selection="ex_post"))
    return result,summary


def scale_comparison(traces):
    result = []
    ref = {method:traces["H-main-monthly5pct",method] for method in METHODS}
    for capital in (500,100000):
        for method in METHODS:
            sequence = traces[f"H-scaled-{capital}",method]
            diffs = np.max(np.abs(sequence-ref[method]),axis=0)
            if max(diffs) > 1e-9:
                raise ArithmeticError("scale-equivalent path mismatch")
            result.append(dict(case=f"H-scaled-{capital}",method=method,reference="H-main-monthly5pct",
                               maximum_nav_gap=diffs[0],maximum_l1_gap=diffs[1],maximum_equity_gap=diffs[2]))
    return result


def main(output):
    output.mkdir(exist_ok=True,parents=True)
    if any(output.iterdir()):
        raise ValueError("C1 output must be empty")
    frozen = freeze_check()
    markets,audit,bridges = audited_markets()
    results,scenarios,flows,anomalies,regime_stats,operation,scale = [],[],[],[],[],[],{}
    launches,obs_count = 0,0
    main_regimes,regime_summary = regime_rules(markets["etf_main"])
    with gzip_text(output/"daily_paths.csv.gz") as stream:
        daily_writer = None
        for case in registered(markets):
            schedule = plan_flows(case)
            book,target = opening(case)
            scenarios.append(dict(case=case.id,configuration=case.config,layer=case.market.label,
                                  start=case.market.points[0].day,end=case.market.points[-1].day,
                                  initial=case.initial,state="|".join(map(str,book.holdings)),
                                  strategic=book.strategic,locked=book.locked,receivable=book.receivable,
                                  pending=book.pending,target="|".join(map(str,target)),flow=case.flow,
                                  scheduled_inflow=sum(v for v in schedule.values() if v>0),
                                  scheduled_outflow=-sum(v for v in schedule.values() if v<0),
                                  flow_count=len(schedule)))
            selectors = ("L0",) if case.flow == "none" else METHODS
            reference = None
            for method in selectors:
                rows,events,issues = path(case,method,scheduled=schedule)
                stats,water = summarize(rows,case)
                dimensions = dict(case=case.id,method=method,configuration=case.config,layer=case.market.label)
                results.append(dict(**dimensions,**stats))
                flows.extend(dict(**dimensions,**e) for e in events)
                anomalies.extend(dict(**dimensions,**e) for e in issues)
                operation.extend(dict(**dimensions,**{k:q[k] for k in TRADE_COLS})
                                 for q in rows if q["queued"] or q["orders"] or q["strategic_move"]
                                 or q["decision_date"])
                source = [(q["date"],q["flow_in"],q["flow_out"]) for q in rows]
                same = reference is None or reference == source
                reference = source if reference is None else reference
                if not same and case.id != "S-exit":
                    raise ArithmeticError(f"unpaired confirmed cash flow for {case.id}")
                if case.id == "S-exit":
                    anomalies.append(dict(**dimensions,date=rows[-1]["date"],reason="withdrawal_funded_by_free_cash",
                                          matches_L0_flow=same))
                if case.id.startswith("H-scaled-") or case.id == "H-main-monthly5pct":
                    scale[case.id,method] = np.array([(r["nav"],r["l1"],r["equity"]) for r in rows])
                if case.id == "H-main-monthly100":
                    for window in main_regimes:
                        j,k = window["earliest_index"],window["latest_index"]
                        partial = [r["nav"] for r in rows[j:k+1]]
                        peak = np.maximum.accumulate(partial)
                        regime_stats.append(dict(**dimensions,**window,
                                                 twr=partial[-1]/partial[0]-1,
                                                 mdd=float(np.min(np.array(partial)/peak-1))))
                daily = (dict(**dimensions,**{k:q[k] for k in DAY_COLS},drawdown=d)
                         for q,d in zip(rows,water,strict=True))
                first = next(daily)
                if daily_writer is None:
                    daily_writer = csv.DictWriter(stream,tuple(first),lineterminator="\n")
                    daily_writer.writeheader()
                daily_writer.writerows(itertools.chain((first,),daily))
                launches += 1
                obs_count += len(rows)
    failures = Counter(q["reason"] for q in anomalies)
    tables = {
        "scenario_matrix":scenarios, "performance":results, "cash_flow_events":flows,
        "maintenance_events":operation, "execution_exceptions":anomalies,
        "data_admission": [dict(config=x,proxy=y,layer=z,status=w) for x,y,z,w in SUPPORT],
        "timeline_audit":audit,"return_bridges":bridges, "market_regimes":regime_summary,
        "regime_observations":regime_stats, "b2_equivalence":checks(), "scaling":scale_comparison(scale),
        "frozen_check":frozen,
    }
    for name,rows in tables.items():
        csv_write(output/f"{name}.csv",rows)
    lines = [
        f"cases={len(scenarios)} runs={launches} observed_rows={obs_count} confirmed_or_requested_flows={len(flows)}",
        f"seed={SEED} b2_equivalence={len(tables['b2_equivalence'])} scaling={len(tables['scaling'])} frozen={len(frozen)}",
        f"gross_accounting_residual_max={max(r['max_abs_residual'] for r in results):.12g}",
        f"xirr_status={dict(sorted(Counter(r['mwr_status'] for r in results).items()))}",
        f"execution_diagnostics={dict(sorted(failures.items()))}",
        f"Python={platform.python_version()} pandas={pd.__version__} NumPy={np.__version__} SciPy={scipy.__version__}",
    ]
    (output/"run.log").write_text("\n".join(lines)+"\n",encoding="utf8")
    module = Path(__file__).resolve().parent
    context = [RETURNS,RELEASE,BRIDGES,ARCHIVE,DOCS+"实验预登记.md",
               "project/results_stage4/frozen_baseline.json",
               "project/results_stage6/multi_asset_data/sequence_metadata.csv",
               "project/stage5/portfolio_risk/pnl.py",
               "project/results_stage6/tool_selection/short_annual_audit.csv"]
    code = [*module.glob("*.py"),*module.parent.glob("*.py"),*(module.parent/"b2").glob("*.py")]
    manifest = dict(preregister_commit=PRECOMMIT,base_commit=BASE,seed=SEED,market_cutoff="2026-12-04",
                    archive_evidence_boundary="economic endpoints, synthetic execution, no product admission",
                    python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__,
                    pandas=pd.__version__,case_count=len(scenarios),runs=launches,points=obs_count,
                    inputs={x:digest(ROOT/x) for x in context},
                    code={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(code)},
                    outputs={p.name:digest(p) for p in sorted(output.iterdir())})
    (output/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(*lines,sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
