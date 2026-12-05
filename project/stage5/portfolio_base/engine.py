"""Idealized unit ledgers, raw corporate actions and portfolio aggregation."""
from dataclasses import dataclass, replace
from datetime import datetime, time

import numpy as np
import pandas as pd

from src.config import EXECUTION
from stage2.engine import simulate
from stage5.portfolio_contract.ledger import Account, SHANGHAI, ZERO, amount
from stage5.portfolio_contract.schema import engine_input

CAPITAL=100_000.
VALUES=("growth","dividend","bond","waiting","ordinary","locked","receivable","liabilities")
COST=("commission","slippage")
ACTIVE=("growth","dividend","bond","waiting","ordinary","locked","receivable")
ALLOCATIONS={letter:(i/8,.5-i/8,.5) for i,letter in enumerate("ABCDE")}
MODULES=("rotation","static_red","bond")
COSTED=(3.,2.)
FREE=(0.,0.)

@dataclass(frozen=True)
class BoundEntitlement:
    owner: object
    asset: str
    event_id: str
    entitlement: object

class ActionAccount(Account):
    """New adapter retains original 5.4.1-B code and checks event ownership."""
    def snapshot_entitlement(self,event,as_of):
        snap=super().snapshot_entitlement(event,as_of)
        return BoundEntitlement(self,event.asset,event.event_id,snap)

    def accrue_dividend(self,event,entitlement,as_of):
        if (not isinstance(entitlement,BoundEntitlement) or entitlement.owner is not self
                or entitlement.asset!=event.asset or entitlement.event_id!=event.event_id):
            raise ValueError("The snapshot belongs to a different account, asset or event")
        super().accrue_dividend(event,entitlement.entitlement,as_of)

def check_weight_reconciliation(nav,**weights):
    expects=set(VALUES)
    if weights.keys()!=expects:
        raise ValueError("Complete joint weights required")
    components=np.stack([np.asarray(weights[k],dtype=float) for k in VALUES])
    if not np.isfinite(components).all() or (components < -1e-10).any():
        raise ValueError("Invalid joint weights")
    required=np.where(np.asarray(nav)>0,1.,0.)
    if not np.allclose(components[:-1].sum(axis=0)-components[-1],required,atol=1e-9,rtol=0):
        raise ValueError("Securities, cash, receivables and liabilities do not reconcile")

@dataclass(frozen=True)
class Sleeve:
    daily: pd.DataFrame
    trades: pd.DataFrame
    events: pd.DataFrame

def empty_sleeve_frame(dates):
    return pd.DataFrame(0.,index=pd.DatetimeIndex(dates,name="date"),columns=["nav",*VALUES,*COST])

def multiply(sleeve,weight):
    frame=sleeve.daily.copy()
    for key in ("nav",*VALUES,*COST,"shares","last_unit_price"):
        if key in frame and key!="last_unit_price":
            frame[key] *= weight
    if weight==0:
        return Sleeve(frame,sleeve.trades.iloc[:0],sleeve.events.iloc[:0])
    trade=sleeve.trades.copy()
    for name in ("quantity","commission","slippage","notional"):
        if name in trade:
            trade[name] *= weight
    events=sleeve.events.copy()
    for name in ("shares","cash_value"):
        if name in events:
            events[name] *= weight
    return Sleeve(frame,trade,events)

def instant(day,hour,minute=0):
    return datetime.combine(pd.Timestamp(day).date(),time(hour,minute),SHANGHAI)

def _record_trade(day,asset,label,when,price,quantity,fees,signal=pd.NaT,target=np.nan):
    gross=abs(quantity)*price
    return dict(date=pd.Timestamp(day),signal_date=signal,reason=label,clock=when,asset=asset,
        unit_price=price,quantity=quantity,notional=gross,commission=gross*fees[0]/1e4,
        slippage=gross*fees[1]/1e4,target_weight=target)

def static_shares(prices,asset,events,splits,*,start,fees=COSTED):
    engine_input("share_ledger","raw_plus_events",add_cash_distribution=True)
    dates=prices.index
    start=pd.Timestamp(start)
    if not bool(prices.loc[start,"tradable"]):
        raise ValueError("Static ledger requires a real opening price")
    key="dividend" if asset=="512890" else "bond"
    account=ActionAccount("static-"+asset,available_cash=CAPITAL)
    out=empty_sleeve_frame(dates)
    out["shares"]=0.
    out["last_unit_price"]=prices.valuation
    records={}
    trade=[]
    journal=[]
    opened=[instant(day,9,30) for day in dates]
    groups={k:{} for k in ("record","ex","pay")}
    for event,proof,url in events:
        item=(event,proof,url)
        if event.record_date<start.date() or event.ex_date>dates[-1].date():
            continue
        for k in groups:
            day=pd.Timestamp(getattr(event,k+"_date"))
            if day not in dates and day<=dates[-1]:
                raise ValueError(f"Event outside observed valuation axis: {event.event_id} {k}")
            groups[k].setdefault(day,[]).append(item)

    def log(day,label,event,proof,url,shares,value,release=None):
        journal.append(dict(date=day,stage=label,asset=asset,event_id=event.event_id,
           shares=float(shares),cash_value=float(value),verification=proof,source=url,
           modeled_release=release.isoformat() if release else None))

    for day,row in prices.iterrows():
        if not np.isfinite(row.valuation):
            raise ValueError(f"Missing static valuation for {asset} on {day.date()}")
        morning=instant(day,9,30)
        for e,proof,url in groups["ex"].get(day,()):
            entitled=records[e.event_id]
            account.accrue_dividend(e,entitled,morning)
            log(day,"receivable",e,proof,url,entitled.entitlement.old_shares,account.receivable[e.event_id])
        split=amount(splits.get(day,1))
        if split!=1:
            if split<=0:
                raise ValueError("Invalid split")
            account.positions[asset]=account.positions.get(asset,ZERO)*split
            journal.append(dict(date=day,stage="split",asset=asset,event_id=f"{asset}-{day.date()}-split",
                shares=float(account.positions[asset]),cash_value=0.,
                verification="frozen_corporate_action",shares_per_prior=float(split)))
        releases=[(event_id,locked) for event_id,locked in account.locked.items()
                  if locked.released_at is not None and locked.released_at<=morning]
        account.release_spendable(morning)
        for event_id,locked in releases:
            journal.append(dict(date=day,stage="available",asset=asset,event_id=event_id,
                   cash_value=float(locked.value),modeled_release=locked.released_at.isoformat()))
        if day==start:
            price=amount(row.raw_open)
            rate=amount((fees[0]+fees[1])/1e4)
            shares=account.available_cash/(price*(1+rate))
            trade.append(_record_trade(day,asset,"static_initial","open",float(price),float(shares),fees))
            account.buy(asset,shares,price,shares*price*rate)
            if abs(account.available_cash)<amount("0.00000001"):
                account.available_cash=ZERO
            for k in COST:
                out.loc[day,k]=trade[-1][k]
        afternoon=instant(day,15)
        for e,proof,url in groups["record"].get(day,()):
            records[e.event_id]=account.snapshot_entitlement(e,afternoon)
            snap=records[e.event_id].entitlement
            log(day,"record_close",e,proof,url,snap.old_shares,ZERO)
        for e,proof,url in groups["pay"].get(day,()):
            credit=instant(day,23,59)
            account.settle_dividend(e,credit,opened)
            locked=account.locked[e.event_id]
            log(day,"credited_locked",e,proof,url,records[e.event_id].entitlement.old_shares,locked.value,locked.released_at)
        held=account.positions.get(asset,ZERO)
        out.loc[day,list((key,"ordinary","locked","receivable","shares"))]=[
            float(held*amount(row.valuation)),float(account.available_cash),
            float(sum((item.value for item in account.locked.values()),ZERO)),
            float(sum(account.receivable.values(),ZERO)),float(held)]
    out["nav"]=out[list(ACTIVE)].sum(axis=1)
    return Sleeve(out,pd.DataFrame(trade),pd.DataFrame(journal))

def reinvest_economics(prices, asset, events, splits, *, start, fees=COSTED):
    """Ex-date close reinvestment as an economic series, not a cash settlement."""
    engine_input("etf_module","raw_plus_events",add_cash_distribution=True)
    date=pd.Timestamp(start)
    if not bool(prices.loc[date,"tradable"]):
        raise ValueError("Economic entry needs a true opening")
    key="dividend" if asset=="512890" else "bond"
    out=empty_sleeve_frame(prices.index)
    out["ordinary"]=CAPITAL
    price=prices.loc[date,"raw_open"]
    units=CAPITAL/price/(1+sum(fees)/1e4)
    trade=_record_trade(date,asset,"economic_initial","open",price,units,fees)
    payouts={pd.Timestamp(event.ex_date):float(event.per_old_share) for event,*_ in events
             if pd.Timestamp(event.record_date)>=date}
    journal=[]
    for day,row in prices.loc[date:].iterrows():
        cash=units*payouts.get(day,0.)
        units*=splits.get(day,1.)
        if cash:
            if not row.tradable:
                raise ValueError("Hypothetical reinvestment needs an ex-date close")
            units+=cash/row.raw_close
            journal.append(dict(date=day,asset=asset,stage="economic_ex_close_reinvestment",cash_value=cash))
        out.loc[day,[key,"ordinary"]]=units*row.valuation,0.
    for k in COST:
        out.loc[date,k]=trade[k]
    out["nav"]=out[list(ACTIVE)].sum(axis=1)
    return Sleeve(out,pd.DataFrame([trade]),pd.DataFrame(journal))

def rotation(market,orders,*,fees=COSTED,close_only=False,capital=CAPITAL):
    if not close_only:
        engine_input("etf_module","frozen_strategy")
    dates=pd.DatetimeIndex(market.date)
    result=empty_sleeve_frame(dates)
    if capital==0:
        return Sleeve(result,pd.DataFrame(),pd.DataFrame())
    conf=replace(EXECUTION,commission_bps=fees[0],slippage_bps=fees[1],initial_capital=capital)
    daily,executions=simulate(market,orders,conf)
    result["nav"]=daily.nav.to_numpy()
    for k,src in (("growth","growth_weight"),("dividend","dividend_weight")):
        result[k]=(daily.nav*daily[src]).to_numpy()
    first=executions.date.min()
    waiting=(daily.date.lt(first) if pd.notna(first) else pd.Series(True,index=daily.index))
    result["waiting"]=(daily.nav*daily.cash_weight*waiting).to_numpy()
    result["ordinary"]=(daily.nav*daily.cash_weight*~waiting).to_numpy()
    ratio=fees[0]/sum(fees) if sum(fees) else 0.
    result["commission"]=daily.cost.to_numpy()*ratio
    result["slippage"]=daily.cost.to_numpy()*(1-ratio)
    check_weight_reconciliation(result.nav,**{k:result[k]/result.nav for k in VALUES})
    journal=[]
    market_index=market.set_index("date")
    for row in executions.itertuples():
        for i,(k,security) in enumerate((("growth","399606" if close_only else "159915"),
                                          ("dividend","H20269" if close_only else "512890"))):
            price=market_index.at[row.date,k+"_open"]
            change=getattr(row,k+"_change")
            if abs(change)>1e-8:
                weight=row.target_growth if i==0 else row.target_dividend
                journal.append(_record_trade(row.date,security,row.reason,"close" if close_only else "open",
                   price,change/price,fees,row.signal_date,weight))
    trades=pd.DataFrame(journal)
    if not trades.empty and not np.isclose(trades[list(COST)].sum().sum(),daily.cost.sum(),atol=1e-7,rtol=0):
        raise AssertionError("Trade fees do not reconcile with the rotation ledger")
    return Sleeve(result,trades,pd.DataFrame())

def theory_static(close,asset,key):
    out=empty_sleeve_frame(close.index)
    units=CAPITAL/close.iloc[0]
    out[key]=out["nav"]=units*close
    trade=_record_trade(close.index[0],asset,"theoretical_initial","close",close.iloc[0],units,FREE)
    return Sleeve(out,pd.DataFrame([trade]),pd.DataFrame())

def mix(sleeves,allocation,*,scenario,plan):
    if len(sleeves)!=3 or min(allocation)<0 or not np.isclose(sum(allocation),1.):
        raise ValueError("Invalid outer portfolio")
    data=[]
    trades=[]
    events=[]
    total=None
    for name,sleeve,w in zip(MODULES,sleeves,allocation,strict=True):
        live=multiply(sleeve,w)
        f=live.daily
        if total is not None and not f.index.equals(total.index):
            raise ValueError("All modules need the same valuation dates")
        parts=f[["nav",*VALUES,*COST]].copy()
        weights={k:np.divide(f[k],f.nav,out=np.zeros(len(f)),where=f.nav.ne(0)) for k in VALUES}
        check_weight_reconciliation(f.nav,**weights)
        np.testing.assert_allclose(f[list(ACTIVE)].sum(axis=1)-f.liabilities,f.nav,atol=1e-7,rtol=1e-12)
        total=parts if total is None else total+parts
        f=f.assign(nominal_weight=w,group=plan,scenario=scenario,module=name,
                   pnl=f.nav.diff().fillna(f.nav.iloc[0]-CAPITAL*w),capital=CAPITAL*w)
        data.append(f)
        if not live.trades.empty:
            trades.append(live.trades.assign(module=name,scenario=scenario,group=plan))
        if not live.events.empty:
            events.append(live.events.assign(module=name,scenario=scenario,group=plan))
    for k in VALUES:
        total[k+"_weight"]=total[k]/total.nav
    total["equity_weight"]=total.growth_weight+total.dividend_weight
    total["cash_weight"]=total.waiting_weight+total.ordinary_weight+total.locked_weight
    weights={k:total[k+"_weight"] for k in VALUES}
    check_weight_reconciliation(total.nav,**weights)
    modules=pd.concat([x.assign(actual_weight=x.nav/total.nav) for x in data])
    by_day=modules.groupby(level=0).pnl.sum()
    np.testing.assert_allclose(by_day,total.nav.diff().fillna(total.nav.iloc[0]-CAPITAL),atol=1e-7,rtol=1e-12)
    return (total.assign(scenario=scenario,group=plan),modules,
            pd.concat(trades,ignore_index=True) if trades else pd.DataFrame(),
            pd.concat(events,ignore_index=True) if events else pd.DataFrame())
