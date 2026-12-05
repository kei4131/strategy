"""Fixed execution, single-event delays and paired historical paths."""

from itertools import product

import numpy as np
import pandas as pd

from stage5.execution.history import stats
from stage5.execution.stresses import DELAYS, DURATIONS, PRINCIPALS
from .entries import METHODS, RATES, Setup
from .ledger import simulate, weight_error

POLICIES = ("lock","replace")
TOLERANCES = (1,5,10)
PAIR_HORIZONS = (20,60,120)


def execute_delays(tape, commands, offsets):
    """Materialize execution only when no later confirmation was already known at that open."""
    items = sorted(commands.items())
    open_sessions = np.flatnonzero(tape.tradable)
    order = {}
    ledger = {}
    for i,(j,target) in enumerate(items):
        shift = offsets.get(j,0)
        index = np.searchsorted(open_sessions,j)+shift
        due = int(open_sessions[index]) if index<len(open_sessions) else None
        successor = items[i+1][1].signal if i+1<len(items) else None
        if shift and successor is not None and (due is None or successor<due):
            status = "superseded"
        elif due is None:
            status = "past_sample_end"
        else:
            status = "executed"
            if due in order:
                raise ValueError("Conflicting opening plans")
            order[due] = target
        ledger[j] = (status,due if status=="executed" else None)
    return order,ledger


def longest_under_one(q):
    good = np.flatnonzero(np.r_[True,q>=1-1e-12,True])
    return int(np.diff(good).max()-1)


def relative_metrics(q):
    if not len(q):
        raise ValueError("Relative path is empty")
    peaks = np.maximum.accumulate(np.r_[1.,q])[1:]
    return dict(q_min=q.min(),q_max=q.max(),q_final=q[-1],
                worst_relative_loss=min(0.,q.min()-1),
                best_relative_gain=max(0.,q.max()-1),
                relative_mdd=(q/peaks-1).min(),time_behind=int((q<1-1e-12).sum()),
                longest_behind=longest_under_one(q))


def delay_experiments(raw, ideal, commands, immediate):
    experiments = [(j,d) for j,d in product(sorted(commands),DELAYS)]+[(None,d) for d in DELAYS]
    rows = []
    for event,delay in experiments:
        chosen = list(sorted(commands)) if event is None else [event]
        shifted, journal = execute_delays(ideal,commands,dict.fromkeys(chosen,delay))
        replay = simulate(ideal,shifted)
        q = replay.nav/immediate.nav
        numbers = stats(replay.nav)
        baseline = stats(immediate.nav)
        case = f"all_{delay}" if event is None else f"{ideal.dates[event].date()}_plus_{delay}"
        for anchor in chosen:
            status,filled = journal[anchor]
            r = {}
            if filled is not None:
                adjusted_change = ideal.opens[filled]/ideal.opens[anchor]-1
                raw_change = raw.opens[filled]/raw.opens[anchor]-1
                asset = int(commands[anchor].dividend>commands[anchor].growth)
                r.update(execution_date=raw.dates[filled],
                    actual_trading_delay=int(ideal.tradable[anchor+1:filled+1].sum()),
                    actual_session_delay=filled-anchor,
                    price_growth_raw_original=raw.opens[anchor,0],price_dividend_raw_original=raw.opens[anchor,1],
                    price_growth_raw_new=raw.opens[filled,0],price_dividend_raw_new=raw.opens[filled,1],
                    price_growth_raw_change=raw_change[0],price_dividend_raw_change=raw_change[1],
                    target_asset_adjusted_change=adjusted_change[asset],
                    target_relative_adjusted_change=(1+adjusted_change[asset])/(1+adjusted_change[1-asset])-1,
                    delay_window_min_q=q[anchor:filled+1].min())
            rows.append(dict(case=case,group="all" if event is None else "single",delay=delay,
                original_date=raw.dates[anchor],target=commands[anchor].label,status=status,
                ending_nav=replay.nav[-1],ending_nav_delta=replay.nav[-1]-immediate.nav[-1],
                cagr_delta=numbers["cagr"]-baseline["cagr"],mdd_delta=numbers["mdd"]-baseline["mdd"],
                **relative_metrics(q),**r))
    return pd.DataFrame(rows)


def configuration_grid():
    fees = ((0,3),(1,3),(5,3),(0,65))
    return [Setup(c,m,method,b) for c,(m,b),method in product(PRINCIPALS,fees,METHODS)]


def summarize_ledger(ledger, capital):
    steps = ledger.steps
    terminals = [s for s in steps if s["complete"]]
    errors = [s["error"] for s in steps]
    cash = (ledger.cash/ledger.nav).mean()
    out = dict(**stats(ledger.nav,capital),legs=sum(s["legs"] for s in steps),
               zero_steps=sum(s["legs"]==0 for s in steps),
               planned_completions=len(terminals),commission=ledger.commission.sum(),
               slippage=ledger.slippage.sum(),idle_cash=cash,utilization=1-cash,
               mean_path_error=np.mean(errors),max_path_error=max(errors,default=np.nan),
               max_terminal_error=max((s["error"] for s in terminals),default=np.nan))
    out.update({f"complete_within_{n}pp":sum(s["error"]<=n/100+1e-12 for s in terminals) for n in TOLERANCES})
    return out


def stage_grid(raw, ideal, plans, dates):
    models = configuration_grid()+[Setup(100000,0,"ideal",commission_bp=b) for b in (3,65)]
    gaps = np.diff(np.searchsorted(np.flatnonzero(raw.tradable),sorted(plans)))
    comparable = bool(np.all(gaps>=max(DURATIONS)))
    rows, relative, pairs, traces, full_paths = [],[],[],[],[]
    for setup in models:
        tape = ideal if setup.method=="ideal" else raw
        scenario = f"{setup.method}-{setup.capital}-{setup.minimum}-{setup.commission_bp}"
        once = simulate(tape,plans,**setup.args())
        baseline = stats(once.nav,setup.capital)
        for length in DURATIONS:
            for policy in POLICIES:
                if policy=="lock" or not comparable:
                    curve = once if length==1 else simulate(tape,plans,duration=length,policy=policy,**setup.args())
                case = f"{scenario}-{length}-{policy}"
                meta = dict(**setup.columns(),case=case,duration=length,policy=policy)
                q = curve.nav/once.nav
                current = summarize_ledger(curve,setup.capital)
                rows.append(dict(**meta,**current,
                    delta_return_vs_once=current["return_total"]-baseline["return_total"],
                    delta_cagr_vs_once=current["cagr"]-baseline["cagr"],
                    delta_mdd_vs_once=current["mdd"]-baseline["mdd"]))
                relative.append(dict(**meta,**relative_metrics(q)))
                # Equivalent policies share a stored curve, with the canonical path identified in the index.
                relative[-1]["curve_id"] = f"{scenario}-{length}-lock" if comparable else case
                if not comparable or policy=="lock":
                    full_paths.append(pd.DataFrame(dict(curve_id=case,date=dates,q=q)))
        for anchor in sorted(plans):
            stop = min(len(dates),anchor+max(PAIR_HORIZONS))
            clone = (once.shares[anchor-1],once.cash[anchor-1]) if anchor else (np.zeros(2),float(setup.capital))
            active = {i:v for i,v in plans.items() if anchor<=i<stop}
            options = dict(start=anchor,stop=stop,opening_state=clone,**setup.args())
            ref = simulate(tape,active,**options)
            np.testing.assert_allclose(ref.nav,once.nav[anchor:stop],rtol=1e-11,atol=1e-7)
            for length in DURATIONS[1:]:
                for policy in POLICIES:
                    if policy=="lock" or not comparable:
                        trial = simulate(tape,active,duration=length,policy=policy,**options)
                        evaluated, trajectory = event_pair(tape,plans[anchor],anchor,length,ref,trial)
                    meta = dict(**setup.columns(),event=dates[anchor],duration=length,policy=policy,
                        opening_growth_shares=clone[0][0],opening_dividend_shares=clone[0][1],opening_cash=clone[1])
                    pairs.extend(dict(**meta,**result) for result in evaluated)
                    if policy=="lock" and length in (20,60) and (
                        (setup.method=="ideal" and setup.commission_bp==3) or
                        (setup.method!="ideal" and setup.capital==1000 and setup.minimum==5)):
                        traces.append(trajectory.assign(**meta))
    return (pd.DataFrame(rows),pd.DataFrame(relative),pd.DataFrame(pairs),
            pd.concat(traces,ignore_index=True),pd.concat(full_paths,ignore_index=True),comparable)


def event_pair(tape,target,anchor,duration,ref,trial):
    q = trial.nav/ref.nav
    asset = int(target.dividend>target.growth)
    actual,comparison = trial.asset_weights(tape),ref.asset_weights(tape)
    gap = actual[:,asset]-comparison[:,asset]
    abs_gap = weight_error(actual,comparison)
    terminal = next((s for s in trial.steps if s["requested"]==anchor and s["complete"]),None)
    relevant = [s for s in trial.steps if s["requested"]==anchor]
    observed = len(q) if terminal is None else terminal["session"]-anchor+1
    terminal_error = terminal["error"] if terminal else np.nan
    all_rows = []
    trade_cost_gap = trial.commission+trial.slippage-ref.commission-ref.slippage
    cash_gap = trial.cash/trial.nav-ref.cash/ref.nav
    for label,h in (("migration",observed),("post_migration",len(q)),
                    *((str(k),k) for k in PAIR_HORIZONS)):
        left = observed if label=="post_migration" else 0
        right = min(len(q),h)
        if right<=left:
            all_rows.append(dict(window=label,observed=0,complete=False,scheduled=duration,
                                 terminal_error=terminal_error))
            continue
        s = slice(left,right)
        complete = right==h and (terminal is not None if label in ("migration","post_migration") else True)
        all_rows.append(dict(window=label,observed=right-left,complete=complete,scheduled=duration,
            reached_steps=len(relevant),planned_complete=terminal is not None,
            terminal_error=terminal_error,within_5pp=bool(terminal and terminal_error<=.05+1e-12),
            terminal_q=q[observed-1] if terminal else np.nan,
            **relative_metrics(q[s]), max_weight_gap=abs_gap[s].max(),
            target_exposure_mean_gap=gap[s].mean(),target_exposure_max_abs_gap=abs(gap[s]).max(),
            cumulative_absolute_exposure_gap=abs(gap[s]).sum(),
            cost_difference=trade_cost_gap[s].sum(),mean_cash_weight_gap=cash_gap[s].mean()))
    trace = pd.DataFrame(dict(date=tape.dates[anchor:anchor+len(q)],q=q,target_exposure_difference=gap,
                              weight_gap=abs_gap,cash_weight_difference=cash_gap))
    return all_rows,trace


def cash_full_period(raw,ideal,plans):
    rows=[]
    first = min(plans)
    all_setups = [Setup(100000,0,"ideal",cash_rate=r) for r in RATES]+[
        Setup(c,5,m,cash_rate=r) for c,m,r in product((1000,100000),METHODS,RATES)]
    for setup,duration in product(all_setups,(1,20,60)):
        tape=ideal if setup.method=="ideal" else raw
        v=simulate(tape,plans,duration=duration,**setup.args())
        in_migration=np.array([s["session"] for s in v.steps if s["step"]>1],dtype=int)
        pending=np.zeros(len(v.nav),dtype=bool)
        for group in set(s["requested"] for s in v.steps):
            indices=[s["session"] for s in v.steps if s["requested"]==group]
            pending[min(indices)+1:max(indices)+1]=True
        after=np.arange(len(v.nav))>first
        rows.append(dict(**setup.columns(),duration=duration,**stats(v.nav,setup.capital),
            ending_nav=v.nav[-1],pre_entry_interest=v.interest[:first+1].sum(),
            during_migration_interest=v.interest[pending].sum(),
            after_entry_other_interest=v.interest[after&~pending].sum(),
            migration_open_interest=v.interest[in_migration].sum(),
            total_interest=v.interest.sum(),mean_idle_cash=(v.cash/v.nav).mean()))
    result=pd.DataFrame(rows)
    keys=["capital","minimum","method","duration"]
    zero=result[result.cash_rate.eq(0)].set_index(keys).ending_nav
    result["ending_nav_delta_vs_zero"]=result.ending_nav-zero.reindex(pd.MultiIndex.from_frame(result[keys])).to_numpy()
    return result
