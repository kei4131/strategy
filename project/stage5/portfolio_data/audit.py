"""Data coverage, cross-source quote checks and corporate-action diagnostics."""

from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from stage5.capital.market import verify_manifest
from src.config import ETF_SUSPENSIONS, ROOT
from stage4.config import FROZEN_DATA
from .contract import common_sessions, valid_observations, adjacent_return
from .sources import CB_KEYS, CUTOFF, PRICE, Payloads, project_csv

LONG = ROOT/"results_stage4/source_data"
LISTED = {"159915":"2011-12-09","512890":"2019-01-18","511010":"2013-03-25","511520":"2022-10-25"}
START = {"161119":"2012-11-08","000015":"2013-03-08","511010":"2013-03-05","511520":"2022-08-19"}
ANNOUNCEMENTS = {
    "2013-06-03":("2013-05-28","docs_511010_201306","notice_all_fields"),
    "2015-10-09":("2015-09-25","docs_511010_201510","notice_all_fields"),
    "2025-09-23":("2025-09-18","docs_511010_202509","notice_all_fields"),
    "2025-12-26":("2025-12-23","docs_511010_annual","annual_confirms_ex_and_amount_vendor_pay_date"),
    "2026-03-25":("2026-03-20","docs_511010_202603","notice_all_fields"),
    "2026-06-25":("2026-06-22","docs_511010_202606","notice_all_fields"),
    "2026-09-18":("2026-09-15","docs_511010_202609","dual_vendor_notice_pdf_pending"),
}


def write(frame,path):
    frame.to_csv(path,index=False,encoding="utf-8-sig",lineterminator="\n")


def dates_text(idx):
    return "|".join(pd.DatetimeIndex(idx).strftime("%Y-%m-%d"))


def first(idx):
    return idx.min().date().isoformat() if len(idx) else ""


def last(idx):
    return idx.max().date().isoformat() if len(idx) else ""


def maximum_gap(expected,missing):
    valid=np.r_[True,~expected.isin(missing),True]
    good=np.flatnonzero(valid)
    return int(np.diff(good).max()-1)


def measure(name,frame,calendar,start,kind,quotes=False):
    """Coverage against the frozen exchange calendar, a proxy for NAV and interbank indices."""
    expected=calendar[(calendar>=pd.Timestamp(start))&(calendar<=CUTOFF)]
    data=frame.loc[:CUTOFF]
    ok=valid_observations(data,quotes=quotes)
    dates=data.index[ok].unique()
    real=dates.intersection(expected)
    missing=expected.difference(real)
    off=dates.difference(calendar)
    open_first=real.min() if len(real) else pd.NaT
    open_last=real.max() if len(real) else pd.NaT
    duplicate=data.index.duplicated(keep=False)
    reasons=[]
    for reason,days in (
        ("duplicate_date",data.index[duplicate]),("invalid_quote_or_level",data.index[~ok & ~duplicate]),
        ("off_exchange_calendar",off),("missing_expected",missing),("after_cutoff",frame.index[frame.index>CUTOFF])):
        reasons.extend(dict(series=name,date=t,issue=reason) for t in days.unique())
    return dict(series=name,kind=kind,first_observed=first(dates),last_observed=last(dates),
        observed_valid=len(dates),first_exchange=first(real),last_exchange=last(real),
        expected_from=start,expected_through=CUTOFF.date().isoformat(),expected_exchange=len(expected),
        valid_exchange=len(real),missing_exchange=len(missing),missing_rate=len(missing)/len(expected) if len(expected) else np.nan,
        duplicate_rows=int(duplicate.sum()),invalid_rows=int((~ok&~duplicate).sum()),
        before_start_within_calendar=int((dates.intersection(calendar)<pd.Timestamp(start)).sum()),
        pre_coverage_missing=int((expected<open_first).sum()) if len(real) else len(expected),
        off_exchange_calendar=len(off),rows_after_cutoff=int((frame.index>CUTOFF).sum()),
        max_consecutive_missing=maximum_gap(expected,missing),tail_missing=int((expected>open_last).sum()) if len(real) else len(expected),
        missing_dates=dates_text(missing)),real,reasons


def source_difference(em,tx,code):
    both=em.index.intersection(tx.index)
    rows=[]
    details=[]
    for key in [*PRICE,"volume_lots"]:
        diff=em.loc[both,key]-tx.loc[both,key]
        tol=.00100001 if key in PRICE else 1e-6
        for day in diff.index[diff.abs()>tol]:
            details.append(dict(series=code,date=day,issue="source_difference_"+key,eastmoney=em.loc[day,key],tencent=tx.loc[day,key],difference=diff.loc[day]))
        rows.append(dict(series=code,field=key,joint_dates=len(both),source_only_eastmoney=len(em.index.difference(tx.index)),
            source_only_tencent=len(tx.index.difference(em.index)),violations=int((diff.abs()>tol).sum()),
            tolerance=tol,max_abs=float(diff.abs().max()),median_abs=float(diff.abs().median())))
    return rows,details


def action_check(code,events,nav,raw,payload):
    rows=[]
    navactions=nav.index[nav.vendor_action_label.str.contains("分红",na=False)]
    for day,action in events.iterrows():
        entry=ANNOUNCEMENTS.get(str(day.date())) if code=="511010" else None
        day_record=pd.Timestamp(action.record_date)
        paid=pd.Timestamp(action.pay_date)
        assert day_record<=day<=paid
        if entry:
            notice_day,evidence,status=entry
            meta=payload.records[evidence]
        else:
            notice_day,evidence,status,meta="",f"div_{code}","vendor_unverified",{}
        rows.append(dict(code=code,ex_date=day,record_date=day_record,pay_date=paid,
            per_old_share=action.dividend_per_old_share,shares_ratio=action.shares_per_old_share,
            announced_date=notice_day,primary_reference=evidence,primary_status=status,
            primary_url=meta.get("url",""),found_in_nav_disclosure=day in navactions,
            observed_ex_date_quote=day in raw.index,observed_pay_date_quote=paid in raw.index))
    for day in navactions.difference(events.index):
        rows.append(dict(code=code,ex_date=day,primary_status="nav_event_absent_in_action_table"))
    return rows


def frozen_inventory(output):
    snapshot=json.loads((FROZEN_DATA.parent/"manifest.json").read_text("utf-8"))
    long=json.loads((LONG/"manifest.json").read_text("utf-8"))
    files=[*sorted(FROZEN_DATA.glob("*.csv")),*[LONG/(name+".csv") for name in long["sources"]],
           ROOT/"results_stage4/frozen_rotation_75_daily.csv",ROOT/"results_stage4/frozen_baseline.json",
           ROOT/"results_stage4/long_coverage.json",ROOT/"src/market_data.py",ROOT/"fetch_data.py",ROOT/"tracker/update.py"]
    rows=[]
    for path in files:
        if not path.is_file():
            continue
        label=path.stem
        known=long["sources"].get(label,{}) if path.parent==LONG else {}
        if path.parent==FROZEN_DATA:
            at=snapshot["updated_at"]
        elif path.parent==LONG:
            at=long["acquired_at"]
        else:
            at=""
        rows.append(dict(path=path.relative_to(ROOT).as_posix(),used_as="frozen historical evidence",
            acquired_or_frozen_at_cst=at,provider=known.get("provider","repository snapshot"),
            sha256=sha256(path.read_bytes()).hexdigest(),source_original_retained=True))
    write(pd.DataFrame(rows),output/"frozen_inputs.csv")
    return len(rows)


def audit(folder,output):
    freeze=verify_manifest()
    payload=Payloads(folder)
    calendar=project_csv(LONG/"calendar_full.csv").index
    cal=calendar[calendar<=CUTOFF]
    output.mkdir(parents=True,exist_ok=True)
    market=output/"market"
    market.mkdir(exist_ok=True)
    coverage,issues=[],[]
    availability={}
    def register(name,frame,start,kind,quotes=False):
        row,real,notes=measure(name,frame,cal,start,kind,quotes)
        coverage.append(row)
        availability[name]=real
        issues.extend(notes)
        return row

    for name in ("cni_399006","cni_399606","csi_H30269","csi_H20269"):
        register(name,project_csv(LONG/(name+".csv")),"2010-06-01","index")
    for name in ("399006","H30269"):
        register("frozen_"+name,project_csv(FROZEN_DATA/(name+".csv")),"2014-01-02","index_signal")
    for code in ("159915","512890"):
        frame=project_csv(FROZEN_DATA/f"etf_{code}_raw.csv").rename(columns={"volume":"volume_lots"})
        if code=="159915":
            repair=project_csv(FROZEN_DATA/"etf_159915_tencent_supplement.csv").rename(columns={"volume":"volume_lots"})
            issues.extend(dict(series=code,date=t,issue="existing_frozen_volume_patch") for t in repair.index)
            frame=pd.concat([frame.drop(frame.index.intersection(repair.index)),repair]).sort_index()
        register(code,frame,LISTED[code],"etf_execution",True)
        cb=project_csv(LONG/f"tx_{code}_hfq.csv")
        register(code+"_provider_hfq",cb,LISTED[code],"provider_adjusted_diagnostic")
        acts=project_csv(FROZEN_DATA/f"etf_{code}_actions.csv")
        issues.extend(dict(series=code,date=t,issue="published_frozen_split_effective_in_valuation_ledger") for t in acts.index)
        issues.extend(dict(series=code,date=pd.Timestamp(t),issue="documented_halt") for t in ETF_SUSPENSIONS.get(code,()))
    module=project_csv(ROOT/"results_stage4/frozen_rotation_75_daily.csv").rename(columns={"nav":"close"})
    register("frozen_rotation_75",module,"2019-01-18","frozen_strategy_nav")

    cb_end={}
    cb_quality=[]
    for key in CB_KEYS:
        x=payload.bond(key)
        register(key,x,"2002-01-04","interbank_duration" if key.endswith("duration") else "interbank_wealth")
        clipped=x.loc[:CUTOFF]
        cb_end[key]=float(clipped["close"].iloc[-1])
        if not key.endswith("duration"):
            change=clipped["close"].pct_change(fill_method=None)
            flags=change[change.abs().gt(.02)]
            cb_quality.append(dict(series=key,valid_observation_changes=int(change.notna().sum()),
               abs_change_max=float(change.abs().max()),abs_over_2pct=len(flags),
               series_calendar="native_observations",flag_dates=dates_text(flags.index)))
            issues.extend(dict(series=key,date=d,issue="wealth_change_over_2pct",difference=val)
                          for d,val in flags.items())
        write(clipped.reset_index(),market/(key+".csv"))
    h=payload.csi("index_H00140_csi")
    try:
        additional=payload.csi("index_H00140_tail")
    except (KeyError, ValueError):
        issues.append(dict(series="H00140",date=CUTOFF,issue="empty_or_unusable_official_tail"))
    else:
        h=pd.concat([h,additional]).sort_index()
    register("H00140",h,"2010-01-04","full_price_diagnostic")
    write(h.loc[:CUTOFF].reset_index(),market/"csi_H00140_full_price.csv")

    bonds={}
    event_rows=[]
    differences=[]
    liquidity=[]
    returns_review=[]
    for code in ("511010","511520"):
        since=int(LISTED[code][:4])
        current=payload.quote(f"em_{code}_raw",code,"raw")
        txs=pd.concat([payload.quote(f"tx_{code}_raw_{y}",code,"raw") for y in range(since,2027,2)]).sort_index()
        adjusted=payload.quote(f"em_{code}_hfq",code,"hfq")
        tx_hfq=pd.concat([payload.quote(f"tx_{code}_hfq_{y}",code,"hfq") for y in range(since,2027,2)]).sort_index()
        register(code,current,LISTED[code],"etf_execution",True)
        register(code+"_tencent",txs,LISTED[code],"independent_etf_execution",True)
        register(code+"_eastmoney_hfq",adjusted,LISTED[code],"provider_adjusted_diagnostic")
        register(code+"_tencent_hfq",tx_hfq,LISTED[code],"provider_adjusted_diagnostic")
        both=availability[code].intersection(availability[code+"_tencent"])
        rows,detail=source_difference(current.loc[availability[code]],txs.loc[availability[code+"_tencent"]],code)
        differences.extend(rows)
        issues.extend(detail)
        bonds[code]=(current,adjusted)
        for tag,source in (("unadjusted",current),("tencent_unadjusted",txs),("eastmoney_hfq",adjusted),("tencent_hfq",tx_hfq)):
            write(source.loc[:CUTOFF].reset_index(),market/f"{code}_{tag}.csv")
        relevant=current.loc[both]
        for label,look in (("full",relevant),("last_252_exchange_opens",relevant.tail(252))):
            v=look.turnover_cny
            liquidity.append(dict(code=code,window=label,rows=len(v),median_turnover_cny=v.median(),p10_turnover_cny=v.quantile(.1),
                                  min_turnover_cny=v.min(),median_volume_lots=look.volume_lots.median()))
    for code in START:
        nav=payload.nav(code)
        register(code+"_nav",nav,START[code],"fund_unit_nav")
        events=payload.actions(code)
        event_rows.extend(action_check(code,events,nav,bonds[code][0] if code in bonds else nav,payload))
        write(nav.loc[:CUTOFF].reset_index(),market/f"{code}_unit_nav.csv")
        write(events.loc[:CUTOFF].reset_index(),market/f"{code}_cash_actions.csv")
        if code not in bonds:
            continue
        current,hfq=bonds[code]
        price=current.close.loc[availability[code]]
        relevant=cal[(cal>=pd.Timestamp(LISTED[code]))&(cal<=CUTOFF)]
        total_r=adjacent_return(price,events.loc[:CUTOFF],relevant)
        plain=price.reindex(relevant).pct_change(fill_method=None)
        adj=hfq.close.reindex(relevant).pct_change(fill_method=None)
        unit_nav=nav.close.reindex(relevant)
        nav_r=adjacent_return(nav.close.sort_index(),events.loc[:CUTOFF],relevant)
        action_align=events["dividend_per_old_share"].reindex(relevant,fill_value=0)
        threshold=.02 if code=="511010" else .05
        flagged=plain.abs().gt(threshold)|total_r.abs().gt(threshold)|adj.sub(total_r).abs().gt(.001)|action_align.gt(0)
        for date in relevant[flagged]:
            returns_review.append(dict(code=code,date=date,raw_return=plain.loc[date],cash_adjusted_return=total_r.loc[date],
                hfq_vendor_return=adj.loc[date],vendor_minus_reconstructed=adj.loc[date]-total_r.loc[date],
                unit_nav=unit_nav.loc[date],nav_cash_adjusted_return=nav_r.loc[date],cash_per_old_share=action_align.loc[date],
                abs_raw_or_total_jump=bool(abs(plain.loc[date])>threshold or abs(total_r.loc[date])>threshold),
                event_flag=action_align.loc[date]>0,review_status="retained_for_review"))
        write(pd.DataFrame(dict(date=relevant,raw_close=price.reindex(relevant).to_numpy(),unit_nav=unit_nav.to_numpy(),
            raw_return=plain.to_numpy(),cash_adjusted_return=total_r.to_numpy(),hfq_vendor_return=adj.to_numpy(),
            nav_cash_adjusted_return=nav_r.to_numpy(),cash_per_old_share=action_align.to_numpy(),
            observed_quote=relevant.isin(price.index),tradable_date_observed=relevant.isin(price.index))),market/f"{code}_diagnostic_returns.csv")
    for code in ("159915","512890"):
        external=payload.actions(code)
        approved=project_csv(FROZEN_DATA/f"etf_{code}_actions.csv")
        for day in external.index.difference(approved.index):
            issues.append(dict(series=code,date=day,issue="external_cash_date_missing_from_frozen"))

    candidates=[
        ("equity_price_only",["cni_399006","csi_H30269"],"2010-06-01",CUTOFF,"equity_price_data"),
        ("equity_total_only",["cni_399606","csi_H20269"],"2010-06-01",CUTOFF,"equity_return_data"),
        ("index_total_with_treasury_wealth",["cni_399606","csi_H20269","cb_gov_3_5"],"2010-06-01",CUTOFF,"descriptive_includes_early_index_history"),
        ("index_total_after_equity_family_release",["cni_399606","csi_H20269","cb_gov_3_5"],"2013-12-19",CUTOFF,"H20269_own_release_unverified"),
        ("index_total_plus_signal_prewarm",["cni_399006","csi_H30269","cni_399606","csi_H20269","cb_gov_3_5"],"2015-07-29",CUTOFF,"reuse_5.3_prewarm_boundary"),
        ("index_total_with_broad_wealth",["cni_399606","csi_H20269","cb_broad_wealth"],"2010-06-01",CUTOFF,"broader_credit_exposure_sensitivity"),
        ("index_full_price_H00140_diagnostic",["cni_399006","csi_H30269","H00140"],"2010-06-01",CUTOFF,"mixed_price_diagnostic_not_total_return"),
        ("etf_main_observed_raw",["159915","512890","511010"],"2019-01-18",CUTOFF,"quote_coverage_only"),
        ("etf_main_dual_vendor_and_frozen_nav",["159915","512890","511010","511010_tencent","frozen_rotation_75"],"2019-01-18",CUTOFF,"actual_ledger_data_conditional_on_actions"),
        ("etf_main_primary_action_prefix",["159915","512890","511010","511010_tencent","frozen_rotation_75"],"2019-01-18",
         min(pd.Timestamp(x) for x,(_,_,status) in ANNOUNCEMENTS.items() if status!="notice_all_fields")-pd.Timedelta(days=1),
         "conservative_prefix_before_first_unverified_primary_pay_terms"),
        ("etf_backup_raw_and_frozen_nav",["159915","512890","511520","511520_tencent","frozen_rotation_75"],"2022-10-25",CUTOFF,"shorter_and_action_review"),
        ("etf_main_with_unit_nav_diagnostic",["159915","512890","511010_nav"],"2019-01-18",CUTOFF,"nav_not_execution_price"),
        ("etf_equity_with_000015_nav",["159915","512890","000015_nav"],"2019-01-18",CUTOFF,"nav_only"),
        ("etf_equity_with_161119_nav",["159915","512890","161119_nav"],"2019-01-18",CUTOFF,"nav_only"),
    ]
    figures=[]
    for label,names,start,end,meaning in candidates:
        joint,missing=common_sessions([availability[n] for n in names],cal,pd.Timestamp(start),end)
        expected=cal[(cal>=pd.Timestamp(start))&(cal<=end)]
        inside=expected[(expected>=joint.min())&(expected<=joint.max())] if len(joint) else expected[:0]
        figures.append(dict(sample=label,series="|".join(names),start_requested=start,end_requested=end.date().isoformat(),
            first=first(joint),last=last(joint),valid=len(joint),missing=len(missing),internal_missing=len(inside.difference(joint)),
            missing_rate=len(missing)/len(expected),max_gap=maximum_gap(expected,missing),
            missing_dates=dates_text(missing),status=meaning))
    write(pd.DataFrame(coverage),output/"coverage.csv")
    write(pd.DataFrame(figures),output/"common_intervals.csv")
    write(pd.DataFrame(issues),output/"data_issues.csv")
    write(pd.DataFrame(event_rows),output/"cash_action_checks.csv")
    write(pd.DataFrame(returns_review),output/"price_jump_review.csv")
    write(pd.DataFrame(differences),output/"quote_crosscheck.csv")
    write(pd.DataFrame(liquidity),output/"liquidity_check.csv")
    write(pd.DataFrame(cb_quality),output/"bond_index_quality.csv")
    snapshot=dict(strategy=freeze["strategy_version"],cutoff=CUTOFF.date().isoformat(),
        source_payload_sha256=sha256((folder/"source_payloads.zip").read_bytes()).hexdigest(),
        attempt_log_sha256=sha256((folder/"source_attempts.json").read_bytes()).hexdigest(),
        verified_payloads=sorted(payload.used),frozen_inventory_rows=frozen_inventory(output),
        processing_note="No portfolio NAV or A–E performance is calculated.",
        derived_sha256={p.relative_to(output).as_posix():sha256(p.read_bytes()).hexdigest() for p in output.rglob("*.csv")},
        last_observed_cb_values=cb_end,pandas=pd.__version__,numpy=np.__version__)
    (output/"data_audit_manifest.json").write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n","utf-8")
