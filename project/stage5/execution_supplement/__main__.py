"""Run the six preregistered Stage 5.3-B studies from frozen inputs."""

import argparse
from hashlib import sha256
from importlib.metadata import version
from itertools import product
import json
import logging
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import pandas as pd

from src.config import ROOT
from stage5.capital.ledger import Tape
from stage5.capital.market import load_research_market, orders_for
from stage5.execution.engine import configured_orders, run
from stage5.execution.history import ENTRY_HORIZONS
from stage5.execution.stresses import DELAYS, DURATIONS, PRINCIPALS

from .audit import frozen_paths, overnight_attribution, recheck
from .entries import CAPITALS, METHODS, RATES, cash_setups, entry_setups, evaluate, grouped_entries
from .execution import PAIR_HORIZONS, TOLERANCES, cash_full_period, delay_experiments, stage_grid
from .ledger import simulate


def write_csv(path,table):
    codec = "utf-8" if path.suffix==".gz" else "utf-8-sig"
    options = dict(compression={"method":"gzip","mtime":0}) if path.suffix==".gz" else {}
    table.to_csv(path,index=False,encoding=codec,lineterminator="\n",**options)


def cash_by_entry(raw,ideal,plans,historical,entry):
    setups=cash_setups()
    additional,_=evaluate(raw,ideal,plans,historical,[x for x in setups if x.cash_rate])
    wanted=pd.DataFrame([x.columns() for x in setups if not x.cash_rate])
    keys=list(wanted.columns)
    zero=entry.merge(wanted,on=keys,validate="many_to_one")
    identity=["method","capital","minimum","origin","scheme","horizon"]
    paired=pd.concat([zero,additional],ignore_index=True)
    baseline=zero.set_index(identity).return_total
    paired["delta_vs_zero"]=paired.return_total-baseline.reindex(pd.MultiIndex.from_frame(paired[identity])).to_numpy()
    return grouped_entries(paired)


def core(output,rerun):
    log=logging.getLogger("execution_supplement")
    entered=perf_counter()
    raw_frame,adjusted,marks,manifest=load_research_market()
    unadjusted=Tape.read(raw_frame)
    adjusted=adjusted.assign(growth_split=1.,dividend_split=1.,growth_dividend=0.,dividend_dividend=0.)
    ideal=Tape.read(adjusted)
    plans={k:configured_orders(adjusted,v) for k,v in orders_for(adjusted,marks,manifest).items() if k in ("rotation_75","rotation_100")}
    frozen=frozen_paths(ideal,plans,manifest)
    (output/"frozen_validation.json").write_text(json.dumps(frozen,indent=2)+"\n","utf-8")
    targets=plans["rotation_75"]
    historical=run(ideal,targets)[0][["growth","dividend"]].to_numpy()
    def save(name,frame):
        write_csv(output/name,frame)
        log.info("saved %s: %s",name,len(frame))
    log.info("B1 realistic entry")
    entry,convergence=evaluate(unadjusted,ideal,targets,historical,entry_setups(),convergence=True)
    summary=grouped_entries(entry)
    save("realistic_entry_results.csv",entry)
    save("realistic_entry_summary.csv",summary)
    save("entry_convergence_comparison.csv",convergence)
    log.info("B2 cash accrual pairings")
    entry_cash=cash_by_entry(unadjusted,ideal,targets,historical,entry)
    full_cash=cash_full_period(unadjusted,ideal,targets)
    save("cash_yield_sensitivity.csv",entry_cash)
    save("cash_yield_full_period.csv",full_cash)
    log.info("B3/B5 rounding and paired paths")
    rounding,relative,paired,traces,daily,equivalent=stage_grid(unadjusted,ideal,targets,ideal.dates)
    save("rounding_execution_comparison.csv",rounding)
    save("relative_execution_path_risk.csv",relative)
    save("relative_execution_paths.csv.gz",daily)
    save("paired_event_execution_results.csv",paired)
    save("paired_event_paths.csv.gz",traces)
    log.info("B4 isolated and all-event delays")
    delays=delay_experiments(unadjusted,ideal,targets,simulate(ideal,targets))
    save("individual_event_delay.csv",delays)
    log.info("B6 original replay and overnight attribution")
    night,night_daily=overnight_attribution(ideal,targets)
    save("overnight_attribution_check.csv",night)
    save("overnight_attribution_daily.csv",night_daily)
    original=ROOT/"results_stage5/execution"
    audit=recheck(original,rerun,rounding,night,entry)
    save("original_execution_recheck.csv",audit)
    if not audit.passed.all():
        raise AssertionError(audit.loc[~audit.passed,["check","expected","computed"]].to_string(index=False))
    inputs = [original/"experiment_manifest.json",original/"frozen_validation.json",ROOT/"results_stage4/frozen_baseline.json"]
    stored=json.loads(inputs[0].read_text("utf-8"))
    digest=lambda path:sha256(path.read_bytes()).hexdigest()
    passport=dict(experiment_id="rotation-stage5.3-B-2026-12-05-v1",
        original_commit="608f1031828fdc695e745a77ea4a5b562cb069d4",
        preregistered_commit="4c512f91ef81bf42563933b19ddb3778b56b6b39",
        strategy=frozen["strategy"],cutoff=frozen["cutoff"],randomness=None,
        parameters=dict(horizons=ENTRY_HORIZONS,entry_notionals=CAPITALS,cash_annual_rates=RATES,
                        duration=DURATIONS,execution_notionals=PRINCIPALS,delays=DELAYS,event_pair_horizons=PAIR_HORIZONS,
                        acceptance_weight_pp=TOLERANCES,methods=METHODS,minimum_commissions=[0,1,5],
                        commission_bp=[3,65],slippage_bp=2,lot_size=100,annualization_sessions=252),
        freeze_input_hashes=stored["prior_data_and_code"],
        input_artifacts={p.relative_to(ROOT).as_posix():digest(p) for p in inputs},
        protected_digest={p.name:digest(p) for p in (Path(__file__).parent/"tests").glob("protected*.json")},
        source_code={p.name:digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
        counts=dict(entry=len(entry),entry_right_censored=int((~entry.complete).sum()),convergence=len(convergence),
                    cash=len(entry_cash),rounding=len(rounding),paired_event_rows=len(paired),delays_scenarios=int(delays.case.nunique()),
                    paired_event_censored=int((~paired.complete).sum()),independent_review_checks=len(audit)),
        historical_target_updates_overlap=not equivalent,elapsed_seconds_before_report=round(perf_counter()-entered,3),
        python=platform.python_version(),dependencies={name:version(name) for name in ("numpy","pandas","matplotlib","scipy","statsmodels")})
    (output/"experiment_manifest.json").write_text(json.dumps(passport,ensure_ascii=False,indent=2)+"\n","utf-8")
    from .report import render
    render(output,summary,convergence,entry_cash,full_cash,rounding,relative,paired,traces,daily,delays,night,audit,frozen)
    log.info("Completed all studies: %s",passport["counts"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--original-recheck",type=Path,help="Reuse an independent invocation of the unchanged original 5.3 CLI.")
    args=parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Use an empty output directory.")
    args.output.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(message)s",
        handlers=[logging.StreamHandler(),logging.FileHandler(args.output/"run.log",encoding="utf-8")])
    if args.original_recheck:
        core(args.output,args.original_recheck)
    else:
        with TemporaryDirectory(prefix="original-stage53-") as rerun:
            subprocess.run([sys.executable,"-B","-m","stage5.execution","--output",rerun],check=True)
            core(args.output,Path(rerun))


if __name__=="__main__":
    main()
