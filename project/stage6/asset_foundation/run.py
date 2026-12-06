"""Small, descriptive inventory of already frozen market data. No downloads or allocation search."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


INPUTS = {
    "growth_etf": "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_159915_raw.csv",
    "dividend_etf": "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/etf_512890_raw.csv",
    "treasury_etf": "project/results_stage5/portfolio_data/market/511010_unadjusted.csv",
    "backup_policy_bond_etf": "project/results_stage5/portfolio_data/market/511520_unadjusted.csv",
    "growth_and_dividend_indices": "project/results_stage5/mechanism/index_series.csv",
    "matched_economic_returns": "project/results_stage5/portfolio_risk/asset_returns.csv.gz",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(frame: pd.DataFrame, date_col="date", value_col="close") -> dict:
    if date_col not in frame or value_col not in frame:
        raise ValueError("required columns absent")
    dates = pd.to_datetime(frame[date_col], errors="coerce")
    values = pd.to_numeric(frame[value_col], errors="coerce")
    valid = dates.notna() & values.gt(0) & np.isfinite(values)
    ordered = dates[valid]
    return dict(rows=len(frame), valid_rows=int(valid.sum()), invalid_rows=int((~valid).sum()),
                duplicate_valid_dates=int(ordered.duplicated().sum()),
                first=str(ordered.min().date()) if len(ordered) else "",
                last=str(ordered.max().date()) if len(ordered) else "")


def metrics(returns: pd.Series) -> dict:
    r = pd.to_numeric(returns, errors="coerce")
    if len(r) < 2 or r.isna().any() or (r <= -1).any():
        raise ValueError("need >=2 valid daily returns")
    wealth = (1 + r).cumprod()
    peak = np.maximum.accumulate(np.r_[1.0, wealth.to_numpy()])[1:]
    return dict(sessions=len(r), cumulative_return=float(wealth.iloc[-1] - 1),
                cagr=float(wealth.iloc[-1] ** (252 / len(r)) - 1),
                annual_volatility=float(r.std(ddof=1) * np.sqrt(252)),
                max_drawdown=float((wealth / peak - 1).min()))


def lot_example(price: float, capital: int, lot=100, commission_bp=3, slippage_bp=2, min_commission=5) -> dict:
    if price <= 0 or capital < 0 or lot <= 0:
        raise ValueError("invalid example input")
    notional = price * lot
    commission = max(min_commission, notional * commission_bp / 10000)
    slippage = notional * slippage_bp / 10000
    cost = notional + commission + slippage
    return dict(one_lot_notional=round(notional, 4), one_lot_commission=round(commission, 4),
                one_lot_slippage=round(slippage, 4), one_lot_cash_needed=round(cost, 4),
                one_lot_feasible=capital + 1e-9 >= cost,
                one_lot_friction_pct_of_capital=round((commission + slippage) / capital * 100, 5) if capital else None)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("output directory must be empty")
    args.out.mkdir(parents=True, exist_ok=True)
    repo = args.repo.resolve()
    manifest = {name: dict(path=relative, sha256=sha256(repo / relative)) for name, relative in INPUTS.items()}
    coverage = []
    prices = {}
    for name in ("growth_etf", "dividend_etf", "treasury_etf", "backup_policy_bond_etf"):
        frame = pd.read_csv(repo / INPUTS[name])
        row = inventory(frame)
        row.update(series=name, basis="raw unadjusted secondary-market price")
        coverage.append(row)
        prices[name] = float(frame.loc[frame.date.eq("2026-12-04"), "close"].iloc[-1])
    index = pd.read_csv(repo / INPUTS["growth_and_dividend_indices"])
    for name, col, basis in (
        ("growth_price_index", "growth_price", "index price"),
        ("dividend_price_index", "dividend_price", "index price"),
        ("growth_total_index", "growth_total", "index total return"),
        ("dividend_total_index", "dividend_total", "index total return"),
    ):
        row = inventory(index, value_col=col)
        row.update(series=name, basis=basis)
        coverage.append(row)
    pd.DataFrame(coverage).to_csv(args.out / "data_inventory.csv", index=False, encoding="utf-8-sig")

    all_returns = pd.read_csv(repo / INPUTS["matched_economic_returns"])
    all_returns.columns = all_returns.columns.str.removeprefix("\ufeff")
    frame = all_returns.loc[all_returns.scope.eq("etf_main") & all_returns.kind.eq("carry")]
    frame = frame.dropna(subset=["growth", "dividend", "bond"]).sort_values("date")
    if frame.date.duplicated().any() or frame.empty:
        raise ValueError("matched return date integrity failure")
    start, end = frame.date.iloc[0], frame.date.iloc[-1]
    perf = []
    for name, col in (("159915_growth", "growth"), ("512890_dividend", "dividend"), ("511010_treasury", "bond")):
        perf.append(dict(series=name, first_return_date=start, last_return_date=end,
                         basis="5.4.3 carry economic return; stale zero valuation retained, resumption booked once; ETF actions handled upstream",
                         **metrics(frame[col])))
    pd.DataFrame(perf).to_csv(args.out / "basic_metrics.csv", index=False, encoding="utf-8-sig")
    paired = all_returns.loc[all_returns.scope.eq("etf_main") & all_returns.kind.eq("strict") &
                              all_returns.interval_sessions.eq(1)].dropna(subset=["growth", "dividend", "bond"])
    pd.DataFrame(paired[["growth", "dividend", "bond"]].corr().rename_axis("asset").reset_index()).to_csv(
        args.out / "same_period_correlations.csv", index=False, encoding="utf-8-sig")

    lots = []
    for asset, price in prices.items():
        for capital in (1000, 1500, 5000, 30000):
            lots.append(dict(asset=asset, quote_date="2026-12-04", raw_close=price,
                             sampled_capital=capital, assumption="100 shares; 3bp commission, 2bp slippage, CNY5 floor",
                             **lot_example(price, capital)))
    pd.DataFrame(lots).to_csv(args.out / "one_lot_examples.csv", index=False, encoding="utf-8-sig")
    manifest["method"] = ("Read-only reuse. No interpolated dates. Economic returns derived by earlier reviewed 5.4.3. "
                          "Performance: common daily carry valuation path, including stale zero days and resumption once. "
                          "Correlations: strict common valid daily returns, excluding stale zero and cross-gap bridges. "
                          "Annual scale 252. One-lot snapshot is artificial, not executable quote.")
    manifest["execution"] = dict(timestamp=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                                  python=sys.version.split()[0], pandas=pd.__version__, numpy=np.__version__)
    (args.out / "input_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"inventory={len(coverage)} carry_sessions={len(frame)} strict_correlations={len(paired)} from={start} to={end} lot_rows={len(lots)}")


if __name__ == "__main__":
    main()
