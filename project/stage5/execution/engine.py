"""Opening execution with finite migration schedules and the 5.1 share allocator."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from stage2.engine import rebalance
from stage5.capital.allocation import allocate, charges
from stage5.capital.ledger import Tape


@dataclass(frozen=True)
class Target:
    growth: float
    dividend: float
    signal: int = -1
    label: str = ""
    fraction: float = 1.

    @property
    def weights(self):
        return np.array([self.growth, self.dividend])


def configured_orders(market, frame):
    dates = pd.DatetimeIndex(market["date"])
    return {dates.get_loc(row.date): Target(row.target_growth,row.target_dividend,
             -1 if pd.isna(row.signal_date) else dates.get_indexer([row.signal_date])[0],row.reason)
            for row in frame.itertuples()}


def migration_weight(start, target, step, length):
    return start + (target-start)*step/length


def weights(units, price, cash):
    values = units*price
    return values/(cash+values.sum())


def costless_mark(value, units, cash):
    return value@units+cash


def run(tape, commands, *, capital=100_000., days=1, policy="replace", lot=None,
        fees=None, start=0, stop=None):
    """The persistent queue is updated only with information available at that opening."""
    from stage5.capital.config import BASE_FEES
    fees = fees or BASE_FEES
    stop = len(tape.dates) if stop is None else stop
    cash = float(capital)
    units = np.zeros(2,dtype=int if lot else float)
    rows, steps, orders = [], [], []
    current = queued = None
    current_id = -1
    for t in range(start,stop):
        p = tape.opens[t]
        dividend = units*tape.dividends[t]
        changed = units*tape.splits[t]
        if lot:
            if not np.allclose(changed,np.rint(changed),rtol=0,atol=1e-10):
                raise ValueError("Unexpected fractional corporate action")
            units = np.rint(changed).astype(int)
            cash += dividend.sum()
        else:
            units = changed + dividend/p
        target = commands.get(t)
        if target is not None:
            if target.signal>=t or not tape.tradable[t]:
                raise ValueError("Invalid signal or execution session")
            if current is not None and np.array_equal(target.weights,current[0].weights):
                if policy=="lock":
                    queued = None
            else:
                if current is not None and policy=="lock":
                    queued = target
                else:
                    queued = None
                    current = (target,0,weights(units,p,cash),t,tape.opens[t].copy(),current_id+1)
                    current_id += 1
        if current is None and queued is not None and tape.tradable[t]:
            current_id += 1
            current = (queued,0,weights(units,p,cash),t,tape.opens[t].copy(),current_id)
            queued = None
        event_fee = slippage = 0.
        if current is not None and tape.tradable[t]:
            active, nth, initial, first, p0, ident = current
            desired = migration_weight(initial,active.weights,nth+1,days)
            if active.fraction < 1:
                before = weights(units,p,cash)
                desired = before+active.fraction*(desired-before)
            new = allocate(units,p,cash,desired,fees,lot,"down")
            delta = new-units
            if not lot:
                delta[np.abs(delta*p)<1e-8]=0
                new = units+delta
            gross=np.abs(delta)*p
            comm,slip=charges(gross,fees)
            event_fee,slippage=float(comm.sum()),float(slip.sum())
            cash -= float(delta@p+event_fee+slippage)
            if cash < -1e-7:
                raise ValueError(f"Negative cash at {t}: {cash}")
            if abs(cash)<1e-8:
                cash=0.
            actual = weights(new,p,cash)
            absdiff = abs(desired-actual)
            error = (absdiff.sum()+abs(desired.sum()-actual.sum()))/2
            moves = np.flatnonzero(delta)
            adverse = (p[0]/p0[0])/(p[1]/p0[1])
            adverse = min(0.,adverse-1 if active.growth>active.dividend else 1/adverse-1)
            steps.append(dict(session=t,date=tape.dates[t],migration=ident,first_session=first,signal_session=active.signal,
                              label=active.label,step=nth+1,target_growth=desired[0],target_dividend=desired[1],
                              actual_growth=actual[0],actual_dividend=actual[1],cash=cash,path_error=error,
                              order_count=len(moves),zero_trade=not len(moves),commission=event_fee,slippage=slippage,
                              adverse_relative=adverse,scheduled_complete=nth+1==days,terminal_error=error if nth+1==days else np.nan))
            for leg in moves:
                orders.append(dict(session=t,date=tape.dates[t],migration=ident,step=nth+1,leg=leg,
                                   shares=delta[leg],notional=gross[leg],commission=comm[leg],slippage=slip[leg]))
            units=new
            current=None if nth+1==days else (active,nth+1,initial,first,p0,ident)
        value = costless_mark(tape.closes[t],units,cash)
        share_weight=weights(units,tape.closes[t],cash)
        rows.append((t,tape.dates[t],value,share_weight[0],share_weight[1],cash,event_fee,slippage,units[0],units[1]))
    return (pd.DataFrame(rows,columns=["session","date","nav","growth","dividend","cash","commission","slippage",
                                        "growth_shares","dividend_shares"]),
            pd.DataFrame(steps),pd.DataFrame(orders))


def fast_nav(tape, commands, start, stop, capital=100_000., cost=.0005):
    """Event-segment fractional path on already corporate-action-adjusted prices."""
    daily=np.empty(stop-start)
    old=np.zeros(2)
    cash=float(capital)
    left=start
    fees=0.
    first_trade=None
    selected=sorted((pos,target) for pos,target in commands.items() if start<=pos<stop)
    for pos,target in selected:
        if target.signal>=pos or not tape.tradable[pos]:
            raise ValueError("Invalid fractional command")
        daily[left-start:pos-start]=tape.closes[left:pos]@old+cash
        new, changes, cash, fee=rebalance(tape.opens[pos]*old,cash,target.weights,cost)
        old=new/tape.opens[pos]
        if np.abs(changes).sum()>1e-8 and first_trade is None:
            first_trade=pos
        if pos==start:
            fees=float(fee)
        left=pos
    daily[left-start:]=tape.closes[left:stop]@old+cash
    return daily, first_trade, fees
