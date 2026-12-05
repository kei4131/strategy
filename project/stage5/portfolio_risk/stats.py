"""Covariance identities, correlation windows and fixed market conditions."""
from itertools import combinations
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.stats import rankdata

WINDOWS=(60,120,252)
ANNUAL=252
TINY=1e-24
ASSET_PAIRS=tuple(combinations(("growth","dividend","bond"),2))
MODULE_PAIRS=(("rotation","static_red"),("rotation","bond"))

def quality(n):
    return "small_n" if n<30 else "descriptive"

def pair_stats(a,b):
    v=pd.concat([a,b],axis=1).dropna().to_numpy(dtype=float)
    if len(v)<3:
        return len(v),np.nan,np.nan
    x,y=v.T
    return len(v),float(correlation(x,y)),float(correlation(rankdata(x),rankdata(y)))

def correlation(x,y):
    a=x-x.mean(axis=-1,keepdims=True)
    b=y-y.mean(axis=-1,keepdims=True)
    value=(a*b).sum(axis=-1)
    norm=np.sqrt((a*a).sum(axis=-1)*(b*b).sum(axis=-1))
    return np.divide(value,norm,out=np.full_like(value,np.nan,dtype=float),where=norm>TINY)

def correlations(data,pairs,*,meta,rolling=True):
    rows=[]
    paths=[]
    summary=[]
    for a,b in pairs:
        pair=data[[a,b]].dropna()
        key=meta|dict(left=a,right=b)
        for label,p in [("full",pair),*pair.groupby(pair.index.year)]:
            n,r,s=pair_stats(p[a],p[b])
            rows.append(key|dict(period=label,n=n,pearson=r,spearman=s,quality=quality(n)))
        if not rolling:
            continue
        for width in WINDOWS:
            if len(pair)<width:
                continue
            x=sliding_window_view(pair[a].to_numpy(dtype=float),width)
            y=sliding_window_view(pair[b].to_numpy(dtype=float),width)
            values=dict(pearson=correlation(x,y),spearman=correlation(rankdata(x,axis=1),rankdata(y,axis=1)))
            keyw=key|dict(window=width)
            paths.append(pd.DataFrame(keyw|values|dict(date=pair.index[width-1:],start=pair.index[:len(x)])))
            for method,values_ in values.items():
                v=pd.Series(values_).dropna()
                qs=v.quantile([0,.05,.25,.5,.75,.95,1]).to_numpy()
                summary.append(keyw|dict(method=method,n=len(v),min=qs[0],q05=qs[1],q25=qs[2],
                                         median=qs[3],q75=qs[4],q95=qs[5],max=qs[6]))
    return rows,paths,summary

def static_covariance(returns,weights):
    data=returns[weights.index].dropna()
    w=weights.to_numpy(dtype=float)
    cov=data.cov().to_numpy()
    v=float(w@cov@w)
    sigma=np.sqrt(max(0.,v))
    if sigma>np.sqrt(TINY):
        marginal=cov@w/sigma
        absolute=w*marginal
        relative=absolute/sigma
        np.testing.assert_allclose([absolute.sum(),relative.sum()],[sigma,1.],rtol=0,atol=1e-10)
    else:
        marginal=np.full(len(w),np.nan)
        absolute=np.zeros(len(w))
        relative=np.full(len(w),np.nan)
    return pd.DataFrame(dict(component=weights.index,weight=w,n=len(data),variance=v,volatility=sigma,
        annual_volatility=sigma*np.sqrt(ANNUAL),marginal=marginal,absolute=absolute,
        annual_absolute=absolute*np.sqrt(ANNUAL),relative=relative))

def actual_covariance(pieces,portfolio):
    p=portfolio.reindex(pieces.index)
    if len(p)<2:
        return pd.DataFrame(dict(component=pieces.columns,n=len(p),variance=np.nan,
                    annual_volatility=np.nan,variance_contribution=np.nan,relative=np.nan,annual_absolute=np.nan))
    np.testing.assert_allclose(pieces.sum(axis=1),p,rtol=0,atol=1e-11)
    centered=pieces-pieces.mean()
    cov=centered.mul(p-p.mean(),axis=0).sum()/(len(p)-1)
    v=p.var(ddof=1)
    share=cov/v if v>TINY else cov*np.nan
    annual_abs=cov/np.sqrt(v)*np.sqrt(ANNUAL) if v>TINY else cov*np.nan
    np.testing.assert_allclose(cov.sum(),v,rtol=0,atol=1e-13)
    if v>TINY:
        np.testing.assert_allclose(share.sum(),1.,rtol=0,atol=1e-9)
    return pd.DataFrame(dict(component=pieces.columns,n=len(p),variance=v,annual_volatility=np.sqrt(v*ANNUAL),
         variance_contribution=cov.to_numpy(),relative=share.to_numpy(),annual_absolute=annual_abs.to_numpy()))

def rolling_covariance(pieces,r,windows=WINDOWS):
    frames=[]
    for width in windows:
        v=r.rolling(width).var()
        cov=pieces.rolling(width).cov(r)
        check=cov.dropna(how="any").index
        np.testing.assert_allclose(cov.loc[check].sum(axis=1),v.loc[check],rtol=0,atol=1e-12)
        valid=v.where(v>TINY)
        frames.append(pd.concat({"relative":cov.div(valid,axis=0),
            "annual_absolute":cov.div(np.sqrt(valid),axis=0)*np.sqrt(ANNUAL)},
            names=["unit"]).rename_axis(index=["unit","date"]).reset_index().assign(window=width))
    return pd.concat(frames,ignore_index=True)

def condition_labels(assets):
    valid=assets.dropna()
    eq=(valid.growth+valid.dividend)/2
    wealth=(1+eq).cumprod()
    dd=wealth/wealth.cummax().clip(lower=1)-1
    q=eq.quantile(.1)
    return eq,dd,q,{
        "all":valid.index,
        "growth_down":valid.index[valid.growth.lt(0)],
        "dividend_down":valid.index[valid.dividend.lt(0)],
        "both_down":valid.index[valid.growth.lt(0)&valid.dividend.lt(0)],
        "equal_worst_10pct":valid.index[eq.le(q)],
        "equal_drawdown_10pct":valid.index[dd.le(-.10)],
    }

def summarize_returns(r):
    x=r.dropna()
    n=len(x)
    if not n:
        return dict(n=0,daily_mean=np.nan,daily_volatility=np.nan,cagr=np.nan,
                    volatility=np.nan,sharpe=np.nan,return_total=np.nan,mdd=np.nan)
    mean=x.mean()
    std=x.std(ddof=1)
    wealth=(1+x).cumprod()
    end=wealth.iloc[-1]
    return dict(n=n,daily_mean=mean,daily_volatility=std,cagr=end**(ANNUAL/n)-1,
          volatility=std*np.sqrt(ANNUAL),sharpe=mean/std*np.sqrt(ANNUAL) if std>1e-12 else np.nan,
          return_total=end-1,mdd=(wealth/wealth.cummax().clip(lower=1)-1).min())

def causal_scale(paths,reference="A",window=120):
    # Shift once so the current full-session return cannot set its own multiplier.
    volatility=paths.rolling(window).std().shift(1)
    ratios=volatility.replace(0.,np.nan).rdiv(volatility[reference],axis=0)
    ratios=ratios.mask(volatility.eq(0)&volatility[reference].notna().to_numpy()[:,None],1.).clip(0.,1.)
    return ratios

def equirisk(paths):
    annual=paths.std(ddof=1)
    a_multiple=(annual["A"]/annual.where(annual>1e-12))
    common=(annual.min()/annual.where(annual>1e-12))
    causal=causal_scale(paths)
    valid=causal.dropna().index
    output=[]
    for group in paths:
        for tag,mult,days in (("original",1.,paths.index),("expost_A",a_multiple[group],paths.index),
                            ("expost_common_min",common[group],paths.index),
                            ("causal_unscaled_comparator",1.,valid),
                            ("causal_120_cap",causal[group],valid)):
            scale=pd.Series(mult,index=days) if np.isscalar(mult) else mult.reindex(days)
            r=paths.loc[days,group]*scale
            output.append(dict(group=group,diagnostic=tag,start=days.min(),end=days.max(),
               multiplier_mean=scale.mean(),multiplier_min=scale.min(),multiplier_max=scale.max(),
               fraction_scaled=scale.lt(1-1e-12).mean(),**summarize_returns(r)))
    return pd.DataFrame(output),causal

def merged_bond(pieces):
    return pieces.assign(bond=pieces.bond+pieces.corporate_bond,
                         dividend=pieces.dividend+pieces.corporate_equity).drop(columns=["corporate_bond","corporate_equity"])

def conditions(assets,modules,result,group,scope):
    eq,_,q,labels=condition_labels(assets)
    rows=[]
    cross=[]
    risks=[]
    bottom=merged_bond(result["bottom"])
    portfolio=result["r"]
    basemeta=dict(scope=scope,group=group)
    for name,days in labels.items():
        z=assets.loc[days]
        y=portfolio.loc[days]
        bond=result["module"].loc[days,"bond"]
        elite=eq.loc[days]
        n=len(days)
        averaged=dict(zip(["avg_growth","avg_dividend","avg_bond"],z.mean().to_numpy(),strict=True))
        rows.append(basemeta|dict(condition=name,n=n,quality=quality(n),tail_q10=q,
           **averaged,avg_equal=elite.mean(),positive_bond=z.bond.gt(0).mean(),
           mean_bond_pnl_share=bond.mean(),avg_portfolio=y.mean(),
           daily_portfolio_vol=y.std(),annual_portfolio_vol=y.std()*np.sqrt(ANNUAL),
           pnl_vs_equal=(y-elite).mean(),
           equal_loss_mitigation=((-elite).clip(lower=0)-(-y).clip(lower=0)).mean(),
           debt_pnl_loss_mitigation=((-y+bond).clip(lower=0)-(-y).clip(lower=0)).mean()))
        for level,source, pairs in (("asset",z,ASSET_PAIRS),("module",modules.reindex(days),MODULE_PAIRS)):
            for a,b in pairs:
                count,r,s=pair_stats(source[a],source[b])
                cross.append(basemeta|dict(condition=name,level=level,left=a,right=b,n=count,
                     pearson=r,spearman=s,quality=quality(count)))
        for level,matrix in (("bottom",bottom),("module",result["module"])):
            risks.append(actual_covariance(matrix.loc[days],y).assign(**basemeta,condition=name,level=level,quality=quality(n)))
    return rows,cross,risks
