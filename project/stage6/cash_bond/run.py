"""6.3.2-B1 descriptive research. Read-only inputs; no portfolio optimisation."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd

CUTOFF = pd.Timestamp("2026-12-04")
CAPITALS = (500, 1000, 1500, 3000, 5000, 10000, 30000, 50000, 100000)
DIV_006646 = {  # manager's ex-dividend day, CNY per fund share (2026-12-06 check)
    "2020-12-15": .006, "2021-06-22": .005, "2021-12-13": .006,
    "2022-06-20": .005, "2022-12-12": .005, "2023-03-27": .005,
    "2023-12-18": .005, "2024-06-11": .006,
}
MANAGER_ANNUAL_006646 = {2018: .0024, 2019: .0379, 2020: .0306, 2021: .0321,
                          2022: .0213, 2023: .0257, 2024: .0275}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def require_dates(frame: pd.DataFrame, value: str, label: str) -> pd.Series:
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame.date, errors="coerce")
    frame[value] = pd.to_numeric(frame[value], errors="coerce")
    if frame.date.isna().any() or frame.date.duplicated().any() or not frame.date.is_monotonic_increasing:
        raise ValueError(f"{label}: invalid date order/duplicates")
    if frame.date.max() > CUTOFF or frame[value].isna().any():
        raise ValueError(f"{label}: missing value or future date")
    return frame.set_index("date")[value]


def fund_returns(nav: pd.Series, dividends: dict[str, float]) -> pd.Series:
    if (nav <= 0).any():
        raise ValueError("nonpositive NAV")
    div = pd.Series(0.0, index=nav.index)
    for day, amount in dividends.items():
        date = pd.Timestamp(day)
        if date not in div.index or amount < 0:
            raise ValueError("dividend date absent / negative")
        div.loc[date] += amount
    # Distribution belongs to the old share; reinvest at ex-dividend NAV.
    return ((nav + div) / nav.shift(1) - 1).iloc[1:]


def max_dd_recovery(r: pd.Series) -> tuple[float, float, int, str]:
    wealth = (1 + r).cumprod()
    peaks = np.maximum.accumulate(np.r_[1., wealth.to_numpy()])[1:]
    dd = wealth.to_numpy() / peaks - 1
    if float(dd.min()) >= -1e-12:
        return 0.0, float(wealth.iloc[-1]), 0, "no_drawdown"
    trough = int(np.argmin(dd))
    prior_peak = peaks[trough]
    earlier = np.flatnonzero(np.r_[1., wealth.to_numpy()[:trough + 1]] >= prior_peak - 1e-12)
    peak_idx = int(earlier[-1]) - 1  # -1 means the initial value
    later = np.flatnonzero(wealth.to_numpy()[trough + 1:] >= prior_peak - 1e-12)
    if len(later):
        recovery_idx = trough + 1 + int(later[0])
        recovery = recovery_idx - peak_idx
        status = "recovered"
    else:
        recovery = len(r) - 1 - peak_idx
        status = "right_censored"
    return float(dd.min()), float(wealth.iloc[-1]), int(recovery), status


def metrics(r: pd.Series, label: str, scope: str, anchor_date: pd.Timestamp | None = None) -> dict:
    r = r.dropna().sort_index()
    if len(r) < 2 or (r <= -1).any() or r.index.duplicated().any():
        raise ValueError(f"{label}: invalid return sample")
    mdd, endpoint, recovery, status = max_dd_recovery(r)
    monthly = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    yearly = (1 + r).groupby(r.index.to_period("Y")).prod() - 1
    complete_months = monthly.iloc[1:-1]
    complete_years = yearly.iloc[1:-1]
    anchor = anchor_date if anchor_date is not None else r.index.min()
    calendar_years = max((r.index.max() - anchor).days / 365.2425, 1 / 365.2425)
    return dict(asset=label, scope=scope, anchor_date=anchor.date(), first_return_date=r.index.min().date(), end=r.index.max().date(), n=len(r),
                cumulative=endpoint - 1, cagr=endpoint ** (1 / calendar_years) - 1,
                annualized_252_sessions=endpoint ** (252 / len(r)) - 1,
                annual_vol=r.std(ddof=1) * np.sqrt(252), max_drawdown=mdd,
                recovery_sessions_or_censored_age=recovery, recovery_status=status,
                worst_day=r.min(), worst_month=complete_months.min() if len(complete_months) else None,
                worst_year=complete_years.min() if len(complete_years) else None,
                first_and_last_calendar_periods_excluded=True)


def rolling_summary(r: pd.Series, asset: str) -> list[dict]:
    out = []
    for window in (20, 60, 252):
        if len(r) < window:
            continue
        vals = (1 + r).rolling(window, min_periods=window).apply(np.prod, raw=True) - 1
        vals = vals.dropna()
        for statistic, series in (("rolling_return", vals),
                                  ("rolling_max_drawdown", (1 + r).rolling(window, min_periods=window).apply(
                                      lambda a: float(np.min(np.cumprod(a) / np.maximum.accumulate(np.r_[1., np.cumprod(a)])[1:] - 1)), raw=True).dropna())):
            out.append(dict(asset=asset, window=window, statistic=statistic, n=len(series),
                            p05=series.quantile(.05), median=series.median(), p95=series.quantile(.95),
                            minimum=series.min(), maximum=series.max()))
    return out


def one_lot(capital: int, price: float, lot: int = 100, bp: float = 3, slip_bp: float = 2, floor: float = 5) -> dict:
    if capital <= 0 or price <= 0:
        raise ValueError("invalid capital or price")
    per_lot = price * lot
    maximum = int(capital // per_lot)
    while maximum:
        notional = maximum * per_lot
        commission = max(floor, notional * bp / 10000)
        slippage = notional * slip_bp / 10000
        if notional + commission + slippage <= capital + 1e-8:
            break
        maximum -= 1
    notional = maximum * per_lot
    commission = max(floor, notional * bp / 10000) if maximum else 0.0
    slippage = notional * slip_bp / 10000
    return dict(shares=maximum * lot, amount=notional, commission=commission,
                slippage=slippage, total_explicit_cost=commission + slippage,
                idle_cash=capital - notional - commission - slippage,
                idle_pct=(capital - notional - commission - slippage) / capital,
                cost_pct_of_actual_notional=(commission + slippage) / notional if notional else None)


def fund_fee(amount: float, holding_days: int, subscription_rate=.004) -> dict:
    if amount <= 0 or holding_days < 0:
        raise ValueError("invalid subscription")
    # Standard A-class front-end rate, no unverified channel discount.
    subscription = amount * subscription_rate / (1 + subscription_rate)
    redemption_rate = .015 if holding_days < 7 else (.001 if holding_days < 30 else 0.)
    return dict(subscription_fee=subscription, redemption_fee_illustrative=(amount - subscription) * redemption_rate,
                redemption_rate=redemption_rate)


def main(repo: Path, external: Path, out: Path) -> None:
    if out.exists() and any(path.name != "raw" for path in out.iterdir()):
        raise ValueError("output directory must contain only raw inputs before first run")
    out.mkdir(parents=True, exist_ok=True)
    sources: dict[str, dict] = {}

    def input_file(label: str, path: Path) -> Path:
        if not path.exists():
            raise FileNotFoundError(path)
        sources[label] = {"path": str(path.relative_to(repo)) if path.is_relative_to(repo) else str(path), "sha256": sha256(path), "bytes": path.stat().st_size}
        return path

    returns: dict[str, pd.Series] = {}
    quality = []
    for code in ("511010", "511520"):
        p = input_file(code, repo / "project/results_stage5/portfolio_data/market" / f"{code}_diagnostic_returns.csv")
        frame = pd.read_csv(p)
        frame["date"] = pd.to_datetime(frame.date)
        if frame.date.duplicated().any() or not frame.date.is_monotonic_increasing or frame.date.max() > CUTOFF:
            raise ValueError(f"{code} invalid dates")
        r = pd.Series(pd.to_numeric(frame.cash_adjusted_return, errors="coerce").to_numpy(), index=frame.date, name=code).iloc[1:]
        if r.isna().any() or (r <= -1).any():
            raise ValueError(f"{code} invalid returns")
        returns[code] = r
        quality.append(dict(asset=code, basis="ETF raw market close + cash distribution, stage5 audited", first=frame.date.min().date(), last=frame.date.max().date(), rows=len(frame), duplicate_dates=int(frame.date.duplicated().sum()), invalid_values=int(r.isna().sum()), extreme_abs_daily_over_2pct=int(r.abs().gt(.02).sum()), cash_action_days=int(frame.cash_per_old_share.gt(0).sum()), source=str(p.relative_to(repo)), status="usable"))

    p = input_file("006646_nav", external / "006646_unit_nav_eastmoney.csv")
    nav = require_dates(pd.read_csv(p), "unit_nav", "006646")
    if abs((nav.iloc[-1] + sum(DIV_006646.values())) - 1.2195) > .0002:
        raise ValueError("006646 manager cumulative NAV cross-check failed")
    returns["006646"] = fund_returns(nav, DIV_006646)
    observed_annual = (1 + returns["006646"]).groupby(returns["006646"].index.year).prod() - 1
    annual_audit = []
    for year, published in MANAGER_ANNUAL_006646.items():
        calc = float(observed_annual[year])
        diff = calc - published
        annual_audit.append(dict(year=year, manager_published=published, recomputed=calc, difference=diff,
                                 tolerance=.0002, passed=abs(diff) <= .0002,
                                 manager_source="https://www.99fund.com/announcement/zx/upload/2025/20251218/b5d5b703f7524ada98feff7a8ad5ff60.pdf"))
    if not all(x["passed"] for x in annual_audit):
        raise ValueError("fund distribution accounting diverges from manager annual returns")
    pd.DataFrame(annual_audit).to_csv(out / "fund_return_audit.csv", index=False, encoding="utf-8-sig")
    quality.append(dict(asset="006646", basis="OTC unit NAV + manager ex-dividend cash; reinvest at ex-date NAV", first=nav.index.min().date(), last=nav.index.max().date(), rows=len(nav), duplicate_dates=int(nav.index.duplicated().sum()), invalid_values=int(nav.isna().sum()), extreme_abs_daily_over_2pct=int(returns["006646"].abs().gt(.02).sum()), cash_action_days=len(DIV_006646), source=str(p), status="usable_with_third_party_NAV_manager_endpoint_audit"))

    p = input_file("matched_equity", repo / "project/results_stage5/portfolio_risk/asset_returns.csv.gz")
    equity = pd.read_csv(p)
    equity = equity.loc[equity.scope.eq("etf_main") & equity.kind.eq("strict") & equity.interval_sessions.eq(1)].copy()
    equity.date = pd.to_datetime(equity.date)
    equity = equity.set_index("date")[["growth", "dividend"]].dropna().sort_index()
    if equity.index.duplicated().any() or equity.index.max() > CUTOFF:
        raise ValueError("matched equity dates are duplicated or beyond cutoff")

    p = input_file("gov_yield", external / "chinabond_gov_yield_2018_2026.csv")
    yields = pd.read_csv(p)
    yields.date = pd.to_datetime(yields.date)
    if yields.date.duplicated().any() or not yields.date.is_monotonic_increasing or yields.date.max() > CUTOFF:
        raise ValueError("yield date invalid")
    yields = yields.set_index("date")
    if yields.gov_10y_pct.isna().mean() > .1:
        raise ValueError("large missing 10Y yield")
    quality.append(dict(asset="gov_10y_yield", basis="official ChinaBond par yield %, no interpolation", first=yields.index.min().date(), last=yields.index.max().date(), rows=len(yields), duplicate_dates=int(yields.index.duplicated().sum()), invalid_values=int(yields.gov_10y_pct.isna().sum()), extreme_abs_daily_over_2pct="not_applicable", cash_action_days="not_applicable", source=str(p), status="usable_for_regime"))
    for row in quality:
        asset = row["asset"]
        available = yields.index if asset == "gov_10y_yield" else returns[asset].index
        reference = equity.index[(equity.index >= available.min()) & (equity.index <= available.max())]
        row["alignment_reference"] = "paired_valid_equity_quote_dates"
        row["reference_dates"] = len(reference)
        row["missing_on_reference_dates"] = len(reference.difference(available))

    rows = []
    roll = []
    for asset, r in returns.items():
        initial = nav.index.min() if asset == "006646" else pd.to_datetime(pd.read_csv(repo / "project/results_stage5/portfolio_data/market" / f"{asset}_diagnostic_returns.csv", usecols=["date"]).date.iloc[0])
        rows.append(metrics(r, asset, "full_available", initial))
        roll += rolling_summary(r, asset)
    for start in ("2019-01-18", "2022-10-25"):
        if start == "2019-01-18":
            common = pd.concat({k: returns[k] for k in ("511010", "006646")} | {"growth": equity.growth, "dividend": equity.dividend}, axis=1, join="inner").dropna().loc[start:]
        else:
            common = pd.concat({**returns, "growth": equity.growth, "dividend": equity.dividend}, axis=1, join="inner").dropna().loc[start:]
        for asset in common.columns:
            rows.append(metrics(common[asset], asset, f"common_from_{start}", pd.Timestamp(start)))
    pd.DataFrame(rows).to_csv(out / "basic_statistics.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(roll).to_csv(out / "rolling_statistics.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(quality).to_csv(out / "data_quality.csv", index=False, encoding="utf-8-sig")

    corr_rows = []
    for asset, r in returns.items():
        joined = pd.concat({"bond": r, "growth": equity.growth, "dividend": equity.dividend}, axis=1, join="inner").dropna()
        for eq in ("growth", "dividend"):
            corr_rows.append(dict(asset=asset, equity=eq, n=len(joined), start=joined.index.min().date(), end=joined.index.max().date(), pearson=joined.bond.corr(joined[eq]), spearman=joined.bond.rank().corr(joined[eq].rank()), basis="strict common daily market/economic returns"))
    pd.DataFrame(corr_rows).to_csv(out / "correlations.csv", index=False, encoding="utf-8-sig")

    # Ex ante regime definitions use ChinaBond 10Y yield and existing equity / main bond returns.
    joint = pd.concat({"growth": equity.growth, "dividend": equity.dividend, "bond_main": returns["511010"]}, axis=1, join="inner").dropna()
    joint = joint.join(yields[["gov_10y_pct"]], how="left")
    eq20 = (1 + joint[["growth", "dividend"]].mean(axis=1)).rolling(20, min_periods=20).apply(np.prod, raw=True) - 1
    bd20 = (1 + joint.bond_main).rolling(20, min_periods=20).apply(np.prod, raw=True) - 1
    bd60 = (1 + joint.bond_main).rolling(60, min_periods=60).apply(np.prod, raw=True) - 1
    yield60 = joint.gov_10y_pct - joint.gov_10y_pct.shift(60)
    regime_masks = {
        "10Y_yield_up_25bp_over_60_sessions": yield60.ge(.25),
        "10Y_yield_down_25bp_over_60_sessions": yield60.le(-.25),
        "equal_equity_down_15pct_20_sessions": eq20.le(-.15),
        "equity_down_10pct_and_main_bond_down_2pct_20_sessions": eq20.le(-.10) & bd20.le(-.02),
        "main_bond_down_1_5pct_60_sessions": bd60.le(-.015),
        "both_equity_negative_same_day": joint.growth.lt(0) & joint.dividend.lt(0),
        "both_equity_and_main_bond_negative_same_day": joint.growth.lt(0) & joint.dividend.lt(0) & joint.bond_main.lt(0),
    }
    regime_rows = []
    for name, mask in regime_masks.items():
        dates = joint.index[mask.fillna(False)]
        for asset in returns:
            sample = returns[asset].reindex(dates).dropna()
            regime_rows.append(dict(regime=name, asset=asset, n=len(sample), first=sample.index.min().date() if len(sample) else "", last=sample.index.max().date() if len(sample) else "", mean_daily=sample.mean() if len(sample) else None, negative_days=int(sample.lt(0).sum()) if len(sample) else 0, descriptive_only=True))
    pd.DataFrame(regime_rows).to_csv(out / "market_regimes.csv", index=False, encoding="utf-8-sig")

    feasibility = []
    for cap in CAPITALS:
        for code in ("511010", "511520"):
            raw = pd.read_csv(repo / "project/results_stage5/portfolio_data/market" / f"{code}_diagnostic_returns.csv")
            price = float(raw.loc[raw.date.eq("2026-12-04"), "raw_close"].iloc[0])
            feasibility.append(dict(tool=code, capital=cap, method="ETF secondary market; artificial 3bp commission, 2bp slippage, CNY5 minimum per buy order", quote_date="2026-12-04", unit_price=price, min_order_shares=100, **one_lot(cap, price)))
        fee = fund_fee(cap, 30)
        feasibility.append(dict(tool="006646_A", capital=cap, method="OTC standard front-end fee; 30-day hold example, no channel discount; no broker spread", quote_date="2026-12-04", unit_price=nav.iloc[-1], min_order_shares="not_applicable", shares="not_applicable", amount=cap, commission="not_applicable", slippage="not_applicable", total_explicit_cost=fee["subscription_fee"] + fee["redemption_fee_illustrative"], idle_cash=0, idle_pct=0, cost_pct_of_actual_notional=(fee["subscription_fee"] + fee["redemption_fee_illustrative"]) / cap, subscription_fee=fee["subscription_fee"], redemption_fee_30d=fee["redemption_fee_illustrative"]))
    pd.DataFrame(feasibility).to_csv(out / "capital_feasibility.csv", index=False, encoding="utf-8-sig")
    input_file("retrieval_log", external / "retrieval.json")
    manifest = dict(cutoff=str(CUTOFF.date()), research_date=datetime.now().astimezone().isoformat(),
                    python=platform.python_version(), pandas=pd.__version__, numpy=np.__version__,
                    method="descriptive only; CAGR uses calendar years from initial value date, volatility sqrt(252) and separate session annualization use 252; common rows exact intersection; no fill; ETF cash-adjusted close; OTC distribution reinvested ex date; ongoing fund fees already in NAV; no buying recommendations",
                    regime_rules=list(regime_masks), dividend_source="https://www.99fund.com/main/products/pofund/006646/fundnav.shtml",
                    sources=sources)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"stats_rows": len(rows), "regime_rows": len(regime_rows), "feasibility_rows": len(feasibility), "inputs": len(sources)}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--external", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    main(args.repo.resolve(), args.external.resolve(), args.out.resolve())
