"""Small constructed examples and limited frozen-calendar boundary observations."""

from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256

import pandas as pd

from src.config import ROOT
from stage4.config import FROZEN_DATA
from stage5.portfolio_data.sources import project_csv
from .calendar import MarkInput, SessionStatus, observed_return_spans, value_sessions
from .ledger import Account, Dividend, SHANGHAI, TARGETS, look_through, ZERO
from .schema import validate

STAGE_A=ROOT/"results_stage5/portfolio_data"
FROZEN_NAV=ROOT/"results_stage4/frozen_rotation_75_daily.csv"


def balance_examples():
    values=[]
    accounts_out=[]
    positions=[]

    def snapshot(label,books,prices):
        result=look_through(books,prices,TARGETS["C"])
        values.append(dict(example=label,nav=result["nav"],**result["weights"]))
        for row in result["modules"]:
            accounts_out.append(dict(example=label,**row))
        for asset,dollars in result["securities"].items():
            positions.append(dict(example=label,asset=asset,value=dollars,weight=result["security_weights"][asset]))

    prices=dict.fromkeys(("159915","512890","511010","511520"),20)
    red=Account("dividend",{"512890":125})
    bond=Account("bond",{"511010":250})
    rotation_g=Account("rotation",{"159915":"93.75","512890":"31.25"})
    rotation_d=Account("rotation",{"159915":"31.25","512890":"93.75"})
    snapshot("growth_75", [rotation_g,red,bond],prices)
    snapshot("dividend_75", [rotation_d,red,bond],prices)
    snapshot("rotation_entirely_waiting", [Account("rotation",waiting_cash=2500),red,bond],prices)
    snapshot("natural_drift", [rotation_g,red,bond],dict(prices,**{"159915":24,"511010":19}))
    snapshot("round_lot_execution", [Account("rotation",{"159915":3000,"512890":500},available_cash=240),
        Account("dividend",{"512890":4800},available_cash=106),Account("bond",{"511010":100})],
        {"159915":"1.79","512890":"1.28","511010":125})
    snapshot("alternate_bond_and_liability", [rotation_g,red,
        Account("bond",{"511520":250},accrued_fee=2),Account("unallocated",available_cash=100)],prices)

    onset=date(2026,1,5)
    ex=date(2026,1,6)
    paid=date(2026,1,8)
    can_use=date(2026,1,9)
    event=Dividend("demo_1","511010",date(2025,12,30),onset,ex,paid,Decimal("1.2"))
    credit=Account("bond",{"511010":100})
    event_prices={"511010":"123.8"}
    ent=credit.snapshot_entitlement(event,datetime.combine(onset,time(15),SHANGHAI))
    closed=[Account("rotation"),Account("dividend"),credit]
    snapshot("pre_ex",closed,{"511010":125})
    credit.accrue_dividend(event,ent,datetime.combine(ex,time(9,30),SHANGHAI))
    snapshot("unpaid_receivable",closed,event_prices)
    credit.settle_dividend(event,datetime.combine(paid,time(16),SHANGHAI),
        [datetime.combine(day,time(9,30),SHANGHAI) for day in (paid,can_use)])
    snapshot("credited_but_locked",closed,event_prices)
    credit.release_spendable(datetime.combine(can_use,time(9,30),SHANGHAI))
    snapshot("spendable_cash",closed,event_prices)
    return tuple(pd.DataFrame(rows) for rows in (values,accounts_out,positions))


def archived_boundaries():
    a=project_csv(FROZEN_DATA/"etf_159915_raw.csv")
    b=project_csv(FROZEN_DATA/"etf_512890_raw.csv")
    debt=project_csv(STAGE_A/"market/511010_unadjusted.csv")
    marks={"159915":a,"512890":b,"511010":debt}
    source_paths={asset:p for asset,p in (("159915",FROZEN_DATA/"etf_159915_raw.csv"),
       ("512890",FROZEN_DATA/"etf_512890_raw.csv"),("511010",STAGE_A/"market/511010_unadjusted.csv"))}
    sessions=pd.DatetimeIndex(["2021-02-05","2021-02-08","2021-02-09","2021-10-21","2021-10-22","2021-10-25"])
    halts={"159915":pd.Timestamp("2021-02-08"),"512890":pd.Timestamp("2021-10-22")}
    boundary={}
    standardized=[]
    for asset,frame in marks.items():
        rows=[]
        for window in (sessions[:3],sessions[3:]):
            chunk=[]
            for dt in window:
                status=SessionStatus.HALTED if halts.get(asset)==dt else SessionStatus.OBSERVED
                price=Decimal(str(frame.loc[dt,"close"])) if status==SessionStatus.OBSERVED else None
                split=Decimal(2) if asset=="512890" and dt==pd.Timestamp("2021-10-25") else Decimal(1)
                chunk.append(MarkInput(dt.date(),status,price,split))
            spans={row["date"]:row for row in observed_return_spans(chunk,{})}
            for day,mark in zip(window,value_sessions(chunk),strict=True):
                raw=frame.loc[day] if mark.status==SessionStatus.OBSERVED else None
                rows.append(dict(asset=asset,valuation_date=mark.date,scheduled_session=True,
                    status=mark.status.value,raw_open=raw.open if raw is not None else None,
                    raw_close=raw.close if raw is not None else None,valuation_mark=mark.price,
                    stale_price=mark.stale_price,tradable=raw is not None,
                    available_at=None,calendar_use="observed_status_only",
                    split_for_archived_valuation=2 if asset=="512890" and day==pd.Timestamp("2021-10-25") else 1,
                    **{k:v for k,v in spans.get(mark.date,{}).items() if k!="date"}))
        for row in rows:
            day=row["valuation_date"].isoformat()
            standard=dict(asset_id=asset,asset_type="etf",date=day,valuation_date=day,
                available_at=None,definitively_seen_at=None,raw_open=row["raw_open"],raw_close=row["raw_close"],
                valuation_mark=row["valuation_mark"],adjusted_close=None,total_return_index=None,
                daily_total_return=row.get("daily_return"),distribution=None,scheduled_session=True,tradable=row["tradable"],
                stale_price=row["stale_price"],status=row["status"],price_basis="raw_plus_events",
                data_source=source_paths[asset].relative_to(ROOT).as_posix(),
                source_hash=sha256(source_paths[asset].read_bytes()).hexdigest())
            standard["null_reasons"]={k:("publication_time_not_archived" if k in ("available_at","definitively_seen_at")
                else "confirmed_halt_no_trade" if k in ("raw_open","raw_close") else "not_applicable_or_not_adjacent_in_example")
                for k,v in standard.items() if v is None}
            standardized.append(validate("asset",standard))
        boundary[asset]=rows
    return pd.DataFrame([r for rows in boundary.values() for r in rows]),standardized


def standard_strategy():
    t=project_csv(FROZEN_NAV)
    checksum=sha256(FROZEN_NAV.read_bytes()).hexdigest()
    rows=[]
    for dt in t.index[t.index.isin(pd.to_datetime(["2019-01-18","2021-02-08","2021-10-22"]))]:
        x=t.loc[dt]
        sample=dict(strategy_id="rotation-75-stage3-frozen-v1",valuation_date=dt.date().isoformat(),
            strategy_nav=x.nav,strategy_daily_return=x.daily_return,strategy_cash=x.cash_weight*x.nav,
            strategy_fee=x.cost,strategy_available_date=None,strategy_available_at=None,
            underlying_position_weights={"159915":x.growth_weight,"512890":x.dividend_weight},
            data_source=FROZEN_NAV.relative_to(ROOT).as_posix(),source_hash=checksum,
            null_reasons={"strategy_available_date":"archived_NAV_has_no_publication_date",
                          "strategy_available_at":"archived_NAV_has_no_publication_instant"})
        rows.append(validate("strategy",sample))
    return rows


def standard_events(notices):
    rows=[]
    for item in notices.to_dict("records"):
        if item["verification_status"]!="issuer_notice_primary_payment_terms_verified":
            continue
        row=dict(asset_id="511010",event_id=f"511010-{item['ex_date']}",published_date=str(item["announcement_date"]),
                 announced_at=None,record_date=str(item["record_date"]),ex_date=str(item["ex_date"]),
                 pay_date=str(item["pay_date"]),available_cash_at=None,cash_per_old_share=item["per_old_share"],
                 shares_per_old_share=1,verification_status=item["verification_status"],data_source=item["source_url"],
                 source_hash=item["source_sha256"],null_reasons={"announced_at":"date_only_in_issuer_document",
                     "available_cash_at":"investor_specific_timestamp_not_in_notice"})
        rows.append(validate("event",row))
    return rows


def bank_extra_dates():
    bank=project_csv(STAGE_A/"market/cb_gov_3_5.csv")
    sh=project_csv(ROOT/"results_stage4/source_data/calendar_full.csv").index
    extra=bank.loc[bank.index.difference(sh)]
    return extra.rename(columns={"close":"official_wealth"}).reset_index().assign(
        exchange_scheduled=False,exchange_tradable=False,execution_price=None,
        available_at=None,availability_reason="native_observation_no_timestamp")
