"""Execute the approved study after verification of the preregistration and sources."""
import argparse
from datetime import datetime
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import unittest
from zoneinfo import ZoneInfo

import pandas as pd

from src.config import ROOT

from .history import historical_outputs, relative_outputs
from .realistic import MONEY_TOL, RATIO_TOL, reality_outputs
from .synthetic import fixed_outputs

PREREG = '3ae89ef6b04e0f9e1e6a0773dd116ff634b2a81e'
LEGACY = ('stage5/portfolio_rebalancing/tests','tests','stage2/tests','tracker/tests','stage4/tests',
          'stage5/capital/tests','stage5/mechanism/tests','stage5/mechanism_supplement/tests','stage5/execution/tests',
          'stage5/execution_supplement/tests','stage5/portfolio_data/tests','stage5/portfolio_contract/tests',
          'stage5/portfolio_base/tests','stage5/portfolio_risk/tests')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_protected():
    found = {}
    for phase in ('portfolio_base','portfolio_risk','portfolio_rebalancing'):
        source = ROOT/'results_stage5'/phase
        record = json.loads((source/'manifest.json').read_text('utf-8'))
        entries = record['sha256'] if phase == 'portfolio_rebalancing' else record['output_sha256']
        for name,expected in entries.items():
            if digest(source/name)!=expected:
                raise ValueError(f'Frozen results differ: {phase}/{name}')
            found[f'{phase}/{name}']=expected
    from stage5.capital.market import verify_manifest
    frozen = verify_manifest()
    return dict(strategy=frozen['strategy_version'],source_snapshot=frozen['snapshot_id'],
                cutoff=frozen['data_cutoff_Asia_Shanghai'],frozen_input_files=frozen['frozen_input_files'],
                frozen_code=frozen['code_files_sha256'],protected_outputs=found)


def run_tests(out):
    tests = Path(__file__).parent
    with (out/'test_results.txt').open('w',encoding='utf-8') as log:
        log.write('===== New 5.4.5 verification =====\n')
        log.flush()
        result = unittest.TextTestRunner(log,verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromName('stage5.portfolio_stress.test_stress'))
        reality = unittest.TextTestRunner(log,verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromName('stage5.portfolio_stress.test_stress.RealityGateTests'))
        legacy_runs = []
        env = os.environ.copy()
        paths = [str(ROOT/'stage5'),str(ROOT)]
        if env.get('PYTHONPATH'):
            paths.append(env['PYTHONPATH'])
        env['PYTHONPATH'] = os.pathsep.join(paths)
        for directory in LEGACY:
            log.write(f'\n===== {directory} =====\n')
            completed = subprocess.run([sys.executable,'-B','-X','utf8','-m','unittest','discover','-s',directory,'-v'],
                                       cwd=ROOT,env=env,capture_output=True,text=True,encoding='utf-8')
            log.write(completed.stdout+completed.stderr)
            match = re.search(r'^Ran (\d+) tests?\b',completed.stderr,re.MULTILINE)
            legacy_runs.append(dict(directory=directory,tests=int(match[1]) if match else 0,passed=completed.returncode==0))
            log.flush()
        total = sum(x['tests'] for x in legacy_runs)
        old_ok = total==190 and all(x['passed'] for x in legacy_runs)
        log.write(f'\nNew tests: {result.testsRun}; passed: {result.testsRun-len(result.errors)-len(result.failures)}. '
                  f'Reality gate rerun: {reality.testsRun}; passed: {reality.wasSuccessful()}. '
                  f'Historical tests: {total}; all passed: {old_ok}.\n')
    non_real_failures=[case.id() for case,_ in result.failures+result.errors if 'RealityGateTests' not in case.id()]
    prior_execution=next(x for x in legacy_runs if x['directory']==LEGACY[0])
    gate = reality.wasSuccessful() and prior_execution['passed'] and prior_execution['tests']==23
    return dict(new_tests=result.testsRun,new_ok=result.wasSuccessful(), core_ok=not non_real_failures,
                gate_tests=reality.testsRun, reality_gate=gate, historical_tests=total, historical_ok=old_ok,
                historical_details=legacy_runs, code={p.name:digest(p) for p in sorted(tests.glob('*.py'))})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preregistration',required=True,choices=[PREREG])
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    out=args.out.resolve()
    if out.exists() and any(out.iterdir()):
        parser.error('Output must be new or empty.')
    out.mkdir(parents=True,exist_ok=True)
    for folder in ('historical','relative','synthetic','execution'):
        (out/folder).mkdir()
    start=datetime.now(ZoneInfo('Asia/Shanghai'))
    print('Verifying frozen inputs and testing before approved market calculations',flush=True)
    protected=verify_protected()
    validation=run_tests(out)
    if not validation['core_ok'] or not validation['historical_ok']:
        raise RuntimeError(f'Core tests or historical regression failed. See {out / "test_results.txt"}')
    print('Historical extreme windows and relative paths',flush=True)
    nav=historical_outputs(ROOT,out/'historical')
    relative_outputs(nav,out/'relative')
    print('Artificial fixed-share paths and block-order control',flush=True)
    fixed_outputs(out/'synthetic')
    status='blocked_by_independent_gate'
    if validation['reality_gate']:
        print('S4: gate passed; running bounded ledger comparisons',flush=True)
        try:
            reality_outputs(out/'execution')
            status='complete'
        except (ValueError, AssertionError, OSError) as exc:
            status=f'blocked_runtime_verification: {exc}'
    (out/'execution'/'status.json').write_text(json.dumps({'status':status},ensure_ascii=False,indent=2)+'\n','utf-8')
    if verify_protected()!=protected:
        raise AssertionError('Protected data changed during run.')
    end=datetime.now(ZoneInfo('Asia/Shanghai'))
    comparisons=(out/'execution'/'independent_checks.csv')
    input_files=['portfolio_base/calendar_and_marks.csv.gz','portfolio_base/etf_daily.csv.gz',
                 'portfolio_base/theory_daily.csv.gz','portfolio_risk/pnl_daily.csv.gz']
    manifest=dict(preregistration=args.preregistration,start_asia_shanghai=start.isoformat(),end_asia_shanghai=end.isoformat(),
                  **protected,actual_read_hashes={name:digest(ROOT/'results_stage5'/name) for name in input_files},
                  validation=validation, execution_status=status,money_abs_tolerance=MONEY_TOL,
                  ratio_abs_tolerance=RATIO_TOL,random_seed=None,python=platform.python_version(),
                  dependencies={p:version(p) for p in ('numpy','pandas','scipy','statsmodels','matplotlib')},
                  actual_s4_max_errors=(pd.read_csv(comparisons)[['independent_error','ledger_error','proportional_error']].abs().max().to_dict()
                                       if comparisons.exists() else None))
    (out/'experiment_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n','utf-8')
    (out/'run.log').write_text(f'{start.isoformat()} opened verified input and preregistration {args.preregistration}\n'
        f'Historical tests: {validation["historical_tests"]}; new tests: {validation["new_tests"]}; gate: {validation["reality_gate"]}\n'
        f'Historical, relative and fixed-hold scenarios completed. Realistic S4: {status}\n'
        f'{end.isoformat()} complete. Prior outputs matched: {len(protected["protected_outputs"])}.\n','utf-8')
    print(f'Complete: {out}; S4 {status}',flush=True)


if __name__=='__main__':
    main()
