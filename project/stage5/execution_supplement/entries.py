"""Monthly restart cohorts and cash-interest experiments."""

from dataclasses import dataclass
from itertools import product

import numpy as np
import pandas as pd

from stage5.capital.config import Fees
from stage5.execution.engine import Target
from stage5.execution.history import ENTRY_HORIZONS, stats
from .ledger import simulate, weight_error

CAPITALS = (1000,1500,3000,5000,10000,100000)
RATES = (0.,.01,.02,.03)
METHODS = ("down","min_error")
SCHEMES = "ABCDEF"


@dataclass(frozen=True)
class Setup:
    capital: int
    minimum: int
    method: str
    commission_bp: int = 3
    cash_rate: float = 0.

    @property
    def fees(self):
        return Fees(self.minimum,self.commission_bp,2)

    @property
    def lot(self):
        return None if self.method=="ideal" else 100

    def args(self):
        return dict(capital=self.capital,fees=self.fees,lot=self.lot,rounding=self.method,annual_cash=self.cash_rate)

    def columns(self):
        return dict(capital=self.capital,minimum=self.minimum,method=self.method,
                    commission_bp=self.commission_bp,cash_rate=self.cash_rate)


def origins(tape):
    opened = pd.Series(np.flatnonzero(tape.tradable),index=tape.dates[tape.tradable])
    first = [set(opened.groupby(opened.index.to_period(period)).first()) for period in ("M","Q","Y")]
    return [(n,n in first[1],n in first[2]) for n in sorted(first[0])]


def entry_targets(tape, plans, historic, start):
    follow = {i: v for i,v in plans.items() if i>=start}
    last = [i for i in plans if i<start]
    copied = historic[start-1] if start else np.zeros(2)
    previous = plans[max(last)].weights if last else np.zeros(2)
    variant = dict(zip(SCHEMES, (None,copied,previous,(.5,.5),(1.,0.),(0.,1.))))
    if start in follow:
        return {s:follow for s in SCHEMES}
    return {s:({start:Target(*weight,signal=start-1,label="entry_"+s),**follow}
               if weight is not None and sum(weight)>0 else follow) for s,weight in variant.items()}


def horizon_rows(tape, setup, start, ledger, ideal_nav, waiting, initial_expected):
    first_hold = np.flatnonzero(ledger.shares.sum(axis=1)>0)
    first = first_hold[0] if len(first_hold) else len(ledger.nav)
    initial = ledger.steps[0] if ledger.steps and ledger.steps[0]["session"]==start else None
    first_requested = ledger.steps[0]["session"]-start if ledger.steps else len(ledger.nav)
    flags = dict(initial_build=initial is not None and initial["legs"]>0,
                 initial_attempt=initial is not None,initial_target_exists=initial_expected,
                 initial_growth_shares=initial["growth_shares"] if initial else 0.,
                 initial_dividend_shares=initial["dividend_shares"] if initial else 0.,
                 initial_error=initial["error"] if initial else np.nan,
                 initial_utilization=1-initial["cash_weight"] if initial else 0.,
                 initial_zero=initial is not None and not initial["legs"],
                 initial_blocked_legs=initial["blocked_legs"] if initial else 0,
                 initial_status=("no_target" if initial is None else "invested" if initial["legs"] else
                                 "insufficient_cash_for_lot" if initial["blocked_legs"] else "rounds_to_no_order"))
    for h in ENTRY_HORIZONS:
        n = min(h,len(ledger.nav))
        v = ledger.nav[:n]
        complete = n==h
        steps = [row for row in ledger.steps if row["session"]<start+n]
        after_initial = [row for row in steps if row["session"]>start]
        returns = stats(v,setup.capital) if complete else dict(return_total=np.nan,cagr=np.nan,mdd=np.nan)
        yield dict(horizon=h,observed=n,end=tape.dates[start+n-1],complete=complete,
            wait_sessions=min(first,n),wait_censored=first>=n,
            waiting_for_target_sessions=min(first_requested,n),
            waiting_with_target_sessions=max(0,min(first,n)-first_requested),
            later_targets=len(after_initial),later_targets_filled=sum(s["legs"]>0 for s in after_initial),
            later_targets_blocked=sum(s["blocked_legs"]>0 for s in after_initial),
            **flags,**{k:returns[k] for k in ("return_total","cagr","mdd")},
            idle_cash=(ledger.cash[:n]/v).mean(),
            avg_idle_cash_when_invested=(ledger.cash[first:n]/v[first:n]).mean() if first<n else np.nan,
            commission=ledger.commission[:n].sum(),slippage=ledger.slippage[:n].sum(),
            interest=ledger.interest[:n].sum(),interest_rate_of_initial=ledger.interest[:n].sum()/setup.capital,
            observed_ending_nav=v[-1],
            ideal_nav_gap=(v[-1]/setup.capital)/ideal_nav[n-1]-1 if complete else np.nan,
            return_minus_wait=(v[-1]-waiting.nav[n-1])/setup.capital if complete else np.nan)


def evaluate(raw, ideal, plans, historic, setups, *, convergence=False):
    rows, shared = [], []
    start_points = origins(raw)
    ideal_by_rate = {}
    for setup in setups:
        tape = ideal if setup.method=="ideal" else raw
        care = setup.cash_rate
        if care not in ideal_by_rate:
            ideal_at_rate = Setup(100000,0,"ideal",cash_rate=care)
            ideal_by_rate[care] = {
                (start,scheme):simulate(ideal,cmd,start=start,stop=min(len(tape.dates),start+1250),
                                        **ideal_at_rate.args()).nav/100000
                for start,_,_ in start_points
                for scheme,cmd in entry_targets(ideal,plans,historic,start).items()}
        continuous = simulate(tape,plans,**setup.args()) if convergence else None
        for start,q,y in start_points:
            stop = min(len(tape.dates),start+1250)
            variants = entry_targets(tape,plans,historic,start)
            local = {}
            seen = {}
            for scheme,commands in variants.items():
                key = tuple(commands.items())
                if key not in seen:
                    seen[key] = simulate(tape,commands,start=start,stop=stop,**setup.args())
                local[scheme] = seen[key]
            lead = min((j for j in plans if start<=j<stop),default=None)
            for scheme,v in local.items():
                base = dict(**setup.columns(),origin=tape.dates[start],quarter=q,year=y,scheme=scheme)
                for row in horizon_rows(tape,setup,start,v,ideal_by_rate[care][start,scheme],local["A"],start in variants[scheme]):
                    rows.append({**base,**row})
                if convergence:
                    shared.append({**base,**convergence_row(tape,setup,start,v,local["A"],continuous,lead,
                                                           ideal_by_rate[care][start,scheme])})
    return pd.DataFrame(rows),pd.DataFrame(shared)


def convergence_row(tape, setup, start, path, waiting, continuous, lead, ideal_nav):
    n = len(path.nav)
    prior_nav = continuous.nav[start-1] if start else setup.capital
    relative = (path.nav/setup.capital)/(continuous.nav[start:start+n]/prior_nav)
    result = dict(shared_target_seen=lead is not None,shared_date=pd.NaT,shared_wait=np.nan,
                  max_abs_nav_gap_vs_continuous=np.max(abs(relative-1)),
                  end_nav_gap_vs_continuous=relative[-1]-1,
                  end_nav_gap_vs_ideal=(path.nav[-1]/setup.capital)/ideal_nav[-1]-1,observed=n)
    if lead is None:
        return result
    gap = lead-start
    t = next(s for s in path.steps if s["session"]==lead)
    a = next(s for s in waiting.steps if s["session"]==lead)
    ongoing = next(s for s in continuous.steps if s["session"]==lead)
    actual = np.array([t["actual_g"],t["actual_d"]])
    result.update(shared_date=tape.dates[lead],shared_wait=gap,shares_traded=t["legs"]>0,
                  shared_target_error=t["error"],post_target_cash=t["cash"],
                  post_target_cash_weight=t["cash_weight"],post_target_growth=t["actual_g"],post_target_dividend=t["actual_d"],
                  shared_close_nav_gap_vs_continuous=relative[gap]-1,
                  shared_close_nav_gap_vs_A=path.nav[gap]/waiting.nav[gap]-1,
                  weight_gap_vs_A=weight_error(actual,np.array([a["actual_g"],a["actual_d"]])),
                  weight_gap_vs_continuous=weight_error(actual,np.array([ongoing["actual_g"],ongoing["actual_d"]])))
    for p in (1,5,10):
        result[f"within_{p}pp"] = t["error"]<=p/100+1e-12
    return result


def grouped_entries(entries):
    keys = ["capital","minimum","method","commission_bp","cash_rate","scheme","horizon"]
    cohorts = [("month",entries),("quarter",entries[entries.quarter]),("year",entries[entries.year])]
    rows = []
    for name,frame in cohorts:
        for key,all_rows in frame.groupby(keys,sort=False):
            x = all_rows[all_rows.complete]
            record = dict(zip(keys,key),cohort=name,n=len(x),censored=len(all_rows)-len(x))
            if len(x):
                record.update(median_return=x.return_total.median(),median_cagr=x.cagr.median(),
                    median_mdd=x.mdd.median(),median_wait=x.wait_sessions.median(),
                    wait_censored=int(x.wait_censored.sum()),avg_no_target_wait=x.waiting_for_target_sessions.mean(),
                    avg_with_target_wait=x.waiting_with_target_sessions.mean(),initial_zero=int(x.initial_zero.sum()),
                    initial_attempts=int(x.initial_attempt.sum()),avg_initial_utilization=x.initial_utilization.mean(),
                    median_initial_error=x.initial_error.median() if x.initial_error.notna().any() else np.nan,
                    avg_idle_cash=x.idle_cash.mean(),avg_interest=x.interest.mean(),
                    median_return_minus_wait=x.return_minus_wait.median(),median_ideal_nav_gap=x.ideal_nav_gap.median(),
                    median_delta_vs_zero=x.delta_vs_zero.median() if "delta_vs_zero" in x else np.nan)
            rows.append(record)
    return pd.DataFrame(rows)


def entry_setups():
    return [Setup(100000,0,"ideal")] + [Setup(*args) for args in product(CAPITALS,(0,1,5),METHODS)]


def cash_setups():
    return [Setup(100000,0,"ideal",cash_rate=r) for r in RATES]+[
        Setup(c,5,m,cash_rate=r) for c,m,r in product((1000,1500,100000),METHODS,RATES)]
