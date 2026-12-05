"""Read the approved archive and reconstruct ledger P&L at the original execution clock."""
from dataclasses import dataclass
from hashlib import sha256
import json

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.capital.market import load_research_market
from stage5.portfolio_base.engine import CAPITAL
from stage5.portfolio_base.inputs import A, equity_splits

SOURCE=ROOT/"results_stage5/portfolio_base"
SCOPES=("etf_main","theory_main","same_period_511010","same_period_511520")
SEC=("growth","dividend","bond")
MODULE=("rotation","static_red","bond")
COST=("commission","slippage")
PARTS=("growth","dividend","bond","cash","cost","corporate_bond","corporate_equity","residual")
PAYOUTS=A/"market"
BOND_CODES={"etf_main":"511010","same_period_511010":"511010","same_period_511520":"511520"}
REVIEW="cc2ce75e9e3906c81d414b0ec2b3f313260cd069"

def digest(file):
    return sha256(file.read_bytes()).hexdigest()

def validate_source():
    manifest=json.loads((SOURCE/"manifest.json").read_text("utf-8"))
    for name,old in manifest["output_sha256"].items():
        if digest(SOURCE/name)!=old:
            raise ValueError(f"Protected output changed: {name}")
    return manifest["output_sha256"]

def frame(name,where=SOURCE,dates=("date",)):
    return pd.read_csv(where/name,parse_dates=list(dates) if dates else None,
                       dtype={"asset":"str"} if name in {"trades_and_costs.csv","corporate_action_journal.csv"} else None)

def scoped(table,scope,group=None):
    table=table[table.scenario.eq(scope)]
    if group is not None:
        table=table[table.group.eq(group)]
    return table.set_index("date").sort_index()

@dataclass(frozen=True)
class Archive:
    daily: pd.DataFrame
    modules: pd.DataFrame
    trades: pd.DataFrame
    journal: pd.DataFrame
    calendar: pd.DataFrame
    schedule: pd.DataFrame
    performance: pd.DataFrame
    ideal: pd.DataFrame
    protected: dict

def load():
    protected=validate_source()
    _,ideal,_,_=load_research_market()
    return Archive(pd.concat([frame("etf_daily.csv.gz"),frame("theory_daily.csv.gz")],ignore_index=True),
       frame("module_ledger.csv.gz"),frame("trades_and_costs.csv"),frame("corporate_action_journal.csv"),
       frame("calendar_and_marks.csv.gz"),frame("execution_plan.csv"),frame("performance.csv",dates=()),
       ideal.set_index("date"),protected)

def quote_path(calendar,adjusted,scope,module,security):
    if scope=="theory_main":
        quote=calendar[security+"_total"]
        return quote,quote,pd.Series(1.,index=quote.index)
    if module=="rotation":
        close=adjusted.loc[calendar.index,security+"_close"]
        raw_open=adjusted.loc[calendar.index,security+"_open"]
        open_price=raw_open.where(calendar[security+"_tradable"].eq(True),close)
        return open_price,close,pd.Series(1.,index=close.index)
    close=calendar[security+"_valuation"]
    open_price=calendar[security+"_raw_open"].fillna(close)
    factors=pd.Series(equity_splits("512890"),dtype=float).reindex(calendar.index,fill_value=1.) if security=="dividend" else pd.Series(1.,index=close.index)
    return open_price,close,factors

def map_asset(scope,module,security):
    if scope=="theory_main":
        return {"growth":"399606","dividend":"H20269","bond":"CB_GOV_3_5_WEALTH"}[security]
    return {"growth":"159915","dividend":"512890","bond":BOND_CODES[scope]}[security]

def stock_pnl(opening,close,ratio,executed,*,close_execution):
    """Prior units earn through the execution price; new units earn only afterwards."""
    if not (opening.index.equals(close.index) and close.index.equals(ratio.index) and close.index.equals(executed.index)):
        raise ValueError("P&L arrays have different calendars")
    if opening.isna().any() or close.isna().any() or (ratio<=0).any():
        raise ValueError("Missing valued prices or invalid split")
    q=0.
    last=float(close.iloc[0])
    overnight=[]
    intraday=[]
    marked=[]
    previous=[]
    after_open=[]
    for op,cl,s,dq in zip(opening,close,ratio,executed,strict=True):
        previous.append(q*last)
        old=q*s
        if close_execution:
            gap=old*cl-q*last
            day=0.
        else:
            gap=old*op-q*last
            day=(old+dq)*(cl-op)
        q=old+dq
        after_open.append(0. if close_execution else q*op)
        overnight.append(gap)
        intraday.append(day)
        marked.append(q*cl)
        last=cl
    return pd.DataFrame({"old":overnight,"new":intraday,"marked":marked,
                         "prior_value":previous,"after_open":after_open},index=close.index)

def load_dividend_by_day(code,dates):
    rp=frame(f"{code}_cash_actions.csv",PAYOUTS)
    old=rp.set_index("date").dividend_per_old_share.reindex(dates,fill_value=0.)
    return old

def totals(categorized):
    # Both modules may own the same dividend ETF, but only their economic values are added.
    return categorized.groupby("component",sort=False).pnl.sum().reindex(PARTS,fill_value=0.)

def grouped_chunks(wide):
    z=wide.groupby(level=0,sort=False).sum()
    return z.reindex(columns=PARTS,fill_value=0.)

def reconcile(archive,scope,group):
    calendar=scoped(archive.calendar,scope)
    daily=scoped(archive.daily,scope,group)
    books=scoped(archive.modules,scope,group)
    executions=scoped(archive.trades,scope,group)
    events=scoped(archive.journal,scope,group)
    days=daily.index
    check=[]
    transitions=[]
    value_columns={"rotation":("growth","dividend"),"static_red":("dividend",),"bond":("bond",)}
    old_pieces=[]
    new_pieces=[]
    prior_equity=pd.DataFrame(0.,index=days,columns=["growth","dividend"])
    open_equity=prior_equity.copy()
    for module in MODULE:
        old=pd.DataFrame(0.,index=days,columns=PARTS)
        new=old.copy()
        book=books[books.module.eq(module)]
        trades=executions[executions.module.eq(module)]
        for security in value_columns[module]:
            asset=map_asset(scope,module,security)
            quantity=trades.loc[trades.asset.eq(asset),"quantity"].groupby(level=0).sum().reindex(days,fill_value=0.)
            op,cl,s=quote_path(calendar,archive.ideal,scope,module,security)
            if scope!="theory_main":
                np.testing.assert_allclose(quantity[~calendar[security+"_tradable"].eq(True)],0)
            p=stock_pnl(op,cl,s,quantity,close_execution=scope=="theory_main")
            old[security]=p.old
            new[security]=p.new
            if security in prior_equity:
                prior_equity[security]+=p.prior_value
                open_equity[security]+=p.after_open
            np.testing.assert_allclose(p.marked,book[security],rtol=0,atol=2e-7)
            check.append((scope,group,module,security,float(abs(p.marked-book[security]).max())))
        costs=trades[list(COST)].sum(axis=1).groupby(level=0).sum().reindex(days,fill_value=0.)
        new["cost"]=-costs
        np.testing.assert_allclose(costs,book.commission+book.slippage,rtol=0,atol=2e-8)
        dividends=events.loc[events.module.eq(module)&events.stage.eq("receivable"),"cash_value"].groupby(level=0).sum()
        field="corporate_bond" if module=="bond" else "corporate_equity"
        old[field]=dividends.reindex(days,fill_value=0.)
        # Payout and release only reclassify receivable/cash; the cash rate is zero.
        new["residual"]=book.pnl-old.sum(axis=1)-new.sum(axis=1)
        old_pieces.append(old)
        new_pieces.append(new)
        transitions.append(pd.concat({"old":old,"new":new},names=["clock"]).assign(module=module))
    legs=pd.concat(transitions)
    old=grouped_chunks(pd.concat(old_pieces))
    new=grouped_chunks(pd.concat(new_pieces))
    prior=daily.nav.shift(1,fill_value=CAPITAL)
    matrix=books.pivot(columns="module",values="pnl")[list(MODULE)]
    module_c=matrix.div(prior,axis=0)
    r=daily.daily_return
    np.testing.assert_allclose((old+new).sum(axis=1)/prior,r,rtol=0,atol=1e-12)
    np.testing.assert_allclose(module_c.sum(axis=1),r,rtol=0,atol=1e-12)
    return dict(nav=daily.nav,r=r,prior=prior,old=old,new=new,legs=legs,
          prior_equity=prior_equity,open_equity=open_equity,
          engine_residual=float(abs(old.residual+new.residual).max()),
          bottom=(old+new).div(prior,axis=0),module=module_c,
          marks=pd.DataFrame(check,columns=["scope","group","module","security","max_abs_value_error"]),
          exposures=daily[[s+"_weight" for s in SEC]+["cash_weight","equity_weight","waiting_weight","receivable_weight"]],
          weights=books.pivot(columns="module",values="actual_weight")[list(MODULE)])

def asset_returns(archive,scope):
    cal=scoped(archive.calendar,scope)
    dates=cal.index
    if scope=="theory_main":
        raw=cal[[s+"_total" for s in SEC]].set_axis(SEC,axis=1)
        availability=pd.DataFrame(True,index=dates,columns=SEC)
    else:
        raw=archive.ideal.loc[dates,["growth_close","dividend_close"]].set_axis(["growth","dividend"],axis=1).copy()
        raw["bond"]=cal.bond_valuation
        availability=cal[[s+"_tradable" for s in SEC]].set_axis(SEC,axis=1).eq(True)
    bond_events=load_dividend_by_day(BOND_CODES[scope],dates) if scope!="theory_main" else raw.bond*0.
    carry=raw.pct_change(fill_method=None)
    carry["bond"]=carry.bond+bond_events/raw.bond.shift()
    observe=carry.where(availability&availability.shift(fill_value=False))
    good_dates=availability.all(axis=1)
    sampled=(1+carry.fillna(0.)).cumprod().loc[good_dates].pct_change(fill_method=None)
    interval=pd.Series(np.flatnonzero(good_dates),index=dates[good_dates]).diff()
    return dict(strict=observe,carry=carry,endpoint=sampled,endpoint_sessions=interval)

def module_returns(archive,scope):
    a=scoped(archive.modules,scope,"A")
    e=scoped(archive.modules,scope,"E")
    level=pd.DataFrame({n:(e if n=="rotation" else a).loc[lambda x:x.module.eq(n),"nav"] for n in MODULE})
    return level.pct_change(fill_method=None)
