"""Stationarity, Engle–Granger, persistence and structural diagnostics."""

import warnings

import numpy as np
import pandas as pd
from statsmodels.api import OLS, add_constant
from statsmodels.stats.diagnostic import acorr_ljungbox, breaks_cusumolsresid
from statsmodels.tsa.stattools import acf, adfuller, coint, kpss, pacf, zivot_andrews

from .config import ALPHAS, FORMS, STEP, WINDOWS


def with_warnings(method, *args, **kwargs):
    with warnings.catch_warnings(record=True) as notes:
        warnings.simplefilter("always")
        result = method(*args, **kwargs)
    return result, " | ".join(str(note.message).strip().replace("\n", " ") for note in notes)


def decisions(critical, stat, *, left):
    return {f"reject_{round(a * 100):02d}pct": bool(stat < v if left else stat > v)
            for a, v in zip(ALPHAS, critical)}


def max_lag(n):
    return min(20, int(12 * (n / 100) ** .25))


def stationarity(value, form):
    x = value.dropna()
    info = dict(form=form, n_input=len(x), start=x.index[0], end=x.index[-1])
    (stat, p, lag, n, crit, _), note = with_warnings(
        adfuller, x.to_numpy(), regression=form, autolag="AIC", maxlag=max_lag(len(x)))
    cut = [crit[f"{int(100*a)}%"] for a in ALPHAS]
    rows = [dict(**info, test="ADF", null="unit_root", statistic=stat, p_value=p, lags=lag,
                 n=n, critical_01=cut[0], critical_05=cut[1], critical_10=cut[2], warning=note,
                 **decisions(cut, stat, left=True))]
    (stat, p, lag, crit), note = with_warnings(kpss, x.to_numpy(), regression=form, nlags="auto")
    cut = [crit[f"{int(100*a)}%"] for a in ALPHAS]
    rows.append(dict(**info, test="KPSS", null="level_stationary" if form == "c" else "trend_stationary",
                     statistic=stat, p_value=p, lags=lag, n=len(x), critical_01=cut[0], critical_05=cut[1],
                     critical_10=cut[2], warning=note, **decisions(cut, stat, left=False)))
    return rows


def integration(rows):
    level = {r["test"]: r["reject_05pct"] for r in rows[0]}
    differenced = {r["test"]: r["reject_05pct"] for r in rows[1]}
    if level == {"ADF": False, "KPSS": True} and differenced == {"ADF": True, "KPSS": False}:
        return "consistent_I1"
    if level == {"ADF": False, "KPSS": True} and differenced["ADF"]:
        return "mixed_difference_evidence"
    return "inconclusive_I1"


def regression(y, x, form):
    exog = {"x": np.asarray(x)}
    if form == "ct":
        exog["trend"] = np.arange(len(x)) / len(x)
    model = OLS(np.asarray(y), add_constant(pd.DataFrame(exog))).fit()
    return model, pd.Series(model.resid.to_numpy(), index=y.index)


def engle_granger(y, x, form, *, eligibility="consistent_I1"):
    model, residual = regression(y, x, form)
    (stat, p, critical), note = with_warnings(
        coint, y.to_numpy(), x.to_numpy(), trend=form, maxlag=max_lag(len(y)), autolag="aic")
    (lag_result, _note) = with_warnings(
        adfuller, residual.to_numpy(), regression="n", maxlag=max_lag(len(y)), autolag="AIC")
    stats = dict(method="engle_granger_mackinnon", null="no_cointegration", form=form,
                 eligible=(eligibility == "consistent_I1"), integration_check=eligibility,
                 alpha=model.params["const"], beta=model.params["x"], trend=model.params.get("trend", np.nan),
                 statistic=stat, p_value=p, residual_adf_lags=lag_result[2], n=len(y),
                 critical_01=critical[0], critical_05=critical[1], critical_10=critical[2], warning=note,
                 **decisions(critical, stat, left=True))
    return stats, residual


def half_life(phi, low, high, adequate):
    if not adequate or not (0 < low <= phi <= high < 1) or 1 - phi < 1e-3:
        return np.nan, np.nan, np.nan, "unreliable"
    use = lambda p: -np.log(2) / np.log(p)
    return use(phi), use(low), use(high), "estimated"


def reversion(x, *, estimated_residual=False):
    x = x.dropna()
    lag = x.to_numpy()[:-1]
    current = x.to_numpy()[1:]
    lags = min(20, int(4 * (len(current) / 100) ** (2/9)))
    model = OLS(current, add_constant(lag)).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    resid = model.resid
    phi = model.params[1]
    low, high = model.conf_int()[1]
    lb = acorr_ljungbox(resid, lags=[10, 20], model_df=1, return_df=True)
    adequate = lb["lb_pvalue"].min() >= .05 and not estimated_residual
    life, lower, upper, status = half_life(phi, low, high, adequate)
    return dict(alpha=model.params[0], phi=phi, ci_low=low, ci_high=high, n=len(current), hac_lags=lags,
                residual_acf_1=acf(resid, nlags=1)[1], lb_p10=lb["lb_pvalue"].iloc[0],
                lb_p20=lb["lb_pvalue"].iloc[1], half_life=life, half_life_low=lower, half_life_high=upper,
                half_life_status=status, residual_generated=estimated_residual,
                ar_diagnostic=("generated_residual_ci_descriptive" if estimated_residual else
                               "residual_autocorrelation" if not adequate else "no_lb_rejection_at_5pct"))


def correlogram(series):
    nlag = min(40, len(series) // 3)
    a, a_ci = acf(series, nlags=nlag, alpha=.05, fft=True)
    p, p_ci = pacf(series, nlags=nlag, alpha=.05, method="ywm")
    return pd.DataFrame(dict(lag=range(nlag + 1), acf=a, acf_low=a_ci[:, 0], acf_high=a_ci[:, 1],
                             pacf=p, pacf_low=p_ci[:, 0], pacf_high=p_ci[:, 1]))


def terminal_windows(panel, sizes=WINDOWS, step=STEP, *, include_last=True):
    for size in sizes:
        endpoints = list(range(size, len(panel) + 1, step))
        if include_last and len(panel) >= size and endpoints[-1] != len(panel):
            endpoints.append(len(panel))
        for end in endpoints:
            yield size, panel.iloc[end - size:end]


def rolling(panel, kind, *, sizes=WINDOWS, step=STEP, include_last=True):
    records = []
    cols = [f"log_growth_{kind}", f"log_dividend_{kind}", f"log_ratio_{kind}"]
    for width, frame in terminal_windows(panel, sizes, step, include_last=include_last):
        g, d, ratio = (frame[k] for k in cols)
        if frame[cols].isna().any().any():
            continue
        rev = reversion(ratio)
        correlation = g.diff().corr(d.diff())
        for form in FORMS:
            adf, kp = stationarity(ratio, form)
            model, _ = regression(g, d, form)
            records.append(dict(kind=kind, start=frame.index[0], end=frame.index[-1], width=width,
                                n=width, n_daily_return_pairs=width-1, form=form, log_mean=ratio.mean(),
                                log_sd=ratio.std(), ratio_mean=np.exp(ratio).mean(), ratio_sd=np.exp(ratio).std(),
                                adf_p=adf["p_value"], kpss_p=kp["p_value"], adf_stat=adf["statistic"],
                                kpss_stat=kp["statistic"], adf_reject_05=adf["reject_05pct"],
                                kpss_reject_05=kp["reject_05pct"], phi=rev["phi"], phi_lo=rev["ci_low"],
                                phi_hi=rev["ci_high"], half_life=rev["half_life"],
                                half_life_status=rev["half_life_status"], beta=model.params["x"],
                                return_correlation=correlation))
    return pd.DataFrame(records)


def segment_breaks(x, *, trim=.15, max_breaks=3):
    """Greedy mean-shift segmentation with a common BIC penalty, descriptive dates."""
    n = len(x)
    values = np.asarray(x, float)
    cum, sq = np.r_[0, np.cumsum(values)], np.r_[0, np.cumsum(values ** 2)]
    minimum = max(25, int(trim * n))
    cuts = [0, n]

    def sse(a, b):
        return sq[b] - sq[a] - (cum[b] - cum[a]) ** 2 / (b - a)

    best = max(sse(0, n), 1e-30)
    for _ in range(max_breaks):
        winner = None
        for a, b in zip(cuts, cuts[1:]):
            middle = np.arange(a + minimum, b - minimum + 1)
            if not len(middle):
                continue
            candidate = best - sse(a, b) + sse(a, middle) + sse(middle, b)
            k = int(candidate.argmin())
            item = (float(candidate[k]), int(middle[k]))
            winner = item if winner is None or item < winner else winner
        if winner is None or n * np.log(max(winner[0], 1e-30) / best) + 2 * np.log(n) >= 0:
            break
        best = max(winner[0], 1e-30)
        cuts = sorted([*cuts, winner[1]])
    return cuts[1:-1]


def structure(ratio, g, d):
    rows = []
    for form in (*FORMS, "t"):
        for trim in (.10, .15, .20):
            (stat, p, crit, lag, idx), note = with_warnings(
                zivot_andrews, ratio.to_numpy(), trim=trim, regression=form, autolag="AIC",
                maxlag=max_lag(len(ratio)))
            cut = [crit[f"{int(100*a)}%"] for a in ALPHAS]
            rows.append(dict(test="zivot_andrews", null="unit_root", form=form, trim=trim, lags=lag,
                             estimate_date=ratio.index[idx], statistic=stat, p_value=p, critical_01=cut[0],
                             critical_05=cut[1], critical_10=cut[2], warning=note,
                             **decisions(cut, stat, left=True)))
    frame = pd.concat([g.diff(), d.diff()], axis=1).dropna()
    model = OLS(frame.iloc[:, 0], add_constant(frame.iloc[:, 1])).fit()
    stat, p, crit = breaks_cusumolsresid(model.resid, ddof=2)
    rows.append(dict(test="cusum_ols_return_model", null="stable_return_regression", form="c",
                     statistic=stat, p_value=p, critical_01=crit[0][1], critical_05=crit[1][1],
                     critical_10=crit[2][1], warning="asymptotic; serial dependence can distort size",
                     **decisions([c[1] for c in crit], stat, left=False)))
    for trim in (.10, .15, .20):
        cuts = segment_breaks(ratio.diff().dropna(), trim=trim)
        for j, index in enumerate(cuts or [None], 1):
            rows.append(dict(test="greedy_bic_relative_return_mean", form="c", trim=trim,
                             break_no=j if index is not None else 0,
                             estimate_date=ratio.index[index + 1] if index is not None else pd.NaT,
                             warning="exploratory, no calibrated p-value; full-sample timing"))
    return rows
