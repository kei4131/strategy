"""Cash-accrual ledger reusing the 5.1 allocator and 5.3 target migration."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from stage5.capital.allocation import allocate, charges, fee_segments, lattices, legal_delta
from stage5.capital.config import BASE_FEES
from stage5.execution.engine import migration_weight, weights


def weight_error(actual, target):
    delta = actual - target
    return (np.abs(delta).sum(axis=-1) + np.abs(delta.sum(axis=-1))) / 2


def cash_target_allocator(held, prices, cash, target, fees, lot):
    """Extend 5.1's affine fee intervals to a nonzero desired cash weight."""
    if prices[1] > prices[0]:
        return cash_target_allocator(held[::-1], prices[::-1], cash, target[::-1], fees, lot)[::-1]
    nav = cash + held @ prices
    eps = 1e-8
    first = np.unique(np.concatenate([
        np.arange(residue + lot * int(np.ceil((low - residue) / lot)), high + 1, lot)
        for residue, low, high in lattices(held[0], lot, int(nav/prices[0] + eps))
    ]))
    x = first * prices[0]
    net_first = nav - sum(charges(abs(first-held[0])*prices[0], fees))
    invested_target = target.sum()
    best = None
    for lo, hi, offset, slope in fee_segments(held[1], prices[1], fees):
        net = net_first - offset
        limit = (net-x)/(prices[1]+slope)
        crossings = [net*target[1]/(prices[1]+target[1]*slope),
                     (net*invested_target-x)/(prices[1]+invested_target*slope)]
        if target[0]*slope:
            crossings.append((net*target[0]-x)/(target[0]*slope))
        for residue, start, stop in lattices(held[1], lot, int(nav/prices[1] + eps)):
            left = residue + lot*np.ceil((max(lo,start)-residue-eps)/lot)
            right = residue + lot*np.floor((np.minimum(limit,min(hi,stop))-residue+eps)/lot)
            if not (right >= left).any():
                continue
            probes = [np.full_like(right,left), right]
            for cross in crossings:
                below = residue + lot*np.floor((cross-residue)/lot)
                probes.extend((np.clip(below,left,right), np.clip(below+lot,left,right)))
            for second in probes:
                wealth = net-slope*second
                residual = wealth-x-prices[1]*second
                ok = (right>=left) & (wealth>0) & (residual>=-eps)
                if not ok.any():
                    continue
                w = wealth[ok]
                after = np.column_stack((x[ok]/w, prices[1]*second[ok]/w))
                error = np.round(weight_error(after,target),12)
                remaining = np.round(np.maximum(0,residual[ok]),8)
                cost = np.round(nav-w,8)
                a,b = first[ok],second[ok].astype(int)
                k = np.lexsort((b,a,cost,remaining,error))[0]
                item = (error[k],remaining[k],cost[k],a[k],b[k])
                if best is None or item < best:
                    best = item
    result = held.copy() if best is None else np.asarray(best[-2:],dtype=int)
    assert all(legal_delta(a,b,lot) for a,b in zip(held,result))
    return result


def shares_for(held, prices, cash, target, fees, lot, rounding):
    if lot and rounding == "min_error" and target.sum() < 1-1e-12:
        return cash_target_allocator(held,prices,cash,target,fees,lot)
    return allocate(held,prices,cash,target,fees,lot,rounding)


@dataclass
class Ledger:
    start: int
    nav: np.ndarray
    cash: np.ndarray
    shares: np.ndarray
    commission: np.ndarray
    slippage: np.ndarray
    interest: np.ndarray
    steps: list

    def asset_weights(self, tape):
        return self.shares * tape.closes[self.start:self.start+len(self.nav)] / self.nav[:,None]

    def frame(self, tape):
        s = slice(self.start,self.start+len(self.nav))
        asset = self.asset_weights(tape)
        return pd.DataFrame(dict(date=tape.dates[s],nav=self.nav,cash=self.cash,growth=asset[:,0],
            dividend=asset[:,1],growth_shares=self.shares[:,0],dividend_shares=self.shares[:,1],
            commission=self.commission,slippage=self.slippage,interest=self.interest))


def simulate(tape, commands, *, start=0, stop=None, capital=100_000, opening_state=None,
             annual_cash=0., lot=None, rounding="down", fees=BASE_FEES, duration=1, policy="replace"):
    stop = len(tape.dates) if stop is None else stop
    n = stop-start
    if n<=0 or capital<=0 or annual_cash<0 or duration<1:
        raise ValueError("Invalid ledger bounds or parameter")
    shares0,cash = (np.zeros(2),float(capital)) if opening_state is None else opening_state
    units = np.asarray(shares0,dtype=int if lot else float).copy()
    dates = sorted({start,stop,*[j for j in commands if start<=j<stop],
                    *[int(j) for j in tape.actions if start<=j<stop]})
    active, queued = None, None
    rate = np.expm1(np.log1p(annual_cash)/252)
    factors = np.exp(np.log1p(rate)*np.arange(n+1))
    nav, balances, commissions, slips, interest = np.zeros((5,n))
    holdings = np.zeros((n,2),dtype=units.dtype)
    steps = []
    t, boundary = start, 0
    while t<stop:
        at_event = t==dates[boundary]
        if at_event:
            boundary += 1
        if not at_event and active is None and queued is None:
            a,b = t-start,dates[boundary]-start
            balances[a:b] = cash*factors[1:b-a+1]
            if rate:
                interest[a:b] = cash*rate*factors[:b-a]
            holdings[a:b] = units
            nav[a:b] = balances[a:b] + tape.closes[t:dates[boundary]]@units
            cash = balances[b-1]
            t = dates[boundary]
            continue
        i = t-start
        prices = tape.opens[t]
        if i or opening_state is not None:
            interest[i] = cash*rate
            cash += interest[i]
        if at_event:
            dividend = units@tape.dividends[t]
            changed = units*tape.splits[t]
            if lot:
                np.testing.assert_allclose(changed,np.rint(changed),rtol=0,atol=1e-10)
                units = np.rint(changed).astype(int)
                cash += dividend
            else:
                units = changed + (units*tape.dividends[t])/prices
        command = commands.get(t)
        if command is not None:
            if command.signal>=t or not tape.tradable[t]:
                raise ValueError("The command was not executable at the opening")
            if active is not None and np.array_equal(command.weights,active[1].weights):
                if policy=="lock":
                    queued = None
            elif active is not None and policy=="lock":
                queued = (t,command)
            else:
                active = (t,command,0,weights(units,prices,cash),t)
                queued = None
        if active is None and queued and tape.tradable[t]:
            requested,target = queued
            active = (requested,target,0,weights(units,prices,cash),t)
            queued = None
        if active and tape.tradable[t]:
            requested,target,nth,initial,activated = active
            desired = migration_weight(initial,target.weights,nth+1,duration)
            if target.fraction<1:
                before = weights(units,prices,cash)
                desired = before+target.fraction*(desired-before)
            pre_nav = cash + units@prices
            new = shares_for(units,prices,cash,desired,fees,lot,rounding)
            delta = new-units
            if not lot:
                delta[np.abs(delta*prices)<1e-8] = 0.
                new = units+delta
            gross = abs(delta)*prices
            comm,slip = charges(gross,fees)
            commissions[i],slips[i] = comm.sum(),slip.sum()
            cash -= delta@prices + commissions[i]+slips[i]
            if cash < -1e-7:
                raise ValueError(f"Negative cash on {tape.dates[t]}")
            if abs(cash)<1e-8:
                cash = 0.
            actual = weights(new,prices,cash)
            wanted = desired*pre_nav > new*prices + 1e-8
            blocked = (wanted & (delta<=0) &
                (cash + 1e-8 < lot*prices + sum(charges(lot*prices,fees)))) if lot else np.zeros(2,dtype=bool)
            steps.append(dict(session=t,requested=requested,activated=activated,signal=target.signal,
                step=nth+1,complete=nth+1==duration,legs=int(np.count_nonzero(delta)),
                commission=commissions[i],slippage=slips[i],target_g=desired[0],target_d=desired[1],
                actual_g=actual[0],actual_d=actual[1],cash=cash,growth_shares=new[0],dividend_shares=new[1],
                buy_g=max(0,delta[0]),buy_d=max(0,delta[1]),error=weight_error(actual,desired),
                cash_weight=1-actual.sum(),blocked_legs=int(blocked.sum()),label=target.label))
            units = new
            active = None if nth+1==duration else (requested,target,nth+1,initial,activated)
        holdings[i],balances[i] = units,cash
        nav[i] = cash+tape.closes[t]@units
        t += 1
    return Ledger(start,nav,balances,holdings,commissions,slips,interest,steps)
