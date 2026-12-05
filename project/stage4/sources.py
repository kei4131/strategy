"""Source reconciliation and longer-history research cases."""

from hashlib import sha256
import json
from tempfile import TemporaryDirectory
from pathlib import Path
import shutil

import numpy as np
import pandas as pd

from src.config import ETF_CODES, ETF_START
from src.indicator import calculate_percentiles
from src.market_data import REPAIR_NAME, load_dated_csv, load_etf_market
from src.signal import mark_candidates
from stage2.analysis import drawdowns, metrics
from stage2.engine import build_signal_schedule, rotation_orders, simulate

from .config import CUTOFF, PUBLICATION


def read_manifest(folder):
    obj = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, source in obj["sources"].items():
        if "sha256" in source:
            digest = sha256((folder / f"{name}.csv").read_bytes()).hexdigest()
            if digest != source["sha256"]:
                raise ValueError(f"Source hash mismatch: {name}")
    return obj


def quote_comparison(old, new, code, source, fields, expected=None):
    aligned = old[fields].join(new[fields], how="inner", lsuffix="_baseline", rsuffix="_alternative")
    rows, differences = [], []
    left = old.index if expected is None else expected
    for field in fields:
        a, b = aligned[f"{field}_baseline"], aligned[f"{field}_alternative"]
        valid = (a.gt(0) & b.gt(0)) & np.isfinite(a) & np.isfinite(b)
        diff = a[valid] - b[valid]
        bps = (diff / a[valid]).abs() * 10_000
        rows.append(dict(
            code=code, alternative=source, field=field, baseline_rows=len(old), alternative_rows=len(new),
            shared_dates=len(aligned), baseline_only=len(old.index.difference(new.index)),
            alternative_only=len(new.index.difference(old.index)), expected_missing=len(left.difference(new.index)),
            valid_pairs=len(diff), first_shared=diff.index.min(), last_shared=diff.index.max(),
            mean_absolute_difference=diff.abs().mean(), max_absolute_difference=diff.abs().max(),
            mean_absolute_bps=bps.mean(), max_absolute_bps=bps.max(), exact_count=int(diff.abs().lt(1e-10).sum()),
        ))
        differences.append(pd.DataFrame({
            "date": a.index, "code": code, "source": source, "field": field, "baseline": a.to_numpy(),
            "alternative": b.to_numpy(), "difference": (b - a).to_numpy(),
        }))
    return rows, differences


def alternate_etf(source, frozen, calendar, quote_names, scratch):
    retained = {}
    with TemporaryDirectory(dir=scratch) as tmp:
        path = Path(tmp)
        shutil.copyfile(frozen / REPAIR_NAME, path / REPAIR_NAME)
        for code in ETF_CODES.values():
            raw = load_dated_csv(frozen / f"etf_{code}_raw.csv").loc[:CUTOFF]
            replacement = load_dated_csv(source / f"{quote_names[code]}.csv")
            market_sessions = raw.loc[ETF_START:].index
            take = market_sessions.intersection(replacement.index)
            retained[code] = len(market_sessions.difference(take))
            cols = ["open", "high", "low", "close"]
            raw.loc[take, cols] = replacement.loc[take, cols].to_numpy()
            # Sina shares and Tencent lots differ in units. Preserve the audited volume
            # and supplement because volume is not an input to the return engine.
            raw.reset_index().to_csv(path / f"etf_{code}_raw.csv", index=False, date_format="%Y-%m-%d")
            shutil.copyfile(frozen / f"etf_{code}_actions.csv", path / f"etf_{code}_actions.csv")
        derived, _ = load_etf_market(calendar, path, end_date=CUTOFF)
    return derived, retained


def run_models(indices, market):
    rank = mark_candidates(calculate_percentiles(indices))
    schedule = build_signal_schedule(rank, market)
    return rank, schedule, {name: simulate(market, rotation_orders(schedule, weight))
                            for name, weight in (("rotation_75", .75), ("rotation_100", 1.0))}


def cross_validate(folder, frozen, calendar, indices, market, scratch):
    coverage, errors = [], []
    specs = [
        ("399006", "399006.csv", "cni_399006", ["close"]),
        ("399006", "399006.csv", "tx_399006", ["close"]),
        ("H30269", "H30269.csv", "tv_H30269", ["close"]),
        ("H30269", "H30269.csv", "em_H30269", ["close"]),
        ("H30269", "H30269.csv", "csi_H30269", ["close"]),
        ("159915", "etf_159915_raw.csv", "tx_159915", ["open", "high", "low", "close"]),
        ("512890", "etf_512890_raw.csv", "tx_512890", ["open", "high", "low", "close"]),
    ]
    available = {}
    for code, name, alt, columns in specs:
        path = folder / f"{alt}.csv"
        if not path.exists():
            continue
        old = load_dated_csv(frozen / name).loc[:CUTOFF]
        new = load_dated_csv(path).loc[:CUTOFF]
        available[alt] = new
        # Preserve date differences, including off-calendar rows, in the cross-source audit.
        out, err = quote_comparison(old, new, code, alt, columns)
        coverage.extend(out)
        errors.extend(err)
    old_date = pd.DatetimeIndex(indices["date"])
    alternate = indices.set_index("date").copy()
    carried = {}
    replacements = {}
    for column, names in (("close_growth", ("cni_399006", "tx_399006")),
                          ("close_dividend", ("em_H30269", "tv_H30269"))):
        original = old_date
        for name in names:
            replacement = available.get(name)
            if replacement is None:
                continue
            usable = replacement.loc[replacement["close"].gt(0), "close"]
            matched = original.intersection(usable.index)
            replacements[name] = len(matched)
            alternate.loc[matched, column] = usable.loc[matched]
            original = original.difference(matched)
        carried[column] = len(original)
    alternate["ratio"] = alternate["close_growth"] / alternate["close_dividend"]
    alt_market, kept_market = alternate_etf(folder, frozen, calendar, {"159915": "tx_159915", "512890": "tx_512890"}, scratch)
    rank, schedule, base = run_models(indices, market)
    alt_rank, alt_schedule, quote_case = run_models(alternate.reset_index(), market)
    _, _, fund_case = run_models(indices, alt_market)
    _, both_schedule, both_case = run_models(alternate.reset_index(), alt_market)
    measured = rank[["date", "ratio", "percentile_all", "percentile_5y", "candidate", "confirmed"]].merge(
        alt_rank[["date", "ratio", "percentile_all", "percentile_5y", "candidate", "confirmed"]],
        on="date", suffixes=("_baseline", "_alternative"), validate="one_to_one",
    )
    event_rows = []
    for name, comparison_schedule in [("frozen", schedule), ("alt_indices", alt_schedule), ("both", both_schedule)]:
        for row in comparison_schedule.loc[comparison_schedule["signal"].ne("none")].itertuples(index=False):
            event_rows.append({"experiment": name, "signal_date": row.date,
                               "execution_date": row.planned_execution_date, "direction": row.signal})
    stats = []
    for label, case in [("frozen", base), ("alt_indices", quote_case), ("alt_etfs", fund_case), ("both", both_case)]:
        for key, (daily, _) in case.items():
            result = metrics(daily)
            stats.append(dict(case=label, strategy=key,
                              max_nav_difference=float((daily["nav"] - base[key][0]["nav"]).abs().max()), **result))
    impact = {
        "index_days_using_frozen_quote": carried, "etf_days_using_frozen_quote": kept_market,
        "index_days_replaced_by_source": replacements,
        "ratio_max_abs_difference": float((measured.ratio_baseline - measured.ratio_alternative).abs().max()),
        "expanding_rank_max_abs_difference": float((measured.percentile_all_baseline - measured.percentile_all_alternative).abs().max()),
        "recent_rank_max_abs_difference": float((measured.percentile_5y_baseline - measured.percentile_5y_alternative).abs().max()),
        "candidate_days_changed": int(measured.candidate_baseline.ne(measured.candidate_alternative).sum()),
        "confirmed_days_changed": int(measured.confirmed_baseline.ne(measured.confirmed_alternative).sum()),
    }
    return (pd.DataFrame(coverage), pd.concat(errors, ignore_index=True), measured,
            pd.DataFrame(event_rows), pd.DataFrame(stats), impact, base)


def actions_check(folder, frozen):
    rows = []
    steps = []
    for code in ETF_CODES.values():
        raw = load_dated_csv(folder / f"tx_{code}.csv")["close"]
        hfq = load_dated_csv(folder / f"tx_{code}_hfq.csv")["close"]
        compare = pd.concat([raw.rename("raw"), hfq.rename("adjusted")], axis=1, join="inner").loc[ETF_START:CUTOFF]
        factor = compare["adjusted"] / compare["raw"]
        inferred_events = factor.pct_change(fill_method=None)
        inferred_events = inferred_events.loc[inferred_events.abs().gt(.005)]
        expected_actions = load_dated_csv(frozen / f"etf_{code}_actions.csv").loc[ETF_START:CUTOFF]
        recon = pd.Series(1.0, index=compare.index)
        for day, x in expected_actions.iterrows():
            if x["dividend_per_old_share"] == 0:
                recon.loc[day] = x["shares_per_old_share"]
        factor_error = (factor / factor.iloc[0] / recon.cumprod() - 1).abs()
        rows.append({
            "code": code, "observed_dates": len(compare),
            "frozen_cash_events": int(expected_actions["dividend_per_old_share"].gt(0).sum()),
            "frozen_split_events": int(expected_actions["shares_per_old_share"].ne(1).sum()),
            "tencent_factor_steps": len(inferred_events),
            "max_normalized_factor_error_bps": factor_error.max() * 10_000,
        })
        for day, change in inferred_events.items():
            steps.append({"code": code, "date": day, "tencent_factor_change": change, "frozen_multiplier": recon.loc[day]})
    return pd.DataFrame(rows), pd.DataFrame(steps, columns=["code", "date", "tencent_factor_change", "frozen_multiplier"])


def series_pair(folder, names, full_calendar):
    official = [load_dated_csv(folder / f"{name}.csv")["close"].astype(float) for name in names]
    observed = [x.loc[x.index.intersection(full_calendar)].where(lambda y: y.gt(0) & np.isfinite(y)).dropna()
                for x in official]
    result = pd.concat([x.rename(f"close_{key}") for x, key in zip(observed, ("growth", "dividend"))],
                       axis=1, join="inner").loc[:CUTOFF]
    result["ratio"] = result["close_growth"] / result["close_dividend"]
    coverage = {}
    for name, raw, chosen in zip(names, official, observed):
        expected = full_calendar[(full_calendar >= chosen.index[0]) & (full_calendar <= chosen.index[-1])]
        coverage[name] = {
            "raw_first": raw.index[0].date().isoformat(), "usable_first": chosen.index[0].date().isoformat(),
            "end": chosen.index[-1].date().isoformat(), "usable_rows": len(chosen),
            "outside_calendar": len(raw.index.difference(full_calendar)),
            "missing_calendar_sessions": expected.difference(chosen.index).strftime("%Y-%m-%d").tolist(),
        }
    return result.reset_index(), coverage


def close_market(indices):
    frame = pd.DataFrame({"date": indices["date"], "tradable": True})
    for suffix in ("growth", "dividend"):
        frame[f"{suffix}_open"] = frame[f"{suffix}_close"] = indices[f"close_{suffix}"]
    return frame


def long_history(folder, frozen_indicators, market):
    full_calendar = load_dated_csv(folder / "calendar_full.csv").index
    price, c1 = series_pair(folder, ("cni_399006", "csi_H30269"), full_calendar)
    total, c2 = series_pair(folder, ("cni_399606", "csi_H20269"), full_calendar)
    published = price.loc[price["date"].ge(PUBLICATION["H30269"])]
    ranks = {name: mark_candidates(calculate_percentiles(data))
             for name, data in (("price", price), ("total", total), ("post_publication", published),
                                ("frozen", frozen_indicators))}
    warmup = {name: rows.loc[rows["percentile_5y"].notna(), "date"].iloc[0] for name, rows in ranks.items()}
    # Theory series must both have identical observed sessions during comparable experiments.
    common_days = pd.DatetimeIndex(price["date"]).intersection(pd.DatetimeIndex(total["date"]))
    theoretical = max(warmup["price"], warmup["total"], pd.Timestamp(PUBLICATION["H30269"]))
    theory_end = min(price["date"].iloc[-1], total["date"].iloc[-1], pd.Timestamp(CUTOFF))
    in_use = common_days[(common_days >= theoretical) & (common_days <= theory_end)]
    missing = full_calendar[(full_calendar >= theoretical) & (full_calendar <= theory_end)].difference(in_use)
    if len(missing):
        # Restrict to an uninterrupted joint segment ending at the latest observation.
        in_use = in_use[in_use > missing[-1]]
    if not len(in_use):
        raise ValueError("No continuous comparable long index segment")
    pm = close_market(price.loc[price["date"].isin(in_use)])
    tm = close_market(total.loc[total["date"].isin(in_use)])
    cases = [
        ("price_index_theory", "long", pm, "price", in_use[0]),
        ("total_index_theory", "long", tm, "price", in_use[0]),
        ("total_index_signal", "long", tm, "total", in_use[0]),
    ]
    joint = max(pd.Timestamp(ETF_START), in_use[0])
    joint_end = min(market["date"].iloc[-1], in_use[-1])
    matched_warmup = max(joint, warmup["post_publication"])
    cases += [
        ("price_index_theory", "matched_warmup", pm, "price", matched_warmup),
        ("price_index_no_backfill", "matched_warmup", pm, "post_publication", matched_warmup),
    ]
    etf_close = market.assign(growth_open=market["growth_close"], dividend_open=market["dividend_close"])
    for name, mat, rule in [
        ("price_index_theory", pm, "price"), ("total_index_theory", tm, "price"),
        ("total_index_signal", tm, "total"), ("etf_extended_open", market, "price"),
        ("etf_extended_close", etf_close, "price"), ("etf_frozen_open", market, "frozen"),
    ]:
        cases.append((name, "joint", mat.loc[mat["date"].le(joint_end)], rule, joint))
    stats, daily_rows, fills = [], [], []
    for name, area, quotes, rule, start in cases:
        use = quotes.loc[quotes["date"].ge(start)].reset_index(drop=True)
        scheduled = build_signal_schedule(ranks[rule], use)
        for key, weight in (("rotation_75", .75), ("rotation_100", 1.0)):
            daily, trades = simulate(use, rotation_orders(scheduled, weight))
            row = metrics(daily)
            stats.append(dict(experiment=name, period=area, signal_source=rule, strategy=key, **row))
            daily_rows.append(daily[["date", "nav"]].assign(experiment=name, period=area, strategy=key, drawdown=drawdowns(daily)))
            fills.append(trades.assign(experiment=name, period=area, strategy=key))
    coverage = {
        "source_series": {**c1, **c2},
        "price_pair_first": price["date"].iloc[0].date().isoformat(),
        "total_pair_first": total["date"].iloc[0].date().isoformat(),
        "price_observations_prior_to_dividend_launch": int(price["date"].lt(PUBLICATION["H30269"]).sum()),
        "total_observations_prior_to_dividend_price_launch": int(total["date"].lt(PUBLICATION["H30269"]).sum()),
        "warmup": {key: val.date().isoformat() for key, val in warmup.items()},
        "long_start": in_use[0].date().isoformat(), "long_end": in_use[-1].date().isoformat(),
        "missing_after_theory_start": missing.strftime("%Y-%m-%d").tolist(),
        "joint_start": joint.date().isoformat(), "joint_end": joint_end.date().isoformat(),
    }
    return pd.DataFrame(stats), pd.concat(daily_rows, ignore_index=True), pd.concat(fills, ignore_index=True), coverage
