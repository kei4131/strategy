"""Fixed migration, error and transaction cost designs."""

from dataclasses import replace
from itertools import product

import numpy as np
import pandas as pd

from stage5.capital.config import BASE_FEES, HIGH_FEES, Fees

from .engine import Target, fast_nav, run
from .history import CAPITAL, stats

DURATIONS=(1,5,10,20,40,60)
PRINCIPALS=(1000,1500,5000,10000,100000)
DELAYS=(1,3,5,10,20,40)
SEED=20261205


def summarize(daily, steps, orders, capital, base):
    relative=daily.nav.to_numpy()/base
    details=dict(**stats(daily.nav.to_numpy(),capital),relative_final=relative[-1]-1,
                 relative_cagr=relative[-1]**(252/len(relative))-1,
                 relative_mdd=stats(relative,1.)["mdd"],commission=daily.commission.sum(),
                 slippage=daily.slippage.sum(),average_cash=(daily.cash/daily.nav).mean(),orders=len(orders),
                 opening_steps=len(steps),zero_orders=int(steps.zero_trade.sum()) if not steps.empty else 0)
    if not steps.empty:
        groups=steps.groupby("migration")
        last=groups.tail(1)
        finished=last[last.scheduled_complete]
        details.update(migrations=len(last),scheduled_completions=len(finished),
                       realized_weight_completions=int(finished.terminal_error.le(1e-6).sum()),
                       avg_calendar_duration_sessions=(finished.session-finished.first_session+1).mean(),
                       max_path_error=steps.path_error.max(),avg_path_error=steps.path_error.mean(),
                       max_terminal_error=finished.terminal_error.max(),min_inflight_relative=steps.adverse_relative.min())
    return details


def execution_sweep(ideal,raw,commands,reference):
    configs=[("fractional",CAPITAL,fees) for fees in (BASE_FEES,HIGH_FEES)]
    configs.extend(("integer",capital,fee) for capital in PRINCIPALS for fee in
                   (*[Fees(m,3,2) for m in (0,1,5)],HIGH_FEES))
    results, counts, errors, representative,collected = [],[],[],[],{}
    for env,capital,fee in configs:
        market=ideal if env=="fractional" else raw
        key=(env,capital,fee.minimum,fee.commission_bps,fee.slippage_bps)
        single=collected.get(key)
        for days,policy in product(DURATIONS,("lock","replace")):
            case=f"{env}-{capital}-{fee.minimum}-{fee.commission_bps}-{fee.slippage_bps}-{days}-{policy}"
            d,s,o=run(market,commands,capital=capital,days=days,policy=policy,
                      lot=100 if env=="integer" else None,fees=fee)
            if single is None:
                single=d.nav.to_numpy()
                collected[key]=single
            record=summarize(d,s,o,capital,reference/CAPITAL*capital)
            delta=(d.nav.iloc[-1]-single[-1])/capital
            meta=dict(case=case,environment=env,capital=capital,minimum=fee.minimum,
                      commission_bp=fee.commission_bps,slippage_bp=fee.slippage_bps,days=days,policy=policy)
            results.append(dict(**meta,**record,delta_return_vs_same_cost_1d=delta))
            if not s.empty:
                counts.append(s.assign(case=case)[["case","date","migration","step","order_count","zero_trade","commission","slippage"]])
                errors.append(s.assign(case=case))
            if (env=="fractional" and fee==BASE_FEES and days in (1,20,60) and policy=="replace") or (
                env=="integer" and capital==1000 and fee.minimum==5 and days in (1,60) and policy=="replace"):
                representative.append(d.assign(case=case))
    return pd.DataFrame(results),pd.concat(counts,ignore_index=True),pd.concat(errors,ignore_index=True),pd.concat(representative,ignore_index=True)


def delayed(tape, commands, delay):
    sessions=np.flatnonzero(tape.tradable)
    items=sorted(commands.items())
    output={}
    for i,(pos,target) in enumerate(items):
        future=np.searchsorted(sessions,pos)+delay
        if future>=len(sessions):
            continue
        new=int(sessions[future])
        if i+1<len(items) and items[i+1][1].signal<new:
            continue
        output[new]=target
    return output


def artificial(tape, commands, marks, rng, count, length, side):
    sessions=np.flatnonzero(tape.tradable)
    candidates=marks.set_index("date").reindex(tape.dates)
    normal=(candidates.candidate.eq("none")&candidates.percentile_5y.notna()).to_numpy()
    original=sorted(commands)
    pool=[]
    for k,day in enumerate(sessions[:-length]):
        end=sessions[k+length]
        if day>0 and normal[day-1] and not any(day<=pos<=end for pos in original):
            prev=[pos for pos in original if pos<day]
            restore=commands[prev[-1]] if prev else Target(0.,0.,label="cash")
            growth=.75 if side=="growth" else .25
            if growth!=restore.growth:
                pool.append((day,end,restore))
    chosen=[]
    for j in rng.permutation(len(pool)):
        day,end,restore=pool[j]
        if any(not (end<a or day>b) for a,b,_ in chosen):
            continue
        chosen.append((day,end,restore))
        if len(chosen)==count:
            break
    if len(chosen)!=count:
        raise ValueError("Insufficient ordinary-state artificial windows")
    result=commands.copy()
    for day,end,restore in chosen:
        growth=.75 if side=="growth" else .25
        result[day]=Target(growth,1-growth,day-1,"artificial_error")
        result[end]=replace(restore,signal=end-1,label="restore_frozen_target")
    return result,sorted((day,end) for day,end,_ in chosen)


def errors(tape,raw,commands,marks,reference):
    rows, combinations, paths = [],[],[]
    dates=sorted(commands)

    def one(group,case,transformed,*,dest=rows,fee=BASE_FEES,market=tape,capital=CAPITAL,days=1,integer=False,retain=False,**info):
        if group=="extra":
            last,_,_=fast_nav(tape,transformed,0,len(tape.dates))
            relative=last/reference
            row=dict(**stats(last),relative_final=relative[-1]-1,
                     relative_cagr=relative[-1]**(252/len(relative))-1,relative_mdd=stats(relative,1.)["mdd"])
        else:
            daily,s,o=run(market,transformed,capital=capital,days=days,fees=fee,lot=100 if integer else None)
            row=summarize(daily,s,o,capital,reference/CAPITAL*capital)
            if retain:
                paths.append(daily.assign(case=case))
        base=stats(reference)
        dest.append(dict(group=group,case=case,capital=capital,days=days,**info,**row,
                         cagr_gap=row["cagr"]-base["cagr"],mdd_gap=row["mdd"]-base["mdd"]))
    for n,pos in enumerate(dates):
        label="initial_entry" if n==0 else "later_switch"
        when=tape.dates[pos]
        omitted={i:v for i,v in commands.items() if i!=pos}
        direction=commands.copy()
        t=direction[pos]
        direction[pos]=replace(t,growth=t.dividend,dividend=t.growth,label="wrong_direction")
        one("omit",f"omit_{n}",omitted,event=when,event_type=label,retain=n==1)
        one("reverse",f"reverse_{n}",direction,event=when,event_type=label,retain=n==1)
        for fraction in (.25,.5,.75):
            part=commands.copy()
            part[pos]=replace(t,fraction=fraction)
            one("partial",f"partial_{n}_{fraction}",part,event=when,event_type=label,fraction=fraction)
    for n in DELAYS:
        one("delay",f"delay_{n}",delayed(tape,commands,n),delay=n,retain=n in (5,40))
    rng=np.random.default_rng(SEED)
    for count,length,side in product((1,2),(5,20,60),("growth","dividend")):
        for draw in range(20):
            altered,windows=artificial(tape,commands,marks,rng,count,length,side)
            one("extra",f"extra_{count}_{length}_{side}_{draw}",altered,extras=count,length=length,
                direction=side,dates="|".join(f"{tape.dates[i].date()}:{tape.dates[j].date()}" for i,j in windows))
    one("combined","high_cost_delay20",delayed(tape,commands,20),fee=HIGH_FEES,dest=combinations,retain=True)
    one("combined","small1000_stage60",commands,fee=Fees(5,3,2),market=raw,capital=1000,days=60,
        integer=True,dest=combinations,retain=True)
    error=commands.copy()
    pos=dates[1]
    error[pos]=replace(error[pos],growth=error[pos].dividend,dividend=error[pos].growth,label="wrong_direction")
    recovery=np.flatnonzero(tape.tradable)
    observed=int(recovery[np.searchsorted(recovery,pos)+20])
    error[observed]=replace(commands[pos],signal=observed-1,label="delayed_correction")
    one("combined","incorrect_switch_restore_after20",error,dest=combinations,retain=True)
    altered={i:t for i,t in commands.items() if i!=pos}
    altered[dates[2]]=replace(altered[dates[2]],fraction=.50)
    one("combined","omit_second_event_then_partial",altered,dest=combinations,retain=True)
    return pd.DataFrame(rows),pd.DataFrame(combinations),pd.concat(paths,ignore_index=True)
