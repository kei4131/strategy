"""Read frozen data in the two price conventions used by the portfolio ledgers."""
from dataclasses import dataclass
from pathlib import Path
import json
import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.portfolio_base.inputs import load as base_inputs, equity_splits, FROZEN
from stage5.portfolio_base.engine import ALLOCATIONS
from stage5.portfolio_risk.pnl import validate_source

MODULE=("rotation","static_red","bond")
SLOTS=("rotation_growth","rotation_dividend","static_dividend","bond")
ASSETS=("159915","512890","512890","511010")
OWNER=np.array([0,0,1,2])
CAPITALS=(1000,3000,5000,10000,20000,30000,50000,100000)
FIRST_CAPITAL=100000.
FAMILY=("R0","R1","R2","R3","R4","R5")
STUDY_ROOT=ROOT/"results_stage5/portfolio_base"
REVIEW="9c6b05e48acdab931c2d9e957d04ca0f4300d84f"
@dataclass(frozen=True)
class Tape:
    dates: pd.DatetimeIndex
    opens: np.ndarray         # valuation only when the corresponding flag is false
    closes: np.ndarray
    tradable: np.ndarray
    splits: np.ndarray
    schedule: dict
    rules_due: dict
    cash_due: frozenset
    record: dict
    ex: dict
    pay: dict
    theory: bool
    observed_raw_open: np.ndarray

def boundary(dates,freq):
    key=dates.to_period(freq)
    return set(np.flatnonzero(key[:-1]!=key[1:]))

def parse_tape(data,basis):
    if basis=="theory":
        index=data.theory.index
        c=data.theory[["growth_total","dividend_total","dividend_total","bond_total"]].to_numpy(dtype=float)
        o=c.copy()
        observed=o.copy()
        tradable=np.ones((len(index),4),dtype=bool)
        split=np.ones_like(c)
        schedule=data.theory_orders
        events=[]
    else:
        index=pd.DatetimeIndex(data.ideal.date)
        raw=[data.raw[k].loc[index] for k in ASSETS]
        c=np.column_stack([x.valuation.to_numpy(float) for x in raw])
        observed=np.column_stack([x.raw_open.to_numpy(float) for x in raw])
        tradable=np.column_stack([x.tradable.to_numpy(bool) for x in raw])
        o=np.where(tradable,observed,c)
        split=np.ones_like(c)
        factors=pd.Series(equity_splits("512890"),dtype=float).reindex(index,fill_value=1.).to_numpy()
        split[:,2]=factors
        if basis=="raw":
            split[:,1]=factors
        elif basis=="economic":
            a=data.ideal.set_index("date").loc[index]
            c[:,:2]=a[["growth_close","dividend_close"]].to_numpy(float)
            op=a[["growth_open","dividend_open"]].to_numpy(float)
            o[:,:2]=np.where(tradable[:,:2],op,c[:,:2])
        else:
            raise ValueError(basis)
        schedule=data.orders
        events=data.events["511010"]
    event_maps=[{}, {}, {}]
    for event,proof,url in events:
        if event.record_date<index[0].date() or event.ex_date>index[-1].date():
            continue
        for field,table in zip(("record_date","ex_date","pay_date"),event_maps,strict=True):
            stamp=pd.Timestamp(getattr(event,field))
            if stamp in index:
                i=index.get_loc(stamp)
                table.setdefault(i,[]).append((event.event_id,float(event.per_old_share),proof,url))
            elif stamp<=index[-1]:
                raise ValueError(f"Unobserved company-action date {stamp}")
    orders={index.get_loc(row.date):row for row in schedule.itertuples()}
    if not (np.isfinite(o).all() and np.isfinite(c).all() and (o>0).all() and (c>0).all()):
        raise ValueError("Invalid marks")
    cash=frozenset(i+1 for i in boundary(index,"M"))
    return Tape(index,o,c,tradable,split,orders,
      {rule:boundary(index,freq) for rule,freq in (("R1","M"),("R2","Q"),("R3","Y"))},
      cash,*event_maps,basis=="theory",observed)

def checked_inputs():
    previous=validate_source()
    review=ROOT/"results_stage5/portfolio_risk"
    current=json.loads((review/"manifest.json").read_text("utf-8"))
    from stage5.portfolio_base.inputs import digest
    for name,expected in current["output_sha256"].items():
        if digest(review/name)!=expected:
            raise ValueError(f"Protected 5.4.3 data differs: {name}")
    data=base_inputs()
    return {k:parse_tape(data,k) for k in ("economic","raw","theory")}, data.manifest, previous, current["output_sha256"]
