"""Fixed stage 5.4.2 statistics and cash-to-terminal-NAV attribution."""
import numpy as np
import pandas as pd

from stage5.execution_supplement.execution import relative_metrics
from .engine import CAPITAL, COST, MODULES

SESSIONS=252
YEARS=(1,3,5,7)
STRIDE=21

def chronology(nav,capital=CAPITAL):
    levels=np.r_[float(capital),nav.to_numpy(dtype=float)]
    if len(nav)<1 or np.any(~np.isfinite(levels)) or np.any(levels<=0):
        raise ValueError("Performance needs a finite positive path")
    high=np.maximum.accumulate(levels)
    return levels[1:]/levels[:-1]-1,levels[1:]/high[1:]-1,levels

def drawdown(nav,dd,levels):
    low=int(np.argmin(dd))
    if dd[low]>=-1e-12:
        return dict(mdd=0.,peak=None,trough=None,recovered=None,peak_to_trough=0,
                    recovery_sessions=0,censored_recovery=False)
    target=max(levels[:low+2])
    peak=int(np.flatnonzero(np.isclose(levels[:low+2],target,atol=1e-9,rtol=0))[-1])-1
    later=np.flatnonzero(levels[low+2:]>=target-1e-9)
    end=int(later[0])+low+1 if len(later) else None
    return dict(mdd=dd[low],peak=nav.index[peak] if peak>=0 else "pre_start",
                trough=nav.index[low],recovered=nav.index[end] if end is not None else None,
                peak_to_trough=low-peak,recovery_sessions=(end if end is not None else len(nav)-1)-low,
                censored_recovery=end is None)

def periods(nav, capital=CAPITAL):
    idx=pd.DatetimeIndex(nav.index)
    levels=np.r_[float(capital),nav.to_numpy()]
    lines=[]
    for label,freq in (("month","M"),("year","Y")):
        buckets=pd.Series(np.arange(len(idx)),index=idx).groupby(idx.to_period(freq))
        for period,bucket in buckets:
            a,b=bucket.iloc[0],bucket.iloc[-1]
            if freq=="M":
                edge_partial=(a==0 and idx[a].day>7) or (b==len(idx)-1 and idx[b].day<26)
            else:
                edge_partial=(a==0 and idx[a].month>1 or a==0 and idx[a].day>7 or
                              b==len(idx)-1 and (idx[b].month!=12 or idx[b].day<26))
            lines.append(dict(freq=label,period=str(period),start=idx[a],end=idx[b],observations=b-a+1,
                         return_total=levels[b+1]/levels[a]-1,partial_edge=edge_partial))
    return pd.DataFrame(lines)

def performance(nav,capital=CAPITAL):
    rets,dd,levels=chronology(nav,capital)
    n=len(rets)
    cagr=(levels[-1]/capital)**(SESSIONS/n)-1
    stdev=np.std(rets,ddof=1) if n>1 else np.nan
    down=np.sqrt(np.mean(np.minimum(rets,0.)**2))
    hits=np.flatnonzero(np.r_[True,dd>=-1e-12,True])
    dr=drawdown(nav,dd,levels)
    by_period=periods(nav,capital)
    return dict(start=nav.index[0],end=nav.index[-1],n=n,final_nav=levels[-1],
        first_return=rets[0],return_total=levels[-1]/capital-1,cagr=cagr,volatility=stdev*np.sqrt(SESSIONS),
        downside=down*np.sqrt(SESSIONS),sharpe=np.sqrt(SESSIONS)*np.mean(rets)/stdev if stdev else np.nan,
        sortino=np.sqrt(SESSIONS)*np.mean(rets)/down if down else np.nan,
        calmar=cagr/(-dr["mdd"]) if dr["mdd"] else np.nan,
        total_underwater=int((dd < -1e-12).sum()),longest_underwater=int(np.diff(hits).max()-1),
        worst_day=rets.min(),worst_month=by_period[by_period.freq.eq("month")].return_total.min(),
        worst_year=by_period[by_period.freq.eq("year")].return_total.min(),
        worst_full_year=by_period[by_period.freq.eq("year")&~by_period.partial_edge].return_total.min(),**dr)

def rolling(nav,control):
    if not nav.index.equals(control.index):
        raise ValueError("Rolling samples do not match")
    _,_,x=chronology(nav)
    _,_,y=chronology(control)
    rows=[]
    for years in YEARS:
        width=years*SESSIONS
        for method,stride in (("overlap_21",STRIDE),("nonoverlap",width)):
            for start in range(0,len(nav),stride):
                stop=min(start+width,len(nav))
                complete=stop-start==width
                a=x[stop]/x[start] if complete else np.nan
                b=y[stop]/y[start] if complete else np.nan
                rows.append(dict(years=years,method=method,complete=complete,n=stop-start,
                  start=nav.index[start],end=nav.index[stop-1],
                  return_total=a-1,control_total=b-1,relative_return=a/b-1,
                  cagr_gap=a**(1/years)-b**(1/years)))
    return pd.DataFrame(rows)

def rolling_summary(roll):
    rows=[]
    labels=["scenario","group","years","method"]
    for key,batches in roll.groupby(labels,sort=False):
        observed=batches[batches.complete]
        rows.append(dict(zip(labels,key,strict=True),requested=len(batches),valid=len(observed),
            incomplete=len(batches)-len(observed),relative_positive=observed.relative_return.gt(0).mean(),
            relative_median=observed.relative_return.median(),relative_min=observed.relative_return.min(),
            relative_max=observed.relative_return.max(),cagr_gap_median=observed.cagr_gap.median()))
    return pd.DataFrame(rows)

def exposure(daily,trades):
    risk=daily.equity_weight
    cash=daily.cash_weight
    entry=trades.loc[trades.module.eq("rotation"),"date"].min() if not trades.empty else pd.NaT
    wait=daily.loc[daily.index<entry] if pd.notna(entry) else daily.iloc[:0]
    return dict(equity_mean=risk.mean(),equity_median=risk.median(),equity_min=risk.min(),equity_max=risk.max(),
       cash_mean=cash.mean(),cash_max=cash.max(),waiting_mean=daily.waiting_weight.mean(),
       equity_minus_half_mean=(risk-.5).mean(),equity_minus_half_abs_mean=abs(risk-.5).mean(),
       equity_minus_half_abs_max=abs(risk-.5).max(),
       rotation_entry=entry,initial_actual_equity=risk.iloc[0],wait_sessions=len(wait),
       wait_cash_mean=wait.waiting_weight.mean(),wait_equity_mean=wait.equity_weight.mean(),
       wait_pnl=wait.nav.iloc[-1]-CAPITAL if len(wait) else 0.,
       fees=sum(daily[k].sum() for k in COST))

def compare(own,base,own_metrics,base_metrics):
    q=own.nav.to_numpy()/base.nav.to_numpy()
    impacts={"diff_"+k:own_metrics[k]-base_metrics[k] for k in ("cagr","volatility","mdd","sharpe","calmar")}
    return impacts|relative_metrics(q)

def module_attribution(modules,control,nav):
    sums=modules.groupby("module").pnl.sum()
    baseline=control.groupby("module").pnl.sum()
    out=[]
    for name in MODULES:
        net=sums[name]
        delta=net-baseline[name]
        out.append(dict(module=name,net_pnl=net,net_pnl_over_initial=net/CAPITAL,
                        base_A_pnl=baseline[name],incremental_pnl=delta,incremental_over_initial=delta/CAPITAL))
    np.testing.assert_allclose(sums.sum(),nav.iloc[-1]-CAPITAL,rtol=0,atol=1e-7)
    return out

def phase_attribution(daily,modules,control,control_modules,rotation_dates):
    dates=daily.index
    edges=[0]+[dates.get_loc(x) for x in rotation_dates if x in dates and x!=dates[0]]+[len(dates)]
    rows=[]
    for a,b in zip(edges[:-1],edges[1:],strict=True):
        window=dates[a:b]
        if not len(window):
            continue
        block=modules.loc[modules.index.isin(window)].groupby("module").pnl.sum()
        baseline=control_modules.loc[control_modules.index.isin(window)].groupby("module").pnl.sum()
        change=daily.nav.iloc[b-1]-(daily.nav.iloc[a-1] if a else CAPITAL)
        base_change=control.nav.iloc[b-1]-(control.nav.iloc[a-1] if a else CAPITAL)
        np.testing.assert_allclose(block.sum(),change,rtol=0,atol=1e-7)
        np.testing.assert_allclose((block-baseline).sum(),change-base_change,rtol=0,atol=1e-7)
        phase="initial_wait" if a==0 and dates[0] not in rotation_dates else "after_rotation_execution"
        for k in MODULES:
            rows.append(dict(phase=phase,start=window[0],end=window[-1],n=len(window),module=k,
                 pnl=block[k],pnl_A=baseline[k],pnl_vs_A=block[k]-baseline[k],
                 portfolio_change=change,portfolio_change_vs_A=change-base_change))
    return rows
