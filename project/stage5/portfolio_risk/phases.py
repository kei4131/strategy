"""Execution-clock stage attribution and exact peak-to-trough P&L decomposition."""
import numpy as np
import pandas as pd

from stage5.portfolio_base.engine import CAPITAL
from stage5.portfolio_base.metrics import chronology, drawdown
from .pnl import quote_path, scoped
from .stats import (ASSET_PAIRS, actual_covariance, merged_bond, pair_stats, quality,
                    summarize_returns)

FOCUS={"etf_main":"2024-01-10","theory_main":"2024-01-31",
       "same_period_511010":"2024-01-10","same_period_511520":"2024-01-10"}

def phase_labels(days,schedule):
    switches=schedule.reason.astype(str).str.cat(schedule.index.strftime("%Y-%m-%d"),sep="@")
    marker=switches.reindex(days).ffill().fillna("initial_wait")
    return marker.shift(fill_value="initial_wait"),marker

def by_clock(result):
    prior=result["prior"]
    overnight=result["old"].sum(axis=1)
    intraday=result["new"].sum(axis=1)
    open_base=prior+overnight
    if not open_base.gt(0.).all():
        raise AssertionError("Nonpositive execution-clock capital")
    a=overnight/prior
    b=intraday/open_base
    np.testing.assert_allclose((1+a)*(1+b)-1,result["r"],rtol=0,atol=1e-11)
    return a,b,open_base

def active_phase_samples(result,old_mask,new_mask):
    active=old_mask|new_mask
    _,_,new_base=by_clock(result)
    denominator=result["prior"].where(old_mask,new_base)
    amount=result["old"].mul(old_mask,axis=0)+result["new"].mul(new_mask,axis=0)
    return amount.loc[active].div(denominator.loc[active],axis=0)

def without_phase(result,labels,exclude,*,close_only):
    old,new=labels
    a,b,_=by_clock(result)
    keep_a=old.ne(exclude)
    keep_b=new.ne(exclude)
    active=keep_a|(keep_b&~(close_only&old.ne(new)))
    kept=((1+a.where(keep_a,0.))*(1+b.where(keep_b,0.))-1).loc[active]
    return kept

def actual_exposures(result,dates):
    frame=result["exposures"].loc[dates].copy()
    frame["growth_share_of_equity"]=frame.growth_weight/frame.equity_weight.where(frame.equity_weight.gt(0.))
    rows={}
    for column,s in frame.items():
        for k,out in (("mean",s.mean()),("median",s.median()),("min",s.min()),
                      ("max",s.max()),("first",s.iloc[0] if len(s) else np.nan),
                      ("last",s.iloc[-1] if len(s) else np.nan)):
            rows[k+"_"+column]=out
    return rows

def stages(scope,group,result,benchmark,asset,schedule):
    pr=result["prior"]
    cl=scope=="theory_main"
    old,new=phase_labels(pr.index,schedule)
    meta=dict(scope=scope,group=group)
    amounts=result["old"].sum(axis=1),result["new"].sum(axis=1)
    baseline=benchmark["old"].sum(axis=1),benchmark["new"].sum(axis=1)
    key=next(name for name in new.unique() if name.endswith("@"+FOCUS[scope]))
    rows=[]
    risks=[]
    connections=[]
    covariance=[]
    expo=[]
    daily=result["r"]
    for name in new.unique():
        a=old.eq(name)
        b=new.eq(name)
        mask=b&(~(cl&old.ne(new)))
        path=active_phase_samples(result,a,mask)
        reference=active_phase_samples(benchmark,a,mask).sum(axis=1)
        r=path.sum(axis=1)
        local=summarize_returns(r)
        composition=(amounts[0].where(a,0.)+amounts[1].where(b,0.))
        diff=composition-baseline[0].where(a,0.)-baseline[1].where(b,0.)
        phase_v=(composition/pr).cov(daily)
        covariance.append(phase_v)
        start=path.index.min()
        end=path.index.max()
        realized=asset.loc[asset.index.intersection(pr.index[a&b])]
        status="key" if name==key else "ordinary"
        metrics=dict(phase=name,phase_type=status,start=start,end=end,
                  pnl=composition.sum(),pnl_vs_A=diff.sum(),return_A=summarize_returns(reference)["return_total"],
                  phase_variance_contribution=phase_v,phase_relative_variance=phase_v/daily.var(),
                  phase_annual_volatility_contribution=phase_v/daily.std()*np.sqrt(252),
                  old_overnight_pnl=amounts[0].where(a,0.).sum(),
                  new_intraday_and_cost_pnl=amounts[1].where(b,0.).sum())
        rows.append(meta|metrics|local|actual_exposures(result,pr.index[b]))
        eco=merged_bond(path)
        risks.append(actual_covariance(eco,r).assign(**meta,phase=name,phase_type=status))
        for left,right in ASSET_PAIRS:
            n,rho,s=pair_stats(realized[left],realized[right])
            connections.append(meta|dict(phase=name,left=left,right=right,n=n,pearson=rho,spearman=s,quality=quality(n)))
    np.testing.assert_allclose(sum(covariance),daily.var(),rtol=0,atol=1e-12)
    for label,days in (("full",pr.index),("pre_entry",pr.index[pr.index<schedule.index[0]]),
                        ("post_entry_complete_days",pr.index[pr.index>schedule.index[0]])):
        rc=result["r"].loc[days]
        rb=benchmark["r"].loc[days]
        base=pr.loc[days[0]] if len(days) else np.nan
        expo.append(meta|dict(slice=label,start=days.min(),end=days.max(),start_nav=base,
                 close_nav=result["nav"].loc[days[-1]] if len(days) else np.nan,
                 return_vs_A=summarize_returns(rc)["return_total"]-summarize_returns(rb)["return_total"])
                 |summarize_returns(rc)|actual_exposures(result,days))
    remove=without_phase(result,(old,new),key,close_only=cl)
    ref=without_phase(benchmark,(old,new),key,close_only=cl)
    exclusion=meta|dict(excluded=key,full_n=len(daily),
             excluded_complete_dates=int((old.eq(key)&new.eq(key)).sum()),
             return_vs_A=summarize_returns(remove)["return_total"]-summarize_returns(ref)["return_total"])
    return rows,risks,connections,expo,exclusion|summarize_returns(remove)

def drawdown_attribution(result,scope,group):
    nav=result["nav"]
    _,dec,levels=chronology(nav)
    x=drawdown(nav,dec,levels)
    if x["trough"] is None:
        return []
    mask=nav.index<=x["trough"]
    if x["peak"]=="pre_start":
        base=CAPITAL
    else:
        mask &= nav.index>x["peak"]
        base=nav.loc[x["peak"]]
    low=nav.loc[x["trough"]]
    red=result["old"].loc[mask].sum()+result["new"].loc[mask].sum()
    np.testing.assert_allclose(red.sum(),low-base,rtol=0,atol=1e-7)
    harm=(-red).sum()
    return [dict(scope=scope,group=group,component=k,pnl=v,
      loss_fraction=-v/harm,peak_to_trough_share=v/base,n=int(mask.sum()),peak_nav=base,trough_nav=low,**x)
      for k,v in red.items()]

def style_diagnostic(archive,scope,result):
    cal=scoped(archive.calendar,scope)
    first=[]
    second=[]
    for key in ("growth","dividend"):
        op,cl,_=quote_path(cal,archive.ideal,scope,"rotation",key)
        first.append(op.div(cl.shift()).sub(1).fillna(0.))
        second.append(cl.div(op).sub(1))
    cash=result["prior"]
    a,b=first
    c,d=second
    equity_prior=result["prior_equity"]
    equity_open=result["open_equity"]
    common=(equity_prior.sum(axis=1)*(a+b)+equity_open.sum(axis=1)*(c+d))/2/cash
    style=((equity_prior.growth-equity_prior.dividend)*(a-b)+
           (equity_open.growth-equity_open.dividend)*(c-d))/2/cash
    ledger=merged_bond(result["bottom"])
    remainder=ledger.growth+ledger.dividend-common-style
    return pd.DataFrame({"equity_common_move":common,"equity_style_spread":style,
          "equity_quote_basis":remainder,"bond":ledger.bond,"cash":ledger.cash,
          "cost":ledger.cost,"residual":ledger.residual})
