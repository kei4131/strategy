"""Point-in-time expanding forecasts and dependence-aware descriptive comparisons."""

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from .events import HORIZONS, KINDS, matched_labels, summary

BINS = [0,.1,.2,.4,.6,.8,.9,1.]
MIN_TRAIN = 500
REFIT = 20
SEED = 20261205
RESAMPLES = 999
MODELS = {"M0": [],"M1": ["full"],"M2": ["recent"],"M3": ["full","recent"]}


def groups(x):
    edges = BINS[:-1] + [np.nextafter(1., 2.)]
    return pd.cut(x, edges, right=False, labels=range(7))


def ranks_for(signal):
    return signal[["percentile_all","percentile_5y"]].set_axis(["full","recent"], axis=1).dropna()


def design(x, names):
    return np.column_stack([np.ones(len(x)), x[names].to_numpy()])


def forecast(x, y, h, *, min_train=MIN_TRAIN, refit=REFIT):
    """Fit on frozen blocks. Each label's end is strictly before the first validation date."""
    x_ok = x.notna().all(axis=1).to_numpy()
    y_ok = y.notna().to_numpy()
    positions = np.arange(len(x))
    valid_start = np.flatnonzero(x_ok)[0]
    rows = []
    for start in range(valid_start + min_train + h, len(x), refit):
        train = positions[x_ok & y_ok & (positions+h < start)]
        valid = positions[start:start+refit]
        valid = valid[x_ok[valid]]
        if len(train) < min_train or not len(valid):
            continue
        frame = pd.DataFrame(dict(date=x.index[valid], actual=y.iloc[valid].to_numpy(),
                                  boundary=x.index[start], last_train_end=x.index[train[-1]+h],
                                  n_train=len(train), session=valid))
        for model, names in MODELS.items():
            param = np.linalg.lstsq(design(x.iloc[train], names),y.iloc[train], rcond=None)[0]
            frame[model] = design(x.iloc[valid],names) @ param
        rows.append(frame)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(
        columns=["date","actual","boundary","last_train_end","n_train","session",*MODELS])


def block_indices(n, h, rng):
    size = max(20, 2*h)
    if n // size < 10:
        return None
    starts = rng.integers(0, n - size + 1, (RESAMPLES, int(np.ceil(n/size)), 1))
    return (starts + np.arange(size)).reshape(RESAMPLES,-1)[:,:n]


def correlation(x, y, method):
    if method == "Spearman":
        x, y = rankdata(x, axis=-1), rankdata(y, axis=-1)
    x = x - np.mean(x, axis=-1, keepdims=True)
    y = y - np.mean(y, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (x*y).sum(axis=-1)/np.sqrt((x*x).sum(axis=-1)*(y*y).sum(axis=-1))


def interval(values):
    return np.nanquantile(values,[.025,.975]) if np.isfinite(values).any() else (np.nan,np.nan)


def metrics(y, p):
    error = y-p
    return dict(rmse=np.sqrt(np.mean(error**2)), mae=np.mean(np.abs(error)),
                direction=np.mean(np.sign(y)==np.sign(p)))


def distribution(x, y):
    observed = y.dropna()
    return dict(**summary(y), start=observed.index.min(), end=observed.index.max(),
                status="sparse" if len(observed)<20 else "descriptive")


def experiment(panel, signal):
    x = ranks_for(signal).reindex(panel.index)
    single, joint, corr, model, predictions = [], [], [], [], []
    rng = np.random.default_rng(SEED)
    q = {name: groups(x[name]) for name in x}
    for h in HORIZONS:
        y_both = matched_labels(panel,h)
        for kind, y in y_both.items():
            matched = x.assign(y=y).dropna()
            for name in x:
                for b in range(7):
                    single.append(dict(kind=kind,horizon=h,rank=name,group=b,low=BINS[b],high=BINS[b+1],
                                       **distribution(x,y.where(q[name].eq(b)))))
            for i in range(7):
                for j in range(7):
                    joint.append(dict(kind=kind,horizon=h,full_bin=i,recent_bin=j,
                                      **distribution(x,y.where(q["full"].eq(i)&q["recent"].eq(j)))))
            boot = block_indices(len(matched),h,rng)
            for name in x:
                a,b = matched[name].to_numpy(), matched.y.to_numpy()
                for method in ("Pearson","Spearman"):
                    ci = interval(correlation(a[boot],b[boot],method)) if boot is not None else (np.nan,np.nan)
                    corr.append(dict(kind=kind,horizon=h,rank=name,method=method,n=len(a),
                                     start=matched.index.min(),end=matched.index.max(),coefficient=correlation(a,b,method),
                                     ci_low=ci[0],ci_high=ci[1],block_sessions=max(20,2*h),
                                     inference="moving_block_pointwise" if boot is not None else "insufficient_blocks"))
            path = forecast(x,y,h).assign(kind=kind,horizon=h)
            pred = path.dropna(subset=["actual"])
            predictions.append(path)
            boot = block_indices(len(pred),h,rng)
            nobs = len(matched)
            y_fit = matched.y.to_numpy()
            for name, fields in MODELS.items():
                features = design(matched,fields)
                fit = features @ np.linalg.lstsq(features,y_fit,rcond=None)[0]
                model.append(dict(kind=kind,horizon=h,model=name,sample="in_sample",
                                  n=nobs,start=matched.index.min(),end=matched.index.max(),**metrics(y_fit,fit),
                                  r2=1-np.sum((y_fit-fit)**2)/np.sum((y_fit-y_fit.mean())**2),
                                  inference="descriptive_fit"))
                if pred.empty:
                    model.append(dict(kind=kind,horizon=h,model=name,sample="expanding",n=0,inference="no_forecasts"))
                    continue
                actual,p,base = (pred[c].to_numpy() for c in ("actual",name,"M0"))
                err, err0 = (actual-p)**2,(actual-base)**2
                direction = (np.sign(actual)==np.sign(p)).astype(float)
                estimates = {}
                if boot is not None:
                    estimates["r2_ci_low"],estimates["r2_ci_high"] = interval(1-err[boot].sum(axis=1)/err0[boot].sum(axis=1))
                    estimates["direction_ci_low"],estimates["direction_ci_high"] = interval(direction[boot].mean(axis=1))
                    if name == "M3":
                        for ref in ("M1","M2"):
                            delta = err-(actual-pred[ref].to_numpy())**2
                            estimates[f"mse_minus_{ref}_ci_low"], estimates[f"mse_minus_{ref}_ci_high"] = interval(delta[boot].mean(axis=1))
                if name == "M3":
                    for ref in ("M1","M2"):
                        estimates[f"mse_minus_{ref}"] = np.mean(err-(actual-pred[ref].to_numpy())**2)
                model.append(dict(kind=kind,horizon=h,model=name,sample="expanding",n=len(pred),
                                  start=pred.date.min(),end=pred.date.max(),**metrics(actual,p),
                                  r2=1-err.sum()/err0.sum(),block_sessions=max(20,2*h),
                                  inference="moving_block_pointwise" if boot is not None else "insufficient_blocks",
                                  **estimates))
    return (pd.DataFrame(single),pd.DataFrame(joint),pd.DataFrame(corr),pd.DataFrame(model),
            pd.concat(predictions,ignore_index=True))
