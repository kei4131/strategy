"""State interactions, near-unit-root robustness and trailing diagnostics."""

import warnings

from arch.unitroot import DFGLS, PhillipsPerron
import numpy as np
import pandas as pd
from statsmodels.api import OLS, add_constant
from statsmodels.stats.diagnostic import acorr_ljungbox, breaks_cusumolsresid, het_arch

from .events import HORIZONS, KINDS, STATES, count_nonoverlap, matched_labels, summary
from .prediction import correlation


def interactions(level, state):
    distance = level - level.shift(1).rolling(1250, min_periods=750).mean()
    g,d = state.eq("growth").astype(float),state.eq("dividend").astype(float)
    return pd.DataFrame(dict(distance=distance,growth=g,dividend=d,growth_x=g*distance,dividend_x=d*distance)).where(
        state.notna(), axis=0)


def state_models(panel, state):
    rows = []
    for kind in KINDS:
        level = panel[f"log_ratio_{kind}"]
        regressors = interactions(level,state)
        for h in (1,*HORIZONS):
            y = matched_labels(panel,h)[kind]
            data = regressors.assign(y=y).dropna()
            for side in STATES[:3]:
                observed = y.where(state.eq(side)).dropna()
                rows.append(dict(kind=kind,horizon=h,type="conditional_log_return",term=side,**summary(observed),
                                 start=observed.index.min(),end=observed.index.max(),
                                 mean_abs=observed.abs().mean(), sd=observed.std(), inference="descriptive"))
            model = OLS(data.y,add_constant(data.drop(columns="y"))).fit()
            ranks = np.linalg.matrix_rank(model.model.exog)
            for name, coefficient in model.params.items():
                rows.append(dict(kind=kind,horizon=h,type="interaction_ols",term=name,coefficient=coefficient,
                                 n=len(data),start=data.index.min(),end=data.index.max(),rank=ranks,r2=model.rsquared,
                                 inference="exploratory_state_exposure_few_independent_episodes"))
    return pd.DataFrame(rows)


def unit_root(x, form, settings):
    result = []
    for name, lags in settings:
        with warnings.catch_warnings(record=True) as ws:
            warnings.simplefilter("always")
            model = (DFGLS if name=="DFGLS" else PhillipsPerron)(x.to_numpy(),trend=form,lags=lags)
            stat, p, crit = model.stat,model.pvalue,model.critical_values
            result.append(dict(test=name,form=form,lags=model.lags,statistic=stat,p=p,n=model.nobs,
                               critical_01=crit["1%"],critical_05=crit["5%"],critical_10=crit["10%"],
                               reject_05=stat<crit["5%"],warning="; ".join(str(w.message) for w in ws)))
    return result


def ar_diagnostics(x):
    fit = OLS(x.to_numpy()[1:],add_constant(x.to_numpy()[:-1])).fit()
    resid = fit.resid
    ljung = acorr_ljungbox(resid, lags=[10,20],model_df=1,return_df=True).lb_pvalue
    _stat, arch_p,*_ = het_arch(resid,nlags=10,ddof=2)
    return dict(phi=fit.params[1],lb_p10=ljung.iloc[0],lb_p20=ljung.iloc[1],arch_lm_p10=arch_p)


def robust(panel, regimes, old_rolling):
    rows = []
    test_grid = [(name,lag) for name,lags in (("DFGLS",(0,5,10,20)),("PP",(5,10,20,40))) for lag in lags]
    for label,data in regimes.items():
        gaps = panel.loc[data.index.min():data.index.max()].index.difference(data.index)
        if len(gaps):
            data = data.loc[data.index>gaps[-1]]
            label += "_continuous_tail"
        for kind in KINDS:
            field = f"log_ratio_{kind}"
            if field not in data:
                continue
            series = data[field]
            diagnostics = ar_diagnostics(series)
            for form in ("c","ct"):
                for row in unit_root(series,form,test_grid):
                    rows.append(dict(sample=label,kind=kind,start=series.index.min(),end=series.index.max(),
                                     **diagnostics,**row))
    local = old_rolling[old_rolling.half_life_status.eq("estimated")].drop_duplicates(["kind","width","start","end"])
    for r in local.itertuples():
        series = panel.loc[r.start:r.end,f"log_ratio_{r.kind}"]
        if series.isna().any() or len(series)!=r.width:
            raise ValueError("Original locally estimated window is not fully observed")
        diagnostics = ar_diagnostics(series)
        results = [row for form in ("c","ct") for row in unit_root(series,form,test_grid)]
        justified = all(row["reject_05"] for row in results) and min(
            diagnostics["lb_p10"],diagnostics["lb_p20"],diagnostics["arch_lm_p10"]) >= .05
        for row in results:
            rows.append(dict(sample="original_local_half_life",kind=r.kind,width=r.width,start=r.start,end=r.end,
                             old_half_life=r.half_life,old_phi_low=r.phi_lo,old_phi_high=r.phi_hi,
                             local_preliminary_assumptions_pass=justified,
                             **diagnostics,**row))
    return pd.DataFrame(rows)


def trailing_cusum(p,d):
    fit = OLS(p.diff().iloc[1:],add_constant(d.diff().iloc[1:])).fit()
    return breaks_cusumolsresid(fit.resid,ddof=2)[0]


def diagnostic_history(panel, state, old_rolling):
    local = old_rolling[old_rolling.form.eq("c")].copy()
    rows = []
    contiguous = state.fillna("undefined")
    streak = contiguous.groupby(contiguous.ne(contiguous.shift()).cumsum()).cumcount()+1
    labels = matched_labels(panel,60)
    episode = contiguous.ne(contiguous.shift()) & contiguous.isin(STATES[:2])
    spread = panel.log_ratio_total-panel.log_ratio_price
    for row in local.itertuples():
        date = row.end
        at = panel.index.get_loc(date)
        # Only the predeclared step grid: exclude the extra terminal row available only ex post.
        if (at+1-row.width) % 20:
            continue
        section = panel.loc[row.start:date]
        maturity = {}
        for side in STATES[:2]:
            label = labels[row.kind].where(episode & contiguous.eq(side))
            old = label.iloc[max(0,at-1250):max(0,at-59)].dropna() if at>=60 else label.iloc[:0]
            maturity[f"matured_{side}_60_n"] = len(old)
            maturity[f"matured_{side}_60_mean"] = old.mean()
        trailing = section[[f"log_growth_{row.kind}",f"log_dividend_{row.kind}"]]
        rows.append(dict(date=date,start=row.start,kind=row.kind,width=row.width,adf_p=row.adf_p,
                         kpss_p=row.kpss_p,beta=row.beta,phi=row.phi,half_life=row.half_life,
                         reinvestment_wedge_window=spread.loc[date]-spread.loc[row.start],
                         trailing_cusum_stat=trailing_cusum(trailing.iloc[:,0],trailing.iloc[:,1]),
                         state=contiguous.loc[date],
                         extreme_streak=int(streak.loc[date]) if contiguous.loc[date] in STATES[:2] else 0,
                         **maturity))
    history = pd.DataFrame(rows)
    associations = []
    variables = ("adf_p","kpss_p","beta","phi","half_life","reinvestment_wedge_window",
                 "trailing_cusum_stat","extreme_streak","matured_growth_60_mean","matured_dividend_60_mean")
    for h in HORIZONS:
        for (kind,width),frame in history.groupby(["kind","width"]):
            y = matched_labels(panel,h)[kind].reindex(frame.date).to_numpy()
            for name in variables:
                x = frame[name].to_numpy(float)
                keep = np.isfinite(x)&np.isfinite(y)
                ix = panel.index.get_indexer(frame.date[keep])
                associations.append(dict(kind=kind,width=width,horizon=h,variable=name,n=int(keep.sum()),
                                         first=frame.date[keep].min(),last=frame.date[keep].max(),
                                         nonoverlap=count_nonoverlap(ix,h),
                                         spearman=correlation(x[keep],y[keep],"Spearman") if keep.sum()>=5 else np.nan,
                                         inference="exploratory_overlapping_point_in_time"))
    return history,pd.DataFrame(associations)
