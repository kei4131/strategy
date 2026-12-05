"""Read protected market and event data on separate valuation and execution calendars."""
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from hashlib import sha256

import numpy as np
import pandas as pd

from src.config import ROOT, ETF_SUSPENSIONS
from src.market_data import load_dated_csv, REPAIR_NAME
from stage2.engine import build_signal_schedule, rotation_orders
from stage5.capital.config import FROZEN_DATA
from stage5.capital.market import load_research_market
from stage5.execution.history import marks_from
from stage5.portfolio_contract.calendar import MarkInput, SessionStatus, value_sessions
from stage5.portfolio_contract.ledger import SHANGHAI, Dividend, amount
from stage5.portfolio_contract.schema import engine_input

A = ROOT / "results_stage5/portfolio_data"
B = ROOT / "results_stage5/portfolio_contract"
M = ROOT / "results_stage5/mechanism"
FROZEN = ROOT / "results_stage4"
MAIN_START = "2019-01-18"
COMMON_START = "2022-10-25"
THEORY_START = "2015-07-29"
END = "2026-12-04"
THEORY_END = "2026-12-03"
INPUTS = (
    A/"market/511010_unadjusted.csv", A/"market/511520_unadjusted.csv",
    A/"market/511010_cash_actions.csv", A/"market/511520_cash_actions.csv",
    A/"cash_action_checks.csv", A/"market/cb_gov_3_5.csv", A/"common_intervals.csv",
    B/"notice_recheck.csv", M/"index_series.csv", M/"data_coverage.csv",
    FROZEN/"frozen_baseline.json", FROZEN/"source_data/calendar_full.csv",
    FROZEN/"frozen_rotation_75_daily.csv", FROZEN/"frozen_rotation_75_trades.csv",
    ROOT/"results_stage5/execution/frozen_validation.json",
)

def digest(path: Path):
    return sha256(path.read_bytes()).hexdigest()

@dataclass(frozen=True)
class Inputs:
    ideal: pd.DataFrame
    raw: dict
    events: dict
    orders: pd.DataFrame
    etf_schedule: pd.DataFrame
    theory: pd.DataFrame
    theory_schedule: pd.DataFrame
    theory_orders: pd.DataFrame
    manifest: dict

def share_prices(frame, dates, known_halts=(), split_factors=None):
    prices = frame.reindex(dates)[["open", "close"]].rename(columns={"open":"raw_open","close":"raw_close"})
    positive = prices.notna().all(axis=1) & prices.gt(0).all(axis=1)
    if (prices.notna().any(axis=1) & ~positive).any():
        raise ValueError("Invalid or partial raw price")
    halts = set(pd.to_datetime(list(known_halts)))
    if any(d in halts for d in dates[positive]):
        raise ValueError("Observed opening conflicts with archived halt")
    status = [SessionStatus.HALTED if d in halts else SessionStatus.OBSERVED if p else SessionStatus.MISSING
              for d,p in zip(dates,positive,strict=True)]
    factors = {} if split_factors is None else split_factors
    marks = value_sessions(MarkInput(d.date(),s,None if not p else c, factors.get(d,1))
                           for d,s,p,c in zip(dates,status,positive,prices.raw_close,strict=True))
    valuations = list(marks)
    return prices.assign(status=[s.value for s in status],tradable=positive,
       valuation=[float(m.price) if m.price is not None else np.nan for m in valuations],
       stale=[m.stale_price for m in valuations])

def equity_splits(asset):
    path=FROZEN_DATA/f"etf_{asset}_actions.csv"
    actions=load_dated_csv(path)
    if actions.dividend_per_old_share.ne(0).any():
        raise ValueError("Equity cash terms must first be supplied with record and payment dates")
    return actions.shares_per_old_share.to_dict()

def bond_actions():
    old=pd.read_csv(A/"cash_action_checks.csv",dtype={"code":str})
    new=pd.read_csv(B/"notice_recheck.csv",dtype={"asset_id":str})
    for notice in new.itertuples():
        if notice.verification_status!="issuer_notice_primary_payment_terms_verified":
            raise ValueError("Missing original dividend terms")
        mask=old.code.eq(notice.asset_id)&old.ex_date.eq(notice.ex_date)
        if mask.sum()!=1:
            raise ValueError("Missing or duplicate earlier evidence")
        q=old.loc[mask].iloc[0]
        if (q.record_date,q.pay_date)!=(notice.record_date,notice.pay_date) or not np.isclose(
                float(q.per_old_share),float(notice.per_old_share),atol=1e-10,rtol=0):
            raise ValueError("Debt dividend archives disagree")
        old.loc[mask,["primary_status","primary_url"]]=[notice.verification_status,notice.source_url]
    events={}
    for asset in ("511010","511520"):
        raw=load_dated_csv(A/f"market/{asset}_cash_actions.csv")
        by_date=old[old.code.eq(asset)].set_index("ex_date")
        found=[]
        for d,row in raw.iterrows():
            if row.shares_per_old_share!=1:
                raise ValueError("Bond split missing from adapted terms")
            values=by_date.loc[d.strftime("%Y-%m-%d")]
            record=pd.Timestamp(row.record_date).date()
            pay=pd.Timestamp(row.pay_date).date()
            if (values.record_date,values.pay_date)!=(str(record),str(pay)) or not np.isclose(
                    float(values.per_old_share),float(row.dividend_per_old_share),atol=1e-10,rtol=0):
                raise ValueError("Dividend source values differ")
            action=Dividend(f"{asset}-{d.date()}",asset,pd.Timestamp(values.announced_date).date(),
                            record,d.date(),pay,amount(str(round(float(row.dividend_per_old_share),8))))
            found.append((action,values.primary_status,values.primary_url))
        events[asset]=found
    return events

def theory_inputs(panel, wealth):
    engine_input("index","index_total")
    pair=panel[["growth_price","dividend_price","growth_total","dividend_total"]].dropna()
    marks=marks_from(pair,"price")
    observed=pair.join(wealth.rename("bond_total")).dropna().loc[THEORY_START:THEORY_END].copy()
    if len(observed)!=2757 or str(observed.index[0].date())!=THEORY_START or str(observed.index[-1].date())!=THEORY_END:
        raise ValueError("Unexpected preregistered common index dates")
    trading=pd.DataFrame({"date":observed.index,"tradable":True})
    schedule=build_signal_schedule(marks,trading)
    orders=rotation_orders(schedule,.75)
    return observed,schedule,orders

def opening(d):
    return datetime.combine(pd.Timestamp(d).date(),time(9,30),SHANGHAI)

def recent_target_entry(orders, start, prior_target=True):
    start=pd.Timestamp(start)
    prior=orders.loc[orders.date.lt(start)]
    follow=orders.loc[orders.date.ge(start)].copy()
    if not prior_target or prior.empty or follow.date.eq(start).any():
        return follow,prior.iloc[-1].date if not prior.empty else pd.NaT
    old=prior.iloc[[-1]].copy()
    old["signal_date"]=old["date"]  # the timestamp of the last completed target, not a new signal
    old["date"]=start
    old["reason"]="copy_previous_executed_target"
    return pd.concat([old,follow],ignore_index=True),prior.iloc[-1].date

def load():
    _,ideal,marks,freeze=load_research_market()
    schedule=build_signal_schedule(marks,ideal)
    orders=rotation_orders(schedule,freeze["main_target_growth_when_growth_is_cheap"])
    dates=pd.DatetimeIndex(ideal.date)
    raw={}
    for asset in ("159915","512890"):
        market=load_dated_csv(FROZEN_DATA/f"etf_{asset}_raw.csv")
        if asset=="159915":
            patch=load_dated_csv(FROZEN_DATA/REPAIR_NAME)[["open","close"]]
            market.loc[patch.index,patch.columns]=patch
        raw[asset]=share_prices(market,dates,ETF_SUSPENSIONS.get(asset,()),equity_splits(asset))
    for asset in ("511010","511520"):
        raw[asset]=share_prices(load_dated_csv(A/f"market/{asset}_unadjusted.csv"),dates)
    common=pd.concat([raw[code].tradable for code in ("159915","512890","511010")],axis=1).all(axis=1)
    alternate=pd.concat([raw[code].tradable for code in raw],axis=1).all(axis=1).loc[COMMON_START:]
    if (len(dates),int(common.sum()),len(alternate),int(alternate.sum()))!=(1910,1908,999,999):
        raise ValueError("Frozen ETF sample differs from preregistration")
    panel=load_dated_csv(M/"index_series.csv")
    wealth=load_dated_csv(A/"market/cb_gov_3_5.csv").close
    theory,schedule_i,orders_i=theory_inputs(panel,wealth)
    return Inputs(ideal,raw,bond_actions(),orders,schedule,theory,schedule_i,orders_i,freeze)
