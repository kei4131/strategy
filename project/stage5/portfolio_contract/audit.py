"""Release checks on frozen Stage A and the new contract examples."""

from datetime import date, datetime, time
from hashlib import sha256
import json
from pathlib import Path
import platform

import pandas as pd

from src.config import ROOT
from stage5.capital.market import verify_manifest
from stage5.portfolio_data.sources import project_csv
from .calendar import AssetOpen, ExecutionMode, Fact, SessionStatus, known_facts, next_open
from .demo import STAGE_A, archived_boundaries, balance_examples, bank_extra_dates, standard_events, standard_strategy
from .evidence import verify_notices
from .ledger import SHANGHAI
from .schema import ASSET,EVENT,STRATEGY,SCHEMA_VERSION


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_csv(path,frame):
    frame.to_csv(path,index=False,encoding="utf-8-sig",lineterminator="\n")


def json_write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")


def replay_checks(a,replay):
    stamp=json.loads((a/"data_audit_manifest.json").read_text("utf-8"))
    rows=[]
    for name,expected in stamp["derived_sha256"].items():
        original,new=digest(a/name),digest(replay/name)
        rows.append(dict(check=name,expected=expected,actual=new,passed=expected==new==original,
                         method="independent A replay, byte-exact CSV and archived checksum"))
    for filename,key in (("source_payloads.zip","source_payload_sha256"),("source_attempts.json","attempt_log_sha256")):
        measured=digest(a/"inputs"/filename)
        rows.append(dict(check=filename,expected=stamp[key],actual=measured,passed=stamp[key]==measured,
                         method="frozen source bytes"))
    checked_assets=pd.read_csv(replay/"quote_crosscheck.csv",dtype={"series":str})
    checked_ranges=pd.read_csv(replay/"common_intervals.csv").set_index("sample")
    values=[
        ("511010 dual vendor dates",checked_assets.query("series == '511010' and field == 'open'").joint_dates.iloc[0],3329),
        ("511010 close differences",checked_assets.query("series == '511010' and field == 'close'").violations.iloc[0],2),
        ("511520 dual vendor dates",checked_assets.query("series == '511520' and field == 'open'").joint_dates.iloc[0],999),
    ]
    for name,num in (("index_total_with_treasury_wealth",4008),("index_total_plus_signal_prewarm",2757),
                     ("etf_main_observed_raw",1908),("etf_main_primary_action_prefix",1681)):
        values.append((name,checked_ranges.loc[name,"valid"],num))
    for name,actual,expected in values:
        rows.append(dict(check=name,expected=expected,actual=actual,passed=actual==expected,method="archived A reference totals"))
    if not all(r["passed"] for r in rows):
        raise AssertionError("One or more original data checks changed")
    return pd.DataFrame(rows)


def historical_ranges(a,notices,calendar):
    df=pd.read_csv(a/"common_intervals.csv")
    kept=["index_total_with_treasury_wealth","index_total_plus_signal_prewarm","etf_main_dual_vendor_and_frozen_nav",
          "etf_backup_raw_and_frozen_nav","etf_main_primary_action_prefix"]
    selected=df.set_index("sample").loc[kept].reset_index().copy()
    quote=df.set_index("sample").loc["etf_main_dual_vendor_and_frozen_nav"]
    not_verified=notices.loc[notices["verification_status"]!="issuer_notice_primary_payment_terms_verified","ex_date"]
    end=min(pd.to_datetime(not_verified))-pd.Timedelta(days=1) if len(not_verified) else pd.Timestamp(quote["last"])
    start=pd.Timestamp(quote["first"])
    dates=calendar[(calendar>=start)&(calendar<=end)]
    missing=dates.intersection(pd.to_datetime(quote["missing_dates"].split("|")))
    valid=dates.difference(missing)
    new=dict(sample="etf_main_updated_primary_action_coverage",series=quote.series,
             start_requested=str(start.date()),end_requested=str(end.date()),first=str(valid.min().date()),
             last=str(valid.max().date()),valid=len(valid),missing=len(missing),internal_missing=len(missing),
             missing_rate=len(missing)/len(dates),max_gap=1 if len(missing) else 0,
             missing_dates="|".join(missing.strftime("%Y-%m-%d")),
             status="announced_payment_terms_covered_account_availability_remains_assumption")
    return pd.concat([selected,pd.DataFrame([new])],ignore_index=True)


def timeline_demo():
    days=[date(2026,1,5),date(2026,1,6),date(2026,1,7)]
    val=days[0]
    at=lambda d,h,m=0:datetime.combine(d,time(h,m),SHANGHAI)
    source=Fact("sample_nav",val,1,at(days[1],10))
    candidates=[
        AssetOpen("159915",d,at(d,9,30),True,SessionStatus.OBSERVED,2,at(d,9))
        for d in days[1:]]
    rows=[]
    for d,h,m in ((days[1],9,20),(days[1],10,1)):
        as_of=at(d,h,m)
        known=known_facts([source],as_of)
        opening=next_open(candidates,required_assets=["159915"],decision_at=as_of,valuation_date=val,
                          replay_through=at(days[2],16),mode=ExecutionMode.KNOWN) if known else None
        rows.append(dict(kind="synthetic_fund_nav",decision_at=as_of.isoformat(),valuation_date=val,
                   published_at=source.available_at.isoformat(),known=bool(known),
                   next_open=opening.isoformat() if opening else None))
    return pd.DataFrame(rows)


def run(out,evidence,replay=None,checkpoint=None):
    baseline=verify_manifest()
    from tempfile import TemporaryDirectory
    import subprocess
    import sys
    if replay is None:
        with TemporaryDirectory(prefix="stage541a-") as folder:
            subprocess.run([sys.executable,"-B","-m","stage5.portfolio_data","--inputs",
                            str(STAGE_A/"inputs"),"--output",folder],check=True)
            return run(out,evidence,Path(folder),checkpoint)
    calendar=project_csv(ROOT/"results_stage4/source_data/calendar_full.csv").index
    notices=verify_notices(evidence,STAGE_A,calendar)
    review=replay_checks(STAGE_A,replay)
    for label,value in (("notice_recheck.csv",notices),("stage_a_recheck.csv",review),
                        ("research_ranges.csv",historical_ranges(STAGE_A,notices,calendar))):
        write_csv(out/label,value)
    for filename,table in zip(("example_portfolio_weights.csv","example_module_reconciliation.csv",
                               "example_consolidated_positions.csv"),balance_examples(),strict=True):
        write_csv(out/filename,table)
    boundary,standard=archived_boundaries()
    write_csv(out/"calendar_boundaries.csv",boundary)
    write_csv(out/"bank_extra_observations.csv",bank_extra_dates())
    write_csv(out/"availability_demo.csv",timeline_demo())
    json_write(out/"contract_examples.json",dict(version=SCHEMA_VERSION,asset=standard,
        strategy=standard_strategy(),events=standard_events(notices)))
    rows=[]
    for table_name,schema in (("asset",ASSET),("strategy",STRATEGY),("event",EVENT)):
        rows.extend(dict(table=table_name,field=k,type=t,nullable=t.endswith("?"),meaning=definition)
                    for k,(t,definition) in schema.items())
    write_csv(out/"field_dictionary.csv",pd.DataFrame(rows))
    package=Path(__file__).parent
    manifest=dict(version=SCHEMA_VERSION,freeze_id=baseline["strategy_version"],cutoff=baseline["data_cutoff_Asia_Shanghai"],
        a_commit="6bbcc82d985b5f737edc7b148acbc87ba426fa63",front_checkpoint=checkpoint,
        module_sha256={p.name:digest(p) for p in sorted(package.glob("*.py"))},
        archived_a_manifest_sha256=digest(STAGE_A/"data_audit_manifest.json"),
        notice_retrieval_log_sha256=digest(evidence/"request_log.json"),
        asset_notice_success=int(notices.verification_status.str.contains("primary_payment_terms_verified").sum()),
        a_rechecks=len(review),runtime=dict(python=platform.python_version(),pandas=pd.__version__),
        no_portfolio_returns=True,derived_sha256={p.name:digest(p) for p in sorted(out.glob("*")) if p.is_file()})
    json_write(out/"manifest.json",manifest)
    print(f"5.4.1-B audit: {len(review)} A-stage checks; {manifest['asset_notice_success']} issuer notices verified")
