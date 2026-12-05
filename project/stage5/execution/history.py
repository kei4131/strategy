"""Matched index experiments, relative windows and point-in-time entry."""

import numpy as np
import pandas as pd

from src.indicator import calculate_percentiles
from src.signal import mark_candidates
from stage2.engine import build_signal_schedule, rotation_orders
from stage5.capital.ledger import Tape

from .engine import Target, configured_orders, fast_nav, run

SESSIONS=252
CAPITAL=100_000
ENTRY_HORIZONS=(60,120,250,500,750,1250)
STATIC={"growth":(1.,0.),"dividend":(0.,1.),"drift_50":(.5,.5),"annual_50":(.5,.5)}


def marks_from(data, kind):
    x=data[[f"growth_{kind}",f"dividend_{kind}"]].rename(
        columns={f"growth_{kind}":"close_growth",f"dividend_{kind}":"close_dividend"}).reset_index()
    x["ratio"]=x.close_growth/x.close_dividend
    return mark_candidates(calculate_percentiles(x))


def theory(pair, kind):
    p=pair[[f"growth_{kind}",f"dividend_{kind}"]].to_numpy()
    n=len(pair)
    return Tape(pd.DatetimeIndex(pair.index),p,p,np.ones((n,2)),np.zeros((n,2)),np.ones(n,dtype=bool),np.array([],dtype=int))


def market_frame(tape):
    return pd.DataFrame(dict(date=tape.dates,tradable=tape.tradable))


def match_quotes(panel):
    keys=["growth_price","dividend_price","growth_total","dividend_total"]
    q=panel[keys].dropna()
    prices, totals = (marks_from(q,kind) for kind in ("price","total"))
    ready=max(prices.loc[prices.percentile_5y.notna(),"date"].iloc[0],
              totals.loc[totals.percentile_5y.notna(),"date"].iloc[0],pd.Timestamp("2013-12-19"))
    after=panel.loc[ready:q.index[-1],keys]
    gaps=after.index[after.isna().any(axis=1)]
    matched=q.loc[ready:] if not len(gaps) else q.loc[q.index>gaps[-1]]
    return matched,dict(price=prices,total=totals)


def stats(v, start=CAPITAL):
    n=len(v)
    total=v[-1]/start-1
    dd=v/np.maximum.accumulate(np.r_[start,v])[1:]-1
    prev=np.r_[start,v[:-1]]
    ret=v/prev-1
    peak=np.flatnonzero(np.r_[True,dd>=-1e-13])
    longest=int(np.diff(np.r_[peak,n+1]).max()-1)
    return dict(return_total=total,cagr=(1+total)**(SESSIONS/n)-1,mdd=float(dd.min()),underwater_sessions=longest,
                volatility=float(np.std(ret,ddof=1)*np.sqrt(SESSIONS)) if n>1 else np.nan,
                downside=float(np.sqrt(SESSIONS*np.mean(np.minimum(ret,0.)**2))))


def with_initial(tape, start, key, initial=None, follow=None):
    s=start+int(np.flatnonzero(tape.tradable[start:])[0])
    if key in STATIC:
        dates=[s]
        if key=="annual_50":
            opens=np.flatnonzero(tape.tradable[s:])+s
            years=tape.dates[opens].year
            dates=list(opens[np.r_[True,np.diff(years)!=0]])
        return {i:Target(*STATIC[key],label=key) for i in dates}
    result={i:target for i,target in follow.items() if i>=s}
    if initial is not None and s not in result and sum(initial)>0:
        result[s]=Target(*initial,signal=s-1,label=key)
    return result


def windows(n,years,annual_starts):
    length=years*SESSIONS
    for method,points in (("rolling_21",range(0,max(0,n-length+1),21)),
                          ("nonoverlap",range(0,max(0,n-length+1),length)),("start_years",annual_starts)):
        for lo in points:
            if lo+length<=n:
                yield method,lo,lo+length


def schedule_variants(tape, marks):
    calendar=market_frame(tape)
    schedule=build_signal_schedule(marks,calendar)
    return schedule,{name:configured_orders(calendar,rotation_orders(schedule,weight))
                     for name,weight in (("rotation_75",.75),("rotation_100",1.))}


def compare_histories(matched, marks, etf, frozen_marks):
    performance, daily, comparisons, align, roll = [], [], [], [], []
    if etf.dates[-1]>matched.index[-1]:
        paired_etf_end=etf.dates.searchsorted(matched.index[-1],side="right")
    else:
        paired_etf_end=len(etf.dates)
    etf_match=Tape(etf.dates[:paired_etf_end],etf.opens[:paired_etf_end],etf.closes[:paired_etf_end],
                   etf.splits[:paired_etf_end],etf.dividends[:paired_etf_end],etf.tradable[:paired_etf_end],
                   etf.actions[etf.actions<paired_etf_end])
    sources=[("price",theory(matched,"price"),marks),("total",theory(matched,"total"),marks),
             ("etf_matched",etf_match,marks),("etf_frozen",etf,{"frozen":frozen_marks})]
    for asset,tape,ranks in sources:
        n=len(tape.dates)
        static={key:with_initial(tape,0,key) for key in STATIC}
        paths={key:fast_nav(tape,cmd,0,n)[0] for key,cmd in static.items()}
        for key,values in paths.items():
            performance.append(dict(return_basis=asset,signal_basis="static",strategy=key,start=tape.dates[0],
                                    end=tape.dates[-1],sessions=n,executions=len(static[key]),**stats(values)))
            daily.append(pd.DataFrame(dict(return_basis=asset,signal_basis="static",strategy=key,date=tape.dates,nav=values)))
        schedules={}
        for basis,signal in ranks.items():
            s, rotations=schedule_variants(tape,signal)
            schedules[basis]=s.set_index("date")
            for key,events in rotations.items():
                ledger,_,orders=run(tape,events)
                nav=ledger.nav.to_numpy()
                record=dict(return_basis=asset,signal_basis=basis,strategy=key,start=tape.dates[0],
                            end=tape.dates[-1],sessions=n,executions=len(events),orders=len(orders),
                            cost=ledger.commission.sum()+ledger.slippage.sum(),**stats(nav))
                performance.append(record)
                daily.append(ledger[["date","nav","growth","dividend"]].assign(
                    return_basis=asset,signal_basis=basis,strategy=key))
                if basis!="total":  # Hold the price-based signal fixed for the principal rolling comparisons.
                    years=tape.dates.year
                    opens=np.flatnonzero(tape.tradable)
                    oy=years[opens]
                    annual=opens[np.r_[True,np.diff(oy)!=0]]
                    for years in (1,3,5,7):
                        for clock,left,right in windows(n,years,annual):
                            if not tape.tradable[left] and not tape.tradable[left:right].any():
                                continue
                            for reset in (False,True):
                                base=CAPITAL if reset or left==0 else nav[left-1]
                                v=fast_nav(tape,events,left,right)[0] if reset else nav[left:right]
                                v=v/base
                                for control in STATIC:
                                    other=paths[control]
                                    control_base=CAPITAL if reset or left==0 else other[left-1]
                                    u=fast_nav(tape,with_initial(tape,left,control),left,right)[0] if reset else other[left:right]
                                    rr=(v/(u/control_base))
                                    roll.append(dict(return_basis=asset,signal_basis=basis,strategy=key,benchmark=control,
                                                     years=years,method=clock,initialization="cash_restart" if reset else "continuous",
                                                     start=tape.dates[left],end=tape.dates[right-1],
                                                     cagr_gap=v[-1]**(1/years)-(u[-1]/control_base)**(1/years),
                                                     **stats(rr,1.)))
                for control,other in paths.items():
                    comparisons.append(dict(return_basis=asset,signal_basis=basis,strategy=key,benchmark=control,
                                           start=tape.dates[0],end=tape.dates[-1],sessions=n,
                                           arithmetic_total_difference=(nav[-1]-other[-1])/CAPITAL,
                                           cagr_gap=record["cagr"]-stats(other)["cagr"],**stats(nav/other,1.)))
        if set(schedules)=={"price","total"}:
            x=schedules["price"].join(schedules["total"],lsuffix="_price",rsuffix="_total")
            x.insert(0,"return_basis",asset)
            align.append(x.reset_index())
    return tuple(pd.DataFrame(x) if i in (0,2,4) else pd.concat(x,ignore_index=True)
                 for i,x in enumerate((performance,daily,comparisons,align,roll)))


def initial_entry(tape, original, mark, nav):
    aligned=mark.set_index("date").reindex(tape.dates)
    states=aligned["candidate"].where(aligned.percentile_5y.notna()).shift()
    dates=tape.dates
    first={}
    eligible=np.flatnonzero(tape.tradable)
    for label,period in (("month","M"),("quarter","Q"),("year","Y")):
        first[label]=set(pd.Series(eligible,index=dates[eligible].to_period(period)).groupby(level=0).first())
    rows=[]
    for left in eligible:
        old=[i for i in original if i<left]
        latest=original[max(old)].weights if old else (0.,0.)
        actual=nav.loc[left-1,["growth","dividend"]].to_numpy(float) if left else (0.,0.)
        usable=states.iloc[left]
        next_target=min((i for i in original if i>=left),default=None)
        status=dict(origin=dates[left],prior_candidate=usable if pd.notna(usable) else "unavailable",
                    **{key:left in value for key,value in first.items()},coincident_target=left in original,
                    convergence_sessions=(next_target-left) if next_target is not None else np.nan)
        for scheme,initial in zip("ABCDEF", (None,actual,latest,(.5,.5),(1.,0.),(0.,1.))):
            orders=with_initial(tape,left,scheme,initial,original)
            entry_target=orders[left].weights if left in orders else (0.,0.)
            stop=min(len(dates),left+max(ENTRY_HORIZONS))
            v,enter,fee=fast_nav(tape,orders,left,stop)
            continuous=nav.nav.iloc[left:stop].to_numpy()/(CAPITAL if not left else nav.nav.iloc[left-1])
            for h in ENTRY_HORIZONS:
                obs=min(h,len(v))
                details=dict(end=dates[left+obs-1],observed=obs,complete=obs==h,initial_cost=fee,
                             entry_growth=entry_target[0],entry_dividend=entry_target[1],
                             wait_sessions=min(obs,enter-left) if enter is not None else obs,
                             wait_censored=enter is None or enter-left>=obs,
                             observed_exposure_convergence=next_target is not None and next_target<left+obs,
                             return_total=np.nan)
                if obs==h:
                    details.update(stats(v[:h]),max_floating_loss=min(0.,v[:h].min()/CAPITAL-1),
                                   relative_to_continuous=(v[obs-1]/CAPITAL)/continuous[obs-1]-1,
                                   peak_nav_gap=np.abs(v[:h]/CAPITAL/continuous[:h]-1).max())
                rows.append(dict(**status,scheme=scheme,horizon=h,**details))
    result=pd.DataFrame(rows)
    reference=result[result.scheme.eq("A")].set_index(["origin","horizon"])["return_total"]
    result["return_minus_A"]=result.return_total-reference.reindex(
        pd.MultiIndex.from_frame(result[["origin","horizon"]])).to_numpy()
    return result
