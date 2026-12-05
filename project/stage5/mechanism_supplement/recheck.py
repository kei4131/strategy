"""Compare a separate original run and independently recompute selected statistics."""

import numpy as np
import pandas as pd

from .events import HORIZONS

ATOL = 1e-10
RTOL = 1e-9


def compare_files(original, replay):
    checks = []
    mapping = {
        "stationarity_tests": "ADF/KPSS, including 24 paired log-ratio specifications",
        "cointegration_tests": "all original regressions and eligibility decisions",
        "mean_reversion": "full AR(1) and half-life table",
        "event_intervals": "continuous extreme intervals",
        "independent_events": "event eligibility and nonoverlap flags",
        "forward_relative_returns": "all horizon counts and distributions",
        "index_return_decomposition": "price and total return differences",
        "rolling_statistics": "all rolling results",
        "structural_breaks": "structure tests and dates",
    }
    for name,note in mapping.items():
        a,b = (pd.read_csv(path/f"{name}.csv") for path in (original,replay))
        pd.testing.assert_frame_equal(a,b,check_exact=False,atol=ATOL,rtol=RTOL,check_dtype=False)
        numeric = a.select_dtypes(include="number").columns
        delta = np.abs(a[numeric]-b[numeric]).to_numpy()
        worst = np.nanmax(delta) if delta.size and np.isfinite(delta).any() else 0.
        checks.append(dict(check=name,method="original_module_rerun_in_separate_output",
                           stored=len(a),recomputed=len(b),max_abs_difference=worst,
                           absolute_tolerance=ATOL,relative_tolerance=RTOL,detail=note,passed=True))
    return checks


def independent(original, panel, signal):
    output = []

    def row(name, expected, actual, detail=""):
        np.testing.assert_allclose(actual,expected,atol=ATOL,rtol=RTOL)
        output.append(dict(check=name,method="separate_calculation",stored=expected,recomputed=actual,
                           max_abs_difference=abs(actual-expected),absolute_tolerance=ATOL,
                           relative_tolerance=RTOL,detail=detail,passed=True))

    station = pd.read_csv(original/"stationarity_tests.csv")
    ratios = station[station.series.eq("log_ratio")]
    row("log_ratio_paired_specs",24,len(ratios.drop_duplicates(["sample","index_kind","form"])))
    row("log_ratio_ADF_5pct_rejections",0,int(ratios.query("test == 'ADF'").reject_05pct.sum()))
    row("log_ratio_KPSS_5pct_rejections",24,int(ratios.query("test == 'KPSS'").reject_05pct.sum()))
    coint = pd.read_csv(original/"cointegration_tests.csv")
    free = coint[coint.method.eq("engle_granger_mackinnon")].copy()
    key = ["sample","index_kind","form"]
    for asset in ("growth","dividend"):
        level = station[station.series.eq(f"log_{asset}")].pivot(index=key,columns="test",values="reject_05pct")
        diff = station[station.series.eq(f"dlog_{asset}")].pivot(index=key,columns="test",values="reject_05pct")
        ok = ~level.ADF & level.KPSS & diff.ADF & ~diff.KPSS
        free = free.merge(ok.rename(asset),on=key,validate="many_to_one")
    row("I1_gate",int(coint[coint.method.eq("engle_granger_mackinnon")].eligible.sum()),int((free.growth&free.dividend).sum()))
    row("gated_EG_5pct_rejects",0,int((free.growth&free.dividend&free.statistic.lt(free.critical_05)).sum()))
    ar = pd.read_csv(original/"mean_reversion.csv")
    for obj in ar.query("sample == 'joint_strategy_2014' and series == 'log_ratio'").itertuples():
        v = panel.loc[obj.start:obj.end,f"log_ratio_{obj.index_kind}"].dropna().to_numpy()
        x,y = v[:-1],v[1:]
        phi = np.cov(x,y,ddof=0)[0,1]/np.var(x)
        row(f"OLS_phi_{obj.index_kind}",obj.phi,phi)
    ranks = signal[signal.percentile_5y.notna()]
    positions = [(panel.index.get_loc(day),side) for day,side in ranks.candidate.items()
                 if side in ("growth","dividend") and (
                     panel.index.get_loc(day)==0 or signal.candidate.get(panel.index[panel.index.get_loc(day)-1]) != side)]
    row("merged_state_runs",len(pd.read_csv(original/"event_intervals.csv")),len(positions))
    have = panel[["log_ratio_price","log_ratio_total","frozen_log_ratio_price"]].notna().all(axis=1).to_numpy()
    table = pd.read_csv(original/"forward_relative_returns.csv")
    for h in HORIZONS:
        for side in ("growth","dividend"):
            end, accepted = -1,0
            for p,direction in positions:
                if direction==side and p>=end and p+h<len(have) and have[p:p+h+1].all():
                    end,accepted=p+h,accepted+1
            expected = table.query("horizon == @h and direction == @side").independent_nonoverlap.unique()
            assert len(expected)==1
            row(f"nonoverlap_{side}_{h}",expected[0],accepted)
    decomp = pd.read_csv(original/"index_return_decomposition.csv")
    for r in decomp.itertuples():
        price = panel.loc[[r.start,r.end],"ratio_price"].to_numpy()
        total = panel.loc[[r.start,r.end],"ratio_total"].to_numpy()
        row(f"reinvestment_{r.sample}",r.relative_reinvestment_log_wedge,np.log((total[1]/total[0])/(price[1]/price[0])))
    return output
