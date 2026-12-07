"""Build private standardized returns and public audits through the fixed cutoff."""
import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata as md
import json
import re
from pathlib import Path
import sys

import exchange_calendars as xc
import numpy as np
import pandas as pd

from stage6.cash_bond.run import DIV_006646

from .catalog import ROOT, B2, BOND, FROZEN, registry
from .scope import asset_rows, support_rows, tool_rows
from .standards import (CUTOFF, common_intervals, evidence_flags, fx_levels, invalid_price_mask, observed_open, parse_levels,
                        point_asof, segments, to_intervals, validate_fee_basis, SessionStatus)
RISK = "project/results_stage5/portfolio_risk/asset_returns.csv.gz"
CODE_DEPENDENCIES = (
    "project/stage5/portfolio_contract/__init__.py",
    "project/stage5/portfolio_contract/calendar.py",
    "project/stage5/portfolio_contract/ledger.py",
    "project/stage6/asset_research_b2/quality_b21.py",
    "project/stage6/cash_bond/run.py",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record_input(path, input_paths):
    if path.is_file():
        input_paths.add(path)
    return path


def input_hashes(input_paths):
    return {(path.relative_to(ROOT).as_posix() if ROOT in path.parents else "@"+path.name):
            digest(path) for path in sorted(input_paths)}


def fetch_source(s, cache, input_paths):
    if s.path.startswith("@"):
        name = s.path[1:]
        if name.endswith("*.json"):
            paths = sorted(cache.glob(name))
            if not paths:
                raise FileNotFoundError(name)
            blocks = []
            for p in paths:
                q = json.loads(record_input(p, input_paths).read_bytes())["data"]["sh"+s.instrument]["day"]
                rows = [row[:6] for row in q if len(row) >= 6]
                if len(rows) != len(q):
                    raise ValueError("short OHLC record")
                blocks.append(pd.DataFrame(rows, columns=["date","open","close","high","low","volume"]))
            return pd.concat(blocks, ignore_index=True)
        path = record_input(cache/name, input_paths)
        if name.endswith(".js"):
            text=path.read_text(encoding="utf-8-sig")
            identity=re.search(r'fS_code\s*=\s*"?(\d{6})',text)
            contents=re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\])\s*;",text,re.S)
            if not identity or identity[1]!=s.instrument or not contents:
                raise ValueError("NAV product identity or data missing")
            nav=pd.DataFrame(json.loads(contents[1]))
            return pd.DataFrame({"date":pd.to_datetime(nav.x,unit="ms",utc=True).dt.tz_convert(
                "Asia/Shanghai").dt.tz_localize(None).dt.normalize(),"value":nav.y})
        if name.endswith(".xlsx"):
            data = pd.read_excel(path, sheet_name="Monthly Prices", header=4)
            date = data.iloc[:,0].astype(str)
            mask = date.str.fullmatch(r"[0-9]{4}M[0-9]{2}")
            month = pd.to_datetime(date[mask], format="%YM%m") + pd.offsets.MonthEnd(0)
            return pd.DataFrame({"date": month, "close": pd.to_numeric(data.loc[mask,"Gold"],errors="coerce")})
        df = pd.DataFrame(json.loads(path.read_bytes())["data"])
        if not df.indexCode.eq("H00300").all() or not df.indexNameEnAll.str.contains("Total Return").all():
            raise ValueError("CSI series identity unmatched")
        df["date"] = pd.to_datetime(df.tradeDate, format="%Y%m%d")
        return df
    path = record_input(ROOT/s.path, input_paths)
    frame = pd.read_csv(path)
    if s.instrument == "159915" and s.layer == "L3":
        extra = ROOT/(FROZEN+"etf_159915_tencent_supplement.csv")
        supplement = pd.read_csv(record_input(extra, input_paths))
        frame = pd.concat([frame, supplement.loc[~supplement.date.isin(frame.date)]]).sort_values("date")
        return frame
    if s.instrument == "006646":
        frame = frame.rename(columns={"unit_nav":"close"})
    return frame


def action_frame(code, levels, inherited, credit, input_paths):
    if code in {"159915","512890","511010","511520"}:
        path = ROOT/(FROZEN+f"etf_{code}_actions.csv" if code in {"159915","512890"}
                     else BOND+f"{code}_cash_actions.csv")
        act = pd.read_csv(record_input(path, input_paths)).rename(
            columns={"dividend_per_old_share":"cash", "shares_per_old_share":"split"})
        act["verification"] = "frozen/5.4.1-B action coverage"
        if "source" not in act:
            act["source"] = path.relative_to(ROOT).as_posix()
    elif code == "006646":
        act = credit.rename(columns={"ex_date":"date", "cash_per_old_share":"cash"}).copy()
        act["split"] = 1.
        act["verification"] = "6.3.2-B1 official event checks"
        act["source"] = "project/stage6/cash_bond/run.py"
    else:
        act = inherited.loc[inherited.code.eq(code) & inherited.type.isin(
            ["cash_ex_date","split_or_conversion"])].rename(columns={"cash_per_old_share":"cash","split_factor":"split"})
    act = act.assign(date=pd.to_datetime(act.date)).sort_values("date")
    return act.loc[act.date.between(levels.index.min(), levels.index.max())].set_index("date")


def count_invalid_prices(frame, value_column, layer):
    invalid = invalid_price_mask(frame[value_column])
    if layer == "L3" and "open" in frame:
        invalid |= invalid_price_mask(frame.open)
    return int(invalid.sum())


def time_grids(cn_dates, us):
    cn_frame = pd.DataFrame({"date": cn_dates})
    local = pd.Series(cn_dates)
    for name, offset in {"open_utc": "9h30min", "close_utc": "15h"}.items():
        cn_frame[name] = (local + pd.Timedelta(offset)).dt.tz_localize("Asia/Shanghai").dt.tz_convert("UTC")
    us_frame = us.schedule.rename_axis("date").reset_index().rename(columns={"open":"open_utc","close":"close_utc"})
    return cn_frame, us_frame[["date","open_utc","close_utc"]]


def clock_columns(data, series, cn, us):
    grid = cn if series.calendar=="CN" else us
    if series.clock in {"cn_close_model","us_scheduled_close"}:
        times = grid.set_index("date").close_utc
        data["start_valuation_utc"] = data.start.map(times)
        data["valuation_utc"] = data.end.map(times)
    elif series.clock=="ny_noon_observation":
        for endpoint, output in (("start","start_valuation_utc"),("end","valuation_utc")):
            data[output]=(data[endpoint]+pd.Timedelta(hours=12)).dt.tz_localize("America/New_York").dt.tz_convert("UTC")
    else:
        data["start_valuation_utc"]=pd.NaT
        data["valuation_utc"]=pd.NaT
    data["published_utc"]=pd.NaT
    data["available_utc"]=pd.NaT
    return data


def market_quotes(frame, sessions, spec):
    if "open" not in frame:
        return pd.DataFrame()
    rows = frame[["date","open","close"]].copy()
    rows.date = pd.to_datetime(rows.date)
    for column in ("open","close"):
        rows[column] = pd.to_numeric(rows[column],errors="raise")
        if (rows[column].dropna()<=0).any() or np.isinf(rows[column]).any():
            raise ValueError("invalid raw quote")
    view = sessions.loc[sessions.date.between(rows.date.min(), CUTOFF)].merge(
        rows, on="date", how="left", validate="one_to_one")
    halts={"159915":"2021-02-08","512890":"2021-10-22","513500":"2022-03-29"}
    halt=view.date.eq(halts.get(spec.instrument,""))
    view.loc[halt,["open","close"]]=np.nan
    view["status"] = np.where(halt,"known_halt",np.where(
        view.open.notna() & view.close.notna(),"observed_trade","missing_data"))
    for row in view.itertuples():
        observed_open(spec.instrument,row.date,row.open_utc,row.open,SessionStatus(row.status))
    view["mark"] = view.close.ffill()
    view["mark_date"] = view.date.where(view.close.notna()).ffill()
    view["stale_days"] = (view.date - view.mark_date).dt.days
    view["can_execute_in_historical_replay"] = view.status.eq("observed_trade") & (spec.use=="historical_execution_proxy")
    view["execution_open"] = view.open.where(view.can_execute_in_historical_replay)
    view["quote_status_available_utc"] = pd.NaT
    view["return_eligible"] = view.close.notna() & view.close.shift().notna()
    view["cash_available"] = pd.NA
    view["fee_model_id"] = "await_B2_pre_registration"
    view.insert(0,"series",spec.series)
    return view


def write_csv(frame,path):
    frame.to_csv(path,index=False,encoding="utf-8-sig",lineterminator="\n",
                 compression={"method":"gzip","mtime":0} if path.suffix==".gz" else None)


def span(data):
    if data.empty:
        return None,None,0,0,None,None
    group = data.start.ne(data.end.shift()).cumsum()
    longest = data.loc[group.eq(group.value_counts(sort=False).idxmax())]
    return (data.start.min().date(),data.end.max().date(),len(data),len(longest),
            longest.start.min().date(),longest.end.max().date())


def common_audit(returns):
    inputs = [
        ("F1","fund broad","NAV_510300"),("F1","wide theoretical","CN300_TR"),
        ("F2","frozen ETFs","ETF_159915 ETF_512890"),("F2","theoretical three equities","GROWTH_TR DIV_TR CN300_TR"),
        ("F3","frozen ETFs","ETF_159915 ETF_512890 ETF_511010"),
        ("F3","theoretical","GROWTH_TR DIV_TR GOV_WEALTH"),
        ("F3","NAV short policy","NAV_007364 NAV_510300"),
        ("F4","raw quote economic conditional","ETF_159915 ETF_512890 ETF_511010 ETF_518880"),
        ("F5","same label conditional investor NAV","NAV_510300 NAV_513500"),
        ("F5","same label descriptive FX converted","CN300_PRICE SP500_CNY"),
        ("F6","raw quote economic conditional","ETF_510300 ETF_513500 ETF_511010 ETF_518880"),
        ("F7","historical ledger inputs","ETF_159915 ETF_512890 ETF_511010"),
    ]
    rows = []
    for family,mode,keys in inputs:
        keys = keys.split()
        series=[returns[k] for k in keys if k in returns]
        both=common_intervals(*series) if len(series)==len(keys) else common_intervals()
        rows.append((family,mode,"|".join(keys),*span(both)))
    return pd.DataFrame(rows,columns=["family","basis","series","first_start","last_end","interval_matches",
                                      "longest_unbroken_intervals","longest_start","longest_end"])


def cross_market(private, public, levels, cn, us):
    dates = cn.loc[cn.date.between("2019-01-01", CUTOFF),["date","close_utc"]].copy()
    usd = levels["SP500"].dropna().rename("us_value").rename_axis("us_date").reset_index()
    usd = usd.merge(us[["date","close_utc"]].rename(columns={"date":"us_date","close_utc":"us_close_utc"}),
                    on="us_date",how="inner")
    fx = levels["DEXCHUS"].dropna().rename("fx").rename_axis("fx_date").reset_index()
    fx["fx_noon_utc"]=(fx.fx_date+pd.Timedelta(hours=12)).dt.tz_localize("America/New_York").dt.tz_convert("UTC")
    records = []
    domestic=levels["CN300_PRICE"]
    for mode in ("date_label","lagged_prior_us_session","weekly_common_observation_clock"):
        if mode=="date_label":
            pairs=dates.merge(usd,left_on="date",right_on="us_date",how="inner")
        else:
            anchors=dates if mode=="lagged_prior_us_session" else dates.groupby(
                dates.date.dt.to_period("W-FRI")).tail(1)
            pairs=point_asof(usd,anchors,clock="us_close_utc")
        pairs=pairs.merge(fx, left_on="us_date",right_on="fx_date",how="left")
        pairs["cn_level"]=domestic.reindex(pairs.date).to_numpy()
        pairs["foreign_cny"]=pairs.us_value*pairs.fx
        pairs["lag_hours"]=(pairs.close_utc-pairs.us_close_utc).dt.total_seconds()/3600
        pairs["cn_interval_return"]=pairs.cn_level.pct_change(fill_method=None)
        pairs["foreign_interval_return"]=pairs.foreign_cny.pct_change(fill_method=None)
        # Repeated foreign marks are useful for showing timing, but not actual new market returns.
        both=pairs.loc[pairs.us_date.ne(pairs.us_date.shift())].dropna(
            subset=["cn_interval_return","foreign_interval_return"])
        write_csv(pairs,private/(mode+".csv"))
        records.append(dict(mode=mode, matched=len(pairs), aligned_returns=len(both),
                            first=both.date.min(),last=both.date.max(),
                            min_lag_hours=both.lag_hours.min(),max_lag_hours=both.lag_hours.max(),
                            same_day_lookahead=int((both.lag_hours<0).sum()),
                            note="descriptive using scheduled observation time; public release timestamp unknown"))
    write_csv(pd.DataFrame(records),public/"cross_market_audit.csv")


def diagnostics(levels, public):
    rows=[]
    for day, ids, checks in [
        ("2026-12-04", ["ETF_518880","ETF_513500"], [7.428,2.560]),
        ("2026-11-30", ["USD_GOLD_MONTH"],[3821.]),
    ]:
        for id_,check in zip(ids,checks):
            if id_ in levels:
                value=levels[id_].get(pd.Timestamp(day),np.nan)
                rows.append(dict(series=id_,date=day,crosscheck="quoted_close_or_rounded_monthly_bulletin",
                                 available=bool(pd.notna(value)),absolute_difference=abs(value-check)))
    for code in ("510300","518880","513500"):
        etf=levels.get("ETF_"+code)
        nav=levels["NAV_"+code]
        if etf is not None:
            pair=pd.concat([etf.rename("price"),nav.rename("nav")],axis=1,join="inner").dropna()
            # Raw point labels, not an executable premium, and no pre-2019 rows.
            spread=pair.price/pair.nav-1
            rows.append(dict(series=code,date=str(spread.index.max().date()) if len(spread) else "",
                             crosscheck="same_label_ETF_over_NAV",available=bool(len(spread)),
                             n=len(spread),median_ratio=spread.median(),p95_absolute_ratio=spread.abs().quantile(.95)))
    if "USD_GOLD_MONTH" in levels:
        monthly={}
        for key in ("CN_GOLD","DEXCHUS"):
            s=levels[key].dropna()
            monthly[key]=s.groupby(s.index.to_period("M")).mean()
        us=levels["USD_GOLD_MONTH"].copy()
        us.index=us.index.to_period("M")
        both=pd.concat([us,*monthly.values()],axis=1,join="inner").dropna()
        both=both.loc[:min(levels["DEXCHUS"].last_valid_index().to_period("M")-1,
                           levels["CN_GOLD"].last_valid_index().to_period("M")-1)]
        both.columns=["usd_oz","cny_g","fx_mean"]
        both["translated_cny_g_proxy"]=both.usd_oz*both.fx_mean/31.1034768
        both["cny_vs_translated"]=both.cny_g/both.translated_cny_g_proxy-1
        ratios=both.cny_vs_translated
        rows.append(dict(series="GOLD",date=str(both.index.max()),crosscheck="monthly_mean_proxy",
                         available=bool(len(both)),n=len(both),median_ratio=ratios.median(),
                         p95_absolute_ratio=ratios.abs().quantile(.95)))
    write_csv(pd.DataFrame(rows),public/"independent_checks.csv")


def build(cache,private,public):
    if ROOT.resolve() in private.resolve().parents or private.resolve()==ROOT.resolve():
        raise ValueError("private output must be outside the repository")
    private.mkdir(parents=True,exist_ok=True)
    public.mkdir(parents=True,exist_ok=True)
    input_paths=set()
    calendar_path=record_input(ROOT/(FROZEN+"trading_calendar_sina.csv"),input_paths)
    cn_dates=pd.DatetimeIndex(pd.to_datetime(pd.read_csv(calendar_path).date))
    cn_dates=cn_dates[cn_dates<=CUTOFF]
    us_calendar=xc.get_calendar("XNYS",start="2009-01-01",end=CUTOFF)
    cn,us=time_grids(cn_dates,us_calendar)
    actions_path=record_input(ROOT/(B2+"b2_1_corporate_actions.csv"),input_paths)
    record_input(ROOT/"project/stage6/cash_bond/run.py",input_paths)
    credit=pd.DataFrame(DIV_006646.items(),columns=["ex_date","cash_per_old_share"])
    inherited=pd.read_csv(actions_path,dtype={"code":str})
    results,levels,quality,metadata,action_log={}, {}, [], [], []
    details=[]
    outliers=[]
    bridges=[]
    quotes=[]
    specs=registry()
    for s in specs:
        meta=asdict(s)
        meta.update(evidence_flags(actions_checked=s.actions=="audited_scope",
                                  source_checked=s.crosscheck in {"prior_audited_quote_actions",
                                      "prior_annual_and_dividend_checks","provider_definition_plus_prior_review",
                                      "published_monthly_bulletin"},
                                  quote=s.layer=="L3", timing=False))
        meta.update(theory_allowed=s.layer=="L1", fund_hold_scope=s.use if s.layer=="L2" else "not_applicable",
                    historical_etf_replay_allowed=s.use=="historical_execution_proxy",
                    point_in_time_execution_publicly_verified=False)
        action_expected=s.basis in {"unit_nav_economic","raw_etf_economic"}
        counts=dict(invalid_price_records=None, unmatched_action_records=None if action_expected else 0,
                    bridged_action_records=0, unresolved_action_records=None if action_expected else 0)
        try:
            validate_fee_basis(s.embedded_fees, 0)
            if s.series=="CASH_ZERO":
                frame=pd.DataFrame({"date":cn_dates[cn_dates>="2019-01-01"],"close":1.})
            elif s.series=="SP500_CNY":
                values=fx_levels(levels["SP500"],levels["DEXCHUS"],direction="CNY_per_USD")
                frame=values.rename("close").rename_axis("date").reset_index()
            else:
                frame=fetch_source(s,cache,input_paths)
            counts["invalid_price_records"]=count_invalid_prices(frame,s.value,s.layer)
            values=parse_levels(frame,s.date,s.value)
            missing_in_source=int(values.isna().sum())
            # Preserve excluded source rows in original input. CSI carries levels on closed dates.
            cals={"CN":cn_dates,"US":pd.DatetimeIndex(us.date)}
            declared=cals.get(s.calendar)
            outside=0 if declared is None else int((~values.index.isin(declared)&values.notna()).sum())
            if declared is not None:
                values=values.loc[values.index.isin(declared)]
            if s.series=="ETF_513500":
                values = values.drop(pd.Timestamp("2022-03-29"),errors="ignore")
            if s.basis=="monthly_average_price":
                start,end=values.first_valid_index(),values.last_valid_index()
                expected=pd.date_range(start,end,freq="ME")
            elif declared is not None:
                expected=declared[(declared>=values.first_valid_index())&(declared<=values.last_valid_index())]
            else:
                expected=values.index
            if s.instrument.startswith("511580"):
                pre=s.instrument.endswith("pre")
                values=segments(values,[("chosen",None,"2024-07-15") if pre
                                         else ("chosen","2024-12-31",None)])["chosen"]
                expected=values.index
            effective=None
            if action_expected:
                effective=action_frame(s.instrument[:6],values,inherited,credit,input_paths)
                unmatched=int((~effective.index.isin(values.dropna().index)).sum())
                counts.update(unmatched_action_records=unmatched,unresolved_action_records=unmatched)
                action_log.append(dict(series=s.series,action_coverage=s.actions,count=len(effective),
                                       independently_checked=int(effective.verification.isin(
                                           ["official","official_spot_check","frozen/5.4.1-B action coverage",
                                            "6.3.2-B1 official event checks"]).sum()),
                                       unmatched=unmatched,
                                       note="empty action list is not independent proof of zero events"))
                details.append(effective.reset_index().assign(series=s.series, value_basis="cash/split per old share",
                    observed_on_action_date=effective.index.isin(values.dropna().index)))
            if s.series=="ETF_513500" and pd.Timestamp("2022-03-29") in effective.index:
                ex=pd.Timestamp("2022-03-29")
                start,end=pd.Timestamp("2022-03-28"),pd.Timestamp("2022-03-30")
                row=effective.loc[ex]
                if row["cash"]!=0 or row["split"]!=2 or not values.reindex([start,end]).notna().all():
                    raise ValueError("unexpected split bridge evidence")
                bridges.append(dict(series=s.series,action_date=ex,start=start,end=end,
                                    return_economic=2*values.loc[end]/values.loc[start]-1,
                                    source="https://static.cninfo.com.cn/finalpage/2022-03-30/1212733058.PDF",
                                    note="historical two-session bridge; excluded from daily samples"))
                # No March 29 trading price. Resume daily comparisons after the gap.
                effective=effective.drop(ex)
                counts["bridged_action_records"]=1
                counts["unresolved_action_records"]-=1
            z=to_intervals(values,basis=s.basis,actions=effective,expected=expected)
            if s.basis=="cumulative_nav_reference":
                z=z.iloc[:0]
            if s.layer=="L3":
                quotes.append(market_quotes(frame,cn,s))
            results[s.series]=z
            levels[s.series]=values
            zz=clock_columns(z,s,cn,us)
            zz.insert(0,"series",s.series)
            zz["basis"]=s.basis
            zz["currency"]=s.currency
            zz["known_for_trade"]=False
            outliers.append(zz.loc[zz.v.abs().gt(.15),["series","start","end","v","basis"]])
            write_csv(zz,private/(s.series+"_returns.csv.gz"))
            write_csv(values.rename("level").rename_axis("date").reset_index(),
                      private/(s.series+"_levels.csv.gz"))
            quality.append(dict(series=s.series,observations=values.count(),first=values.first_valid_index(),
                                last=values.last_valid_index(),returns=len(z),
                                missing_in_source=missing_in_source,
                                explicit_missing=int(values.isna().sum()),expected_missing=int(
                                    values.reindex(expected).isna().sum()),outside_calendar=outside,duplicates=0,
                                absolute_return_gt_15pct=int(z.v.abs().gt(.15).sum()),
                                **counts,status="processed"))
            meta["status"]="processed"
        except (FileNotFoundError,ValueError,KeyError) as err:
            results.pop(s.series,None)
            levels.pop(s.series,None)
            meta["status"]="blocked"
            quality.append(dict(series=s.series,**counts,status="blocked",detail=str(err)))
        metadata.append(meta)
    if quotes:
        write_csv(pd.concat(quotes,ignore_index=True),private/"L4_historical_marks.csv.gz")
    write_csv(cn,private/"CN_frozen_calendar.csv")
    write_csv(us,private/"XNYS_modeled_calendar.csv")
    write_csv(pd.DataFrame(metadata),public/"sequence_metadata.csv")
    write_csv(pd.DataFrame(asset_rows()),public/"asset_mapping.csv")
    write_csv(pd.DataFrame(tool_rows(specs)),public/"tool_mapping.csv")
    write_csv(pd.DataFrame(quality),public/"quality.csv")
    write_csv(pd.DataFrame(action_log),public/"action_audit.csv")
    write_csv(pd.concat(details,ignore_index=True).reindex(columns=["series","date","type","cash","split",
         "value_basis","pay_date","source","verification","observed_on_action_date"]),public/"action_details.csv")
    write_csv(pd.concat(outliers,ignore_index=True),public/"outliers.csv")
    write_csv(pd.DataFrame(support_rows()),public/"support_matrix.csv")
    write_csv(common_audit(results),public/"common_samples.csv")
    write_csv(pd.DataFrame(bridges),public/"verified_action_bridges.csv")
    cross_market(private,public,levels,cn,us)
    diagnostics(levels,public)
    # Independent comparison with 5.4.3 strict economic returns for the identical instruments.
    risk_path=record_input(ROOT/RISK,input_paths)
    prior=pd.read_csv(risk_path,parse_dates=["date"]).query("scope == 'etf_main' and kind == 'strict'")
    rows=[]
    for series,key in [("ETF_159915","growth"),("ETF_512890","dividend"),("ETF_511010","bond")]:
        both=results[series].merge(prior[["date",key]].dropna(),left_on="end",right_on="date",validate="one_to_one")
        rows.append(dict(series=series,n=len(both),max_abs_diff=(both.v-both[key]).abs().max()))
    write_csv(pd.DataFrame(rows),public/"frozen_return_recheck.csv")

    manifest={"cutoff":str(CUTOFF.date()),"baseline":"3c6b819d13adbc8854bbda023fd8514f5ec1f604",
              "audit_revision":"6.3.4-B1-R1","review_base":"54678f95aa9ff45613de69c2490c6038fc8e41d5",
              "versions":{p:md.version(p) for p in ("pandas","numpy","openpyxl","exchange-calendars","requests","tzdata")},
              "python":sys.version.split()[0],
              "inputs":input_hashes(input_paths),
              "code":{p.name:digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
              "code_dependencies":{name:digest(ROOT/name) for name in CODE_DEPENDENCIES},
              "private_outputs":{p.name:digest(p) for p in sorted(private.glob("*.csv*"))},
              "public_outputs":{p.name:digest(p) for p in sorted(public.glob("*.csv"))}}
    (public/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
    print(pd.DataFrame(quality).status.value_counts().to_string())
    print("Public coverage and audits, local returns and marks built")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for key in ("cache","private","public"):
        parser.add_argument("--"+key,type=Path,required=True)
    args=parser.parse_args()
    build(args.cache.resolve(),args.private.resolve(),args.public.resolve())
