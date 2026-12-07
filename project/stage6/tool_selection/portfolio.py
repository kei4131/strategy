"""Small, auditable diagnostics on the reviewed B1-R1 data cache."""
import numpy as np
import pandas as pd

from ..portfolio_marginal.engine import eligible_intervals, ideal_book, metrics, returns_path

CORE = {"D": "ETF_512890", "B": "ETF_511010"}
BLOCKED = [
    ("007364/007365 daily", "annual_only", "007364 six official years; partial cash-action audit and missing publication timestamps"),
    ("H00300", "conditional_index_only", "CSI provider definition; no independently verified matched daily history"),
    ("510300", "conditional_tool_only", "2012 share conversion and 2026 cash event checked; incomplete actions/execution"),
    ("518880 and links", "conditional_tool_only", "official launch conversion and annual NAV cross-check; incomplete corporate/event and historical quoting coverage"),
    ("513500 and links", "paused_execution", "2022 split bridged, but missing full total return, point-in-time FX/disclosure and limits history"),
    ("rotation OTC", "paused_execution", "application confirmation, cash availability and fees differ from frozen ETF execution"),
    ("511580 as same short leg", "different_exposure", "new 0–3y Treasury and policy exposure; 2024 benchmark change not spliced"),
]


def chain(data, series):
    intervals = data.increments(series)
    if not np.isfinite(intervals.v).all() or (intervals.v <= -1).any():
        raise ValueError(f"Invalid economic increments: {series}")
    return intervals, returns_path(intervals)


def paired_panel(intervals, levels, calendar):
    panel = pd.concat(levels, axis=1, join="inner").sort_index()
    selected = eligible_intervals(panel.index, calendar, "daily")
    for i, (start, end) in enumerate(zip(panel.index[:-1], panel.index[1:]), 1):
        if not selected[i]:
            continue
        for endpoint in intervals:
            if (start, end) not in endpoint.index:
                selected[i] = False
                break
            quote = endpoint.loc[(start, end)]
            if pd.isna(quote.start_valuation_utc) or pd.isna(quote.valuation_utc):
                raise ValueError("Missing actual valuation clock on strict paired interval")
            if (pd.Timestamp(quote.start_valuation_utc) != start.tz_localize("UTC") + pd.Timedelta(hours=7)
                    or pd.Timestamp(quote.valuation_utc) != end.tz_localize("UTC") + pd.Timedelta(hours=7)):
                raise ValueError("Incompatible clock for strict domestic exchange-close interval")
    return panel, selected


def frozen_endpoint_bridge(data, asset, returns):
    gaps = returns.loc[returns.start.ne(returns.end.shift())].iloc[1:]
    if gaps.empty:
        return returns, []
    archive_path = "project/results_stage5/portfolio_risk/asset_returns.csv.gz"
    from ..portfolio_marginal.data import ROOT, digest, verified
    import json
    archived_manifest = "project/results_stage5/portfolio_risk/release_manifest.json"
    expected = json.loads((ROOT / archived_manifest).read_text(encoding="utf-8"))["sha256"][archive_path]
    verified(ROOT / archive_path, expected)
    data.hashes[archived_manifest] = digest(ROOT / archived_manifest)
    archive = data.tracked(archive_path, parse_dates=["date"])
    bridges, log = [], []
    for ix, new in gaps.iterrows():
        start, end = returns.loc[ix-1,"end"], new.start
        window = data.calendar.get_loc(end) - data.calendar.get_loc(start)
        saved = archive.loc[archive.scope.eq("etf_main") & archive.kind.eq("endpoint")
                            & archive.date.eq(end) & archive.interval_sessions.eq(window)]
        if len(saved)!=1 or asset!="D" or (str(start.date()),str(end.date()))!=("2021-10-21","2021-10-25"):
            raise ValueError("Unknown gap in historical economic path")
        value = float(saved.dividend.iloc[0])
        points = data.points(CORE[asset])
        action_path = data.metadata.at[CORE[asset],"path"].replace("_raw.csv","_actions.csv")
        actions = data.tracked(action_path, parse_dates=["date"])
        events = actions.loc[actions.date.gt(start) & actions.date.le(end)]
        if len(events)!=1 or events.date.iloc[0]!=end:
            raise ValueError("Missing sole known split on documented bridge")
        action = events.iloc[0]
        independent = (points.loc[end]*action.shares_per_old_share
                       + action.dividend_per_old_share)/points.loc[start]-1
        if abs(independent-value)>1e-12:
            raise ValueError("Frozen cash and split adjusted quote bridge disagrees")
        bridges.append(dict(start=start,end=end,v=value,start_valuation_utc=None,valuation_utc=None))
        log.append(dict(asset=CORE[asset],start=start,end=end,v=value,sessions=window,
                        raw_close_ratio=points.loc[end]/points.loc[start]-1,
                        shares_per_old_share=action.shares_per_old_share,
                        independent_economic_return=independent,
                        source=archive_path,strict_daily=False))
    bridged = pd.concat([returns,pd.DataFrame(bridges)],ignore_index=True).sort_values("start").reset_index(drop=True)
    return bridged, log


def bond_controls(data):
    holdings = {}
    indices, bridges = [], []
    for asset, series in CORE.items():
        meta = data.metadata.loc[series]
        if meta.basis != "raw_etf_economic" or meta.crosscheck != "prior_audited_quote_actions":
            raise ValueError("Core sleeve lost reviewed economic status")
        raw = data.increments(series)
        returns, repaired = frozen_endpoint_bridge(data, asset, raw)
        bridges.extend(repaired)
        holdings[asset] = returns_path(returns)
        intervals = returns.set_index(["start", "end"], verify_integrity=True)
        indices.append(intervals)
    common, eligible = paired_panel(indices, holdings, data.calendar)
    asset_returns = common.pct_change(fill_method=None)
    co_down = (asset_returns.D.lt(0) & asset_returns.B.lt(0)).to_numpy() & eligible
    summary, attribution, daily = [], [], []
    for control in ("B", "C"):
        levels = common.copy()
        if control == "C":
            levels["C"] = 1.0
        nav, values, pnl = ideal_book(levels[["D", control]], [.5, .5], "M1")
        total, _, components = metrics(nav, values, pnl, eligible, "daily", data.calendar)
        expected_terminal = .5 * levels.D.iloc[-1] / levels.D.iloc[0] + .5 * levels[control].iloc[-1] / levels[control].iloc[0]
        max_path_error = float(np.abs(nav.nav / nav.nav.iloc[0] - (.5 * levels.D / levels.D.iloc[0]
                                  + .5 * levels[control] / levels[control].iloc[0])).max())
        if max_path_error > 1e-12 or abs(nav.nav.iloc[-1] / nav.nav.iloc[0] - expected_terminal) > 1e-12:
            raise ValueError("Fixed exposure independent identity failed")
        rr = nav.nav.pct_change(fill_method=None)
        summary.append(dict(id=f"dividend_50_{control}", observations=len(common), strict_intervals=int(eligible.sum()),
                            non_strict_bridges=len(common)-1-int(eligible.sum()),
                            stock_bond_both_down=int(co_down.sum()), mean_return_in_both_down=rr.iloc[co_down].mean(),
                            terminal_replication_max_abs_error=max_path_error, **total))
        attribution.extend(dict(id=f"dividend_50_{control}", **v) for v in components)
        daily.append(nav.nav.rename(f"dividend_50_{control}"))
    stress = asset_returns.assign(both_down=co_down, strict=eligible)
    for s in daily:
        stress[s.name] = s.pct_change(fill_method=None)
    joint = stress.loc[stress.both_down].nsmallest(10, "dividend_50_B").reset_index(names="end")
    return summary, attribution, common, joint, bridges


def annual_nav(data, label, start, end):
    _, nav = chain(data, label)
    if start not in nav.index or end not in nav.index:
        raise ValueError(f"Missing actual endpoint: {label}")
    return nav.loc[end] / nav.loc[start] - 1


def official_years(data, common, annual):
    years = annual.loc[annual.code.eq("007364")].sort_values("year")
    if list(years.year) != list(range(2020, 2026)) or not years.passed.all():
        raise ValueError("Six audited years required for the annual diagnostic")
    calendar_ends = pd.Series(data.calendar, index=data.calendar).groupby(data.calendar.year).max()
    rows = []
    for row in years.itertuples():
        start, end = (calendar_ends[row.year-1], calendar_ends[row.year])
        short = annual_nav(data, "NAV_007364", start, end)
        if abs(short-row.manager_reported)>row.tolerance:
            raise ValueError("Short policy annual figure failed annual recheck")
        comparison = common.loc[[start, end]]
        rows.append(dict(year=row.year, start=start, end=end,
                         short_A_official=row.manager_reported, short_A_rebuilt=short,
                         difference=short-row.manager_reported, tolerance=row.tolerance,
                         short_C_issuer_report={2023:.0267, 2024:.0380, 2025:.0104}.get(row.year),
                         dividend=comparison.D.iloc[1]/comparison.D.iloc[0]-1,
                         medium=comparison.B.iloc[1]/comparison.B.iloc[0]-1, cash=0.,
                         use="annual_NAV_crosscheck_and_mixed_endpoint_diagnostic_only"))
    result = pd.DataFrame(rows)
    span = (result.end.iloc[-1]-result.start.iloc[0]).days
    equity_gross = (1+result.dividend).prod()
    endpoints = []
    for col in ("short_A_official", "medium", "cash"):
        fixed = .5*equity_gross + .5*(1+result[col]).prod()
        endpoints.append(dict(sleeve=col, start=result.start.iloc[0], end=result.end.iloc[-1],
                              years=len(result), cumulative=fixed-1, cagr=fixed**(365.25/span)-1,
                              scope="six complete fiscal-year endpoints; annual NAV vs market economic levels; no daily short path"))
    return result, endpoints


def supplemental_audit(data):
    calendar_ends = pd.Series(data.calendar, index=data.calendar).groupby(data.calendar.year).max()
    rows = []
    for code, label, year, expected, ref in [
        ("518880", "NAV_518880", 2024, .2745, "GOLD_AR"),
        ("518880", "NAV_518880", 2025, .5755, "GOLD_AR"),
        ("510300", "NAV_510300", 2025, .2082, "CN3"),
    ]:
        first, last = calendar_ends[year-1], calendar_ends[year]
        result = annual_nav(data, label, first, last)
        rows.append(dict(code=code, label=label, year=year, start=first, end=last, reported=expected,
                         reconstructed=result, raw_difference=result-expected, tolerance=.00015,
                         passed=bool(abs(result-expected)<=.00015), source_id=ref,
                         scope="annual NAV audit only; no exchange execution admission"))
    for code in ("518880", "513500"):
        market, nav = data.points("ETF_"+code), data.points("NAV_"+code)
        joined = pd.concat({"price":market, "nav":nav},axis=1,join="inner").dropna()
        gap = joined.price/joined.nav-1
        rows.append(dict(code=code, label="market-close_vs_NAV_same_date_label", start=gap.index[0], end=gap.index[-1],
                         observations=len(gap), median=gap.median(), p05=gap.quantile(.05), p95=gap.quantile(.95),
                         scope="descriptive hindsight premium; no historical public availability or synchronous quote assumed"))
    return rows


def rotation_exposure(state):
    growth_and_red = {"G": (.75,.25), "V": (.25,.75), "waiting": (0.,0.)}
    g, r = growth_and_red[state]
    return dict(state=state, growth=.25*g, total_dividend=.25+.25*r,
                bond=.5, cash=.25*(1-g-r))
