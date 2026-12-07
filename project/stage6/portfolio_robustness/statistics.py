"""Drawdown episodes, carrying a path into a period, and matched risk attribution."""
import numpy as np
import pandas as pd

from .protocol import WINDOWS, STEP


def concentration(values,nav,weights,shares):
    h=((values.to_numpy()/nav[:,None])**2).sum(axis=1)
    risk_abs=np.abs(shares)
    return dict(initial_hhi=(np.asarray(weights)**2).sum(), mean_hhi=h.mean(), end_hhi=h[-1],
                mean_effective=(1/h).mean(), end_effective=1/h[-1],
                risk_hhi=((risk_abs/risk_abs.sum())**2).sum() if risk_abs.sum()>0 else np.nan)


def drawdowns(nav, dates, calendar):
    nav=np.asarray(nav)
    peaks=np.maximum.accumulate(nav)
    dd=nav/peaks-1
    below=dd < -1e-12
    episodes=[]
    starts=np.flatnonzero(below & ~np.r_[False,below[:-1]])
    last=np.flatnonzero(below & ~np.r_[below[1:],False])
    for a,z in zip(starts,last,strict=True):
        b=a-1
        trough=b+1+int(dd[b+1:z+1].argmin())
        censored=z==len(nav)-1
        end=z if censored else z+1
        sessions=int(((calendar>dates[b])&(calendar<=dates[end])).sum())
        peak_sessions=int(((calendar>dates[b])&(calendar<=dates[trough])).sum())
        episodes.append(dict(peak=dates[b],trough=dates[trough],observation_end=dates[end],
            recovered=None if censored else dates[end],censored=censored,mdd=float(dd[trough]),
            peak_to_trough_days=(dates[trough]-dates[b]).days,peak_to_trough_sessions=peak_sessions,
            days=(dates[end]-dates[b]).days,
            sessions=sessions,underwater_observations=z-a+1))
    worst=min(episodes,key=lambda x:x["mdd"],default={})
    longest=max(episodes,key=lambda x:x["days"],default={})
    return dict(mdd=float(dd.min()),ending_dd=float(dd[-1]),deep_peak=worst.get("peak"),
        deep_trough=worst.get("trough"),deep_recovered=worst.get("recovered"),
        deep_observation_end=worst.get("observation_end"),deep_peak_to_trough_days=worst.get("peak_to_trough_days",0),
        deep_peak_to_trough_sessions=worst.get("peak_to_trough_sessions",0),
        deep_days=worst.get("days",0),deep_sessions=worst.get("sessions",0),deep_censored=worst.get("censored",False),
        longest_underwater_days=longest.get("days",0),longest_underwater_sessions=max(
            (e["sessions"] for e in episodes),default=0), longest_peak=longest.get("peak"),
        longest_end=longest.get("observation_end"),longest_censored=longest.get("censored",False),
        any_right_censored=bool(below[-1])), episodes


def signed_risk(returns,parts):
    r=np.asarray(returns)
    if len(r)<2 or np.var(r)<1e-30:
        return np.full(parts.shape[1],np.nan)
    q=(parts-parts.mean(axis=0)).T @ (r-r.mean())/((r-r.mean())**2).sum()
    if not np.isclose(q.sum(),1,atol=1e-10,rtol=0):
        raise ValueError("Actual covariance contributions do not add to 1")
    return q


def slice_positions(dates,start,end):
    return np.flatnonzero((dates>=pd.Timestamp(start))&(dates<=pd.Timestamp(end)))


def sample(case,pos, *, rich=False,calendar=None):
    lo,hi=int(pos[0]),int(pos[-1])+1
    valid=case.risk[lo:hi]
    nav=np.r_[case.previous[lo],case.nav[lo:hi]]
    observed=case.dates[lo:hi]
    start=case.starts[lo] if lo else observed[0]
    r=case.returns[lo:hi][valid]
    parts=case.pnl.to_numpy()[lo:hi][valid]/case.previous[lo:hi][valid,None]
    span=(observed[-1]-start).days
    vol=np.std(r,ddof=1)*np.sqrt(52 if case.signature[1]=="weekly" else 252) if len(r)>1 else np.nan
    q=signed_risk(r,parts)
    absq=np.abs(q)
    summary=dict(start=start,end=observed[-1],intervals=len(pos),risk_intervals=int(valid.sum()),
       cagr=(nav[-1]/nav[0])**(365.25/span)-1 if span else np.nan,cumulative=nav[-1]/nav[0]-1,
       vol=vol,mdd=float((nav/np.maximum.accumulate(nav)-1).min()),
       risk_hhi=((absq/absq.sum())**2).sum() if np.isfinite(absq).all() else np.nan)
    if rich:
        stats,_=drawdowns(nav,observed.insert(0,start),calendar)
        summary.update(stats)
        mean=(case.values.iloc[lo:hi].to_numpy()/case.nav[lo:hi,None]).mean(axis=0)
        return summary,dict(zip(case.pnl.columns,q,strict=True)),dict(zip(case.values.columns,mean,strict=True))
    return summary


def rolling_positions(mask,length,step=STEP):
    # The opening row has no previous closing timestamp, even for the portfolio
    # where the modeled opening-to-close ETF return is used in full-sample risk.
    valid=np.asarray(mask,dtype=int).copy()
    valid[0]=0
    running=np.r_[0,np.cumsum(valid)]
    for start in range(1,len(mask)-length+1,step):
        if running[start+length]-running[start]==length:
            yield (start,start+length-1)


def positive_rate(series, *, negative=False):
    z=pd.Series(series).dropna()
    return ((z < -1e-12) if negative else (z > 1e-12)).mean() if len(z) else np.nan
