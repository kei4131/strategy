"""Close-to-close allocation, auditable metrics and covariance attribution."""
import numpy as np
import pandas as pd

from .protocol import CAPITAL, ANNUAL_FACTOR


def require_weights(w):
    w = np.asarray(w, dtype=float)
    if not np.isfinite(w).all() or (w < 0).any() or not np.isclose(w.sum(),1,atol=1e-12,rtol=0):
        raise ValueError("Weights must be finite, nonnegative and sum to 1")
    return w


def rebalance_points(dates, mode):
    if mode == "M1":
        return set()
    if mode not in {"M2","Q"}:
        raise ValueError("Unknown mechanism")
    period = dates.to_period("Y" if mode=="M2" else "Q")
    # Initial allocation is preauthorized. Each later period's first valid
    # closing anchor schedules an allocation for the following anchor.
    triggers = np.flatnonzero(period[1:] != period[:-1]) + 1
    return set(triggers[triggers+1 < len(dates)] + 1)


def ideal_book(levels, weights, mode, capital=CAPITAL):
    w = require_weights(weights)
    x = levels.to_numpy(float)
    if len(x) < 2 or len(w)!=x.shape[1] or not np.isfinite(x).all() or (x<=0).any():
        raise ValueError("Incomplete or invalid valuation path")
    if not levels.index.is_unique or not levels.index.is_monotonic_increasing:
        raise ValueError("Invalid time axis")
    ixs = rebalance_points(levels.index,mode) if np.count_nonzero(w)>1 else set()
    allocations = np.empty_like(x)
    pnl = np.zeros_like(x)
    turnover = np.zeros(len(x))
    trade_count = np.zeros(len(x),dtype=int)
    units = capital*w/x[0]
    allocations[0] = capital*w
    invested = levels.columns.to_numpy()!="C"
    turnover[0]=w[invested].sum()
    trade_count[0]=np.count_nonzero(w[invested])
    for i in range(1,len(x)):
        current = units*x[i]
        pnl[i] = current-allocations[i-1]
        if i in ixs:
            desired = current.sum()*w
            change = desired-current
            turnover[i] = abs(change[invested]).sum()/current.sum()
            trade_count[i] = np.count_nonzero(abs(change[invested])>1e-8)
            units = desired/x[i]
            current = desired
        allocations[i]=current
    values = pd.DataFrame(allocations,index=levels.index,columns=levels.columns)
    parts = pd.DataFrame(pnl,index=levels.index,columns=levels.columns)
    nav = values.sum(axis=1)
    return pd.DataFrame({"nav":nav,"turnover":turnover,"trade_count":trade_count,
                         "commission":0.,"slippage":0.},index=levels.index),values,parts


def returns_path(series):
    """Build an unbroken (potentially irregular) path from economic increments."""
    if series.empty or series[["start","end","v"]].isna().any().any():
        raise ValueError("Missing economic observations")
    if (series.end <= series.start).any() or not series.start.iloc[1:].reset_index(drop=True).equals(
            series.end.iloc[:-1].reset_index(drop=True)):
        raise ValueError("Cannot chain discontinuous economic increments")
    index = pd.DatetimeIndex([series.start.iloc[0],*series.end])
    return pd.Series(np.r_[1., (1+series.v).cumprod()],index=index)


def eligible_intervals(dates, calendar, freq):
    actual = pd.DatetimeIndex(dates)
    ok=np.zeros(len(actual),dtype=bool)
    if freq=="daily":
        nums=calendar.get_indexer(actual)
        ok[1:] = (nums[:-1]>=0) & (nums[1:]-nums[:-1]==1)
    elif freq=="weekly":
        ok[1:] = np.diff(actual.to_period("W-FRI").asi8)==1
    return ok


def drawdown(nav, initial):
    """Peak and recovery on the observed valuation grid, with first-day base capital."""
    x=np.r_[initial,nav.to_numpy(float)]
    dd=x/np.maximum.accumulate(x)-1
    j=1+int(dd[1:].argmin())
    if dd[j]>=-1e-14:
        return dict(mdd=0.,peak=None,trough=None,recovered=None,underwater_days=0,
                    underwater_sessions=0,censored=False)
    i=int(np.flatnonzero(x[:j]==x[:j].max())[-1])
    k=np.flatnonzero(x[j+1:]>=x[i])
    end=j+1+int(k[0]) if len(k) else len(x)-1
    date=lambda n: nav.index[max(n-1,0)]
    return dict(mdd=float(dd[j]),peak=date(i),trough=date(j),recovered=date(end) if len(k) else None,
                underwater_days=(date(end)-date(i)).days,underwater_sessions=end-max(i,1),censored=not len(k))


def year_returns(nav, initial, calendar):
    rows=[]
    old=initial
    series=nav.groupby(nav.index.year)
    terminal = pd.Series(calendar,index=calendar).groupby(calendar.year).max()
    for year,path in series:
        full=(year>nav.index[0].year and year-1 in terminal.index and
              nav.loc[:str(year-1)].index[-1]==terminal.loc[year-1] and path.index[-1]==terminal.loc[year])
        rows.append(dict(year=year,start=path.index[0],end=path.index[-1],
                         annual_return=path.iloc[-1]/old-1,full_year=bool(full)))
        old=path.iloc[-1]
    return rows


def metrics(book, values, pnl, eligible, freq, calendar, initial=CAPITAL):
    nav=book.nav
    previous=nav.shift(fill_value=initial)
    returns=nav/previous-1
    daily=pnl.div(previous,axis=0)
    if not np.allclose(values.sum(axis=1),nav,atol=1e-6,rtol=0):
        raise ValueError("Exposure does not reconcile")
    if not np.allclose(daily.sum(axis=1),returns,atol=1e-12,rtol=0):
        raise ValueError("Daily P&L does not reconcile")
    used=returns.iloc[eligible]
    factor=ANNUAL_FACTOR.get(freq,np.nan)
    vol=used.std()*np.sqrt(factor)
    variance=used.var()
    actual=values.div(nav,axis=0)
    hhi=actual.pow(2).sum(axis=1)
    annual=year_returns(nav,initial,calendar)
    full=[x["annual_return"] for x in annual if x["full_year"]]
    span=(nav.index[-1]-nav.index[0]).days
    risk = daily.iloc[eligible].apply(lambda col: col.cov(used))/variance if variance>1e-30 else pd.Series(
        np.nan,index=pnl.columns)
    if variance>1e-30 and not np.isclose(risk.sum(),1,atol=1e-10,rtol=0):
        raise ValueError("Covariance contributions do not reconcile")
    total = dict(start=nav.index[0],end=nav.index[-1],n=len(nav),risk_n=len(used),frequency=freq,
                 cumulative=nav.iloc[-1]/initial-1,cagr=(nav.iloc[-1]/initial)**(365.25/span)-1,
                 vol=vol,downside=np.sqrt(np.square(used.clip(upper=0)).mean()*factor),
                 sharpe=used.mean()*np.sqrt(factor)/used.std() if variance>1e-30 else np.nan,
                 worst_year=min(full,default=np.nan),negative_years=sum(v<0 for v in full),
                 hhi=hhi.mean(),effective=(1/hhi).mean(),turnover=book.turnover.sum(),
                 commission=book.commission.sum(),slippage=book.slippage.sum(),
                 trades=int(book.trade_count.sum()),maintenance=int(book.trade_count.iloc[1:].gt(0).sum()))
    total.update(drawdown(nav,initial))
    risk_abs=risk.abs().dropna()
    total["risk_hhi"]=(risk_abs/risk_abs.sum()).pow(2).sum() if len(risk_abs) else np.nan
    attrib=[dict(component=k,pnl=float(pnl[k].sum()),risk_share=risk[k],mean_weight=actual[k].mean()
                 if k in actual else np.nan,ending_weight=actual[k].iloc[-1] if k in actual else np.nan)
            for k in daily]
    return total,annual,attrib


def fixed_covariance(returns, weights):
    w=require_weights(weights)
    covariance=returns.cov().to_numpy()
    m=covariance@w
    variance=w@m
    return variance,(w*m/variance if variance>0 else w*np.nan)
