"""Daily self-financing share ledger. A rebalance changes accounts, not the frozen signal state."""
from dataclasses import dataclass, field, replace
import numpy as np
import pandas as pd

from stage5.capital.allocation import allocate, legal_delta
from stage5.capital.config import Fees
from .allocator import EPS, LOT, Plan, charges_for, fractional, integer_external, nominal_target, purchase
from .inputs import ALLOCATIONS, ASSETS, MODULE, OWNER, SLOTS

MOVES=("growth","dividend","bond","dividend_income","cash_income","cost")
META=("nav","unit_nav","units","return","flow","prior_flow_nav","fees","gross","market_gross",
      "equity_module","equity_actual","growth_weight","bond_weight","cash_weight","receivable","locked",
      "m_rotation","m_static","m_bond","c_rotation","c_static","c_bond","pending_gap","pending",
      "receivable_rotation","receivable_static","receivable_bond","locked_bond","check_error")

@dataclass(frozen=True)
class Case:
    name: str
    group: str
    basis: str="economic"
    capital: float=100000.
    rule: str="R0"
    mode: str="none"
    minimum: float=0.
    rounding: str|None=None
    net: bool=False
    deposit: float=0.
    funding: str|None=None
    substitute: bool=False
    interest: float=0.

    def __post_init__(self):
        if self.capital<=0 or self.rule not in {"R0","R1","R2","R3","R4","R5"}:
            raise ValueError("Unsupported case")
        if self.net and self.rounding is not None:
            raise ValueError("Netting is a separate fractional diagnostic")
        if self.funding and (self.rounding is None or self.deposit<0 or (self.deposit==0 and self.funding!="D2")):
            raise ValueError("Flows require the declared constrained model")

    @property
    def fees(self):
        return Fees(self.minimum,0. if self.basis=="theory" else 3.,0. if self.basis=="theory" else 2.)

@dataclass
class Book:
    cash: np.ndarray
    shares: np.ndarray=field(default_factory=lambda:np.zeros(4))
    receivable: np.ndarray=field(default_factory=lambda:np.zeros(3))
    locked: np.ndarray=field(default_factory=lambda:np.zeros(3))
    direction: str="waiting"
    last_internal: int=-1

    def module_values(self,prices):
        g,d,s,b=self.shares*prices
        return np.array([g+d,s,b])+self.cash+self.receivable+self.locked

    def blocked(self):
        return self.receivable+self.locked

@dataclass
class Result:
    daily: pd.DataFrame
    trades: list
    targets: list
    cash_events: list
    ending_plan: dict|None

def due(rule,i,weight,tape):
    if rule in tape.rules_due:
        return i in tape.rules_due[rule]
    if rule=="R4":
        return abs(weight-.5)>.05+1e-12
    if rule=="R5":
        return abs(weight-.5)>.10+1e-12
    return False

def deposit_allocation(weight,before,amount,mode):
    if mode=="D0":
        return weight*amount
    deficits=np.maximum((before.sum()+amount)*weight-before,0.)
    if deficits.sum()<=EPS:
        return weight*amount
    return deficits/deficits.sum()*amount

def issue_units(units,capital,deposit):
    if units<=0 or capital<=0 or deposit<0:
        raise ValueError("Invalid unitized funding")
    return units+deposit/(capital/units)

def execute(book,plan,p,available,case,meta,trade_log,cash_log,*,pooled,raw=None):
    attempted=plan.quantity-book.shares
    dq=np.where(abs(attempted*p)>1e-9,attempted,0.)
    if np.any((abs(dq)>EPS)&~available):
        raise AssertionError("Missing observed open was used for a trade")
    if case.rounding and not all(legal_delta(round(old),round(new),LOT) for old,new in zip(book.shares,plan.quantity,strict=True)):
        raise AssertionError("Trade outside verified lot rules")
    fees=plan.commission+plan.slippage
    sell=np.flatnonzero(dq<0)
    buy=np.flatnonzero(dq>0)
    before=book.module_values(p).sum()
    def log_leg(j):
        m=OWNER[j]
        local=book.cash[m]
        book.cash[m]-=dq[j]*p[j]+fees[j]
        if book.cash[m]<-2e-6:
            raise AssertionError("An order was executed before funding")
        raw_quote=p[j] if raw is None else raw[j]
        trade_log.append(meta|dict(order_seq=len(trade_log),module=MODULE[m],slot=SLOTS[j],asset=ASSETS[j],
            quantity=dq[j],price=p[j],gross=abs(dq[j])*p[j],market_gross=plan.market_notional[j],
            commission=plan.commission[j],slippage=plan.slippage[j],matched=abs(dq[j])*p[j]-plan.market_notional[j],
            clock="close" if case.basis=="theory" else "open",raw_price=raw_quote if case.basis!="theory" else np.nan,
            market_quantity_raw=np.sign(dq[j])*plan.market_notional[j]/raw_quote if case.basis!="theory" else np.nan,
            cash_before=local,cash_after=book.cash[m]))
    for j in sell:
        log_leg(j)
    if pooled:
        needed=np.bincount(OWNER[buy],weights=dq[buy]*p[buy]+fees[buy],minlength=3)
        transfer=plan.cash+needed-book.cash
        if abs(transfer.sum())>2e-6 or np.any(book.cash+transfer< -EPS):
            raise AssertionError("Transfers are not self-financing")
        for m,value in enumerate(transfer):
            if abs(value)>EPS:
                cash_log.append(meta|dict(kind="module_transfer",module=MODULE[m],amount=value))
        book.cash+=transfer
    for j in buy:
        log_leg(j)
    book.shares+=dq
    if case.rounding:
        if not np.allclose(book.shares,np.rint(book.shares),atol=1e-8,rtol=0):
            raise AssertionError("Fractional shares in lot study")
        book.shares=np.rint(book.shares)
    book.cash=np.maximum(book.cash,0.)
    if not np.allclose(book.cash,plan.cash,atol=2e-6,rtol=0):
        raise AssertionError("Order split and cash totals disagree")
    gap=before-fees.sum()-book.module_values(p).sum()
    if abs(gap)>2e-6:
        raise AssertionError("Trade created wealth")
    return float(fees.sum()),float(abs(dq)@p),float(plan.market_notional.sum())

def internal_plan(book,price,target,case):
    fees=case.fees
    q=book.shares.copy()
    ratio=np.array([target.target_growth,target.target_dividend])
    selected=allocate(q[:2],price[:2],book.cash[0],ratio,fees,LOT if case.rounding else None,case.rounding)
    desired=allocate(q[:2],price[:2],book.cash[0],ratio,replace(fees,minimum=0),None,None)
    goal=q.copy()
    goal[:2]=desired
    q[:2]=selected
    f,s,m=charges_for(q-book.shares,price,fees)
    cash=book.cash.copy()
    cash[0]-=(q-book.shares)@price+f.sum()+s.sum()
    cash[0]=max(0.,cash[0])
    final=q[:2]*price[:2]
    wealth=final.sum()+cash[0]
    err=.5*(abs(final/max(wealth,EPS)-ratio).sum()+cash[0]/max(wealth,EPS)) if wealth>EPS else np.nan
    floor_effect=0
    if case.minimum:
        alt=allocate(book.shares[:2],price[:2],book.cash[0],ratio,replace(fees,minimum=0),LOT,case.rounding)
        floor_effect=int(np.count_nonzero((q[:2]==book.shares[:2])&(alt!=book.shares[:2])))
    return Plan(q,cash,f,s,m,err,goal,floor_effect)

def play(tape,case):
    w=np.array(ALLOCATIONS[case.group])
    book=Book(case.capital*w)
    n=len(tape.dates)
    output=np.empty((n,len(META)+4+6),dtype=float)
    units=case.capital
    last_unit=1.
    previous=case.capital
    module_last=case.capital*w
    pending=None
    earnings_pending={}
    release={}
    trade_log=[]
    cash_log=[]
    targets=[]
    fee_config=case.fees
    date_labels=tape.dates
    for i in range(n):
        p=tape.opens[i]
        close=tape.closes[i]
        allow=tape.tradable[i]
        before_shares=book.shares.copy()
        previous_price=tape.closes[i-1] if i else p
        book.shares*=tape.splits[i]
        sellable=book.shares.copy()
        equity_delta=book.shares*p-before_shares*previous_price
        fee=gross=market=0.
        contribution=0.
        dividends=0.
        cash_income=0.
        def meta(kind):
            return dict(i=i,date=date_labels[i],event=kind,direction=book.direction,
                        last_internal=book.last_internal)
        if case.interest and i:
            gap=(date_labels[i]-date_labels[i-1]).days
            cash_income=float(book.cash[2]*((1+case.interest)**(gap/365)-1))
            book.cash[2]+=cash_income
            if cash_income>EPS:
                cash_log.append(meta("action")|dict(kind="cash_interest",module=MODULE[2],amount=cash_income))
        released=release.pop(i,0.)
        if released:
            book.locked[2]-=released
            book.cash[2]+=released
            cash_log.append(meta("action")|dict(kind="dividend_released",module=MODULE[2],amount=released))
        for ident,dps,*_ in tape.ex.get(i,()):
            money=earnings_pending[ident]
            dividends+=money
            book.receivable[2]+=money
            cash_log.append(meta("action")|dict(kind="dividend_receivable",module=MODULE[2],amount=money,event_id=ident))
        prior_flow_nav=book.module_values(p).sum()
        startup=i==0
        funding_event=bool(case.funding and i in tape.cash_due)
        if funding_event:
            contribution=case.deposit
            units=issue_units(units,prior_flow_nav,contribution)
            allocation=deposit_allocation(w,module_last,contribution,case.funding)
            forecast=module_last+allocation
            pro_forma=forecast[:2].sum()/forecast.sum()
            if contribution:
                cash_log.append(meta("funding")|dict(kind="external_deposit",module="unallocated",amount=contribution,
                    unit_price=(prior_flow_nav+contribution)/units))
                for m,a in enumerate(allocation):
                    cash_log.append(meta("funding")|dict(kind="allocation",module=MODULE[m],amount=a,
                        prior_module_weight=module_last[m]/previous,
                        target_weight=w[m],proforma_module_weight=forecast[m]/forecast.sum()))
        spec=tape.schedule.get(i) if w[0]>0. else None
        has_cash=funding_event
        run_pending=pending is not None and bool(allow.all())
        for action in ("initial","internal","funding","external"):
            if ((action=="initial" and not startup) or (action=="internal" and spec is None)
                    or (action=="funding" and not has_cash) or (action=="external" and not run_pending)):
                continue
            plan=None
            pooled=False
            earliest=None
            label=action
            frame=None
            state_at_plan=book.direction,book.last_internal
            target_w=None
            before_open=book.module_values(p)
            oldshares=book.shares.copy()
            if action=="initial" and startup and allow.all():
                plan=purchase(book.shares,p,book.cash,book.blocked(),[1,2],fee_config,case.rounding,substitute=case.substitute)
            elif action=="internal" and spec is not None:
                if not allow[:2].all() or spec.signal_date>=date_labels[i]:
                    raise AssertionError("Frozen internally confirmed order is invalid")
                book.direction=spec.reason
                book.last_internal=i
                earliest=spec.signal_date
                plan=internal_plan(book,p,spec,case)
            elif action=="funding" and has_cash:
                book.cash+=allocation
                before_open=book.module_values(p)
                if case.funding=="D2" and abs(pro_forma-.5)>.05+1e-12:
                    if pending is None:
                        pending=dict(i=i-1,date=date_labels[i-1],weight=pro_forma,kind="funding_threshold")
                    run_pending=bool(allow.all())
                if not run_pending and allow.all() and contribution:
                    which=list(np.flatnonzero(allocation>EPS))
                    plan=purchase(book.shares,p,book.cash,book.blocked(),which,fee_config,case.rounding,
                                  substitute=case.substitute)
                elif not allow.all() and not run_pending and contribution:
                    targets.append(meta("funding")|dict(status="halt_cash_retained",unfunded=0))
            elif action=="external" and run_pending:
                if pending["i"]>=i or not allow.all():
                    raise AssertionError("External order lacked previous confirmation or tradable open")
                target_w=nominal_target(before_open,w,case.mode if pending["kind"]!="funding_threshold" else "full")
                frame=pending
                earliest=frame["date"]
                pooled=True
                plan=(integer_external(book.shares,p,book.cash,book.blocked(),target_w,fee_config,case.rounding,
                       case.substitute,np.r_[sellable[:3],book.shares[3]]) if case.rounding else fractional(book.shares,p,book.cash,book.blocked(),target_w,
                        fee_config,net=case.net))
            if plan is None:
                continue
            fee_g,gross_g,market_g=execute(book,plan,p,allow,case,meta(label)|dict(signal_date=earliest),
                                           trade_log,cash_log,pooled=pooled,raw=tape.observed_raw_open[i])
            sold_today=np.maximum(oldshares-book.shares,0.)
            if case.rounding and np.any(sold_today[:3]>sellable[:3]+EPS):
                raise AssertionError("Today-bought equity shares cannot fund a same-session sale")
            sellable-=sold_today
            fee+=fee_g
            gross+=gross_g
            market+=market_g
            after_open=book.module_values(p)
            actual=after_open/after_open.sum()
            request=plan.requested-oldshares
            missed=(request>EPS)&(book.shares<=oldshares+EPS)
            affordable=book.cash[OWNER]+EPS>=LOT*p+np.maximum(fee_config.minimum,LOT*p*fee_config.commission_rate)+LOT*p*fee_config.slippage_rate
            if case.rounding is None:
                affordable=np.ones(4,dtype=bool)
            statuses="no_trade" if gross_g<EPS else "filled_approximately"
            if action=="external" and not np.allclose(actual,target_w,atol=1e-8,rtol=0):
                statuses="unmet_module_weights" if gross_g>EPS else "no_trade_unmet"
            if case.rounding and np.any(missed&~affordable) and action!="external":
                statuses="cash_or_lot_limited" if gross_g>EPS else "no_trade_cash_or_lot_limited"
            if action=="external":
                if state_at_plan!=(book.direction,book.last_internal):
                    raise AssertionError("External trade changed the internal signal state")
                pending=None
            m=meta(action)|dict(status=statuses,trigger=frame["kind"] if frame else "",signal_date=earliest,
                days_waiting=i-frame["i"] if frame else 0,fees=fee_g,gross=gross_g,market_gross=market_g,
                blocked_buy=int(np.count_nonzero(missed&~affordable)),
                lot_or_objective_block=int(np.count_nonzero(missed&affordable)),min_fee_omitted=plan.min_fee_omitted,
                debt_blocked=bool(missed[3] and not affordable[3]),
                remaining_cash=book.cash.sum(),objective_error=plan.error,
                trigger_equity=frame["weight"] if frame else np.nan,
                pre_equity=before_open[:2].sum()/before_open.sum(),
                post_equity=actual[:2].sum(),post_equity_assets=(book.shares[:3]*p[:3]).sum()/after_open.sum())
            for k,name in enumerate(MODULE):
                m["target_"+name]=target_w[k] if target_w is not None else w[k]
                m["actual_"+name]=actual[k]
            for k,name in enumerate(SLOTS):
                m["goal_"+name]=plan.requested[k]
                m["actual_shares_"+name]=book.shares[k]
                m["actual_security_weight_"+name]=book.shares[k]*p[k]/after_open.sum()
            targets.append(m)
        for ident,dps,*_ in tape.record.get(i,()):
            earnings_pending[ident]=book.shares[3]*dps
            cash_log.append(meta("action")|dict(kind="record_date",module=MODULE[2],amount=earnings_pending[ident],event_id=ident))
        for ident,*_ in tape.pay.get(i,()):
            money=earnings_pending.pop(ident)
            book.receivable[2]-=money
            book.locked[2]+=money
            release[i+1]=release.get(i+1,0.)+money
            cash_log.append(meta("action")|dict(kind="dividend_locked",module=MODULE[2],amount=money,event_id=ident))
        vals=book.shares*close
        module_last=np.array([vals[0]+vals[1],vals[2],vals[3]])+book.cash+book.blocked()
        nav=float(module_last.sum())
        daily_price=book.shares*(close-p)
        risky=equity_delta+daily_price
        pieces=np.array([risky[0],risky[1]+risky[2],risky[3],dividends,cash_income,-fee])
        reconciliation=nav-previous-contribution-pieces.sum()
        if abs(reconciliation)>3e-6 or np.any(book.cash<-EPS) or np.any(book.receivable<-EPS) or np.any(book.locked<-EPS):
            raise AssertionError(f"Daily balance failed at {date_labels[i]}: {reconciliation}")
        n_unit=nav/units
        equity=module_last[:2].sum()/nav
        if pending is None and due(case.rule,i,equity,tape):
            pending=dict(i=i,date=date_labels[i],weight=equity,kind=case.rule)
            targets.append(meta("plan")|dict(status="confirmed_close",trigger=case.rule,
                                            trigger_equity=equity,signal_date=date_labels[i]))
        output[i,:len(META)]=[nav,n_unit,units,n_unit/last_unit-1,contribution,prior_flow_nav,
            fee,gross,market,equity,vals[:3].sum()/nav,vals[0]/nav,vals[3]/nav,
            (book.cash+book.locked).sum()/nav,book.receivable.sum(),book.locked.sum(),
            *(module_last/nav),*book.cash,abs(equity-.5) if pending else 0.,float(pending is not None),
            *book.receivable,book.locked[2],reconciliation]
        output[i,len(META):len(META)+4]=book.shares
        output[i,-6:]=pieces
        previous=nav
        last_unit=n_unit
    date_output=pd.DataFrame(output,index=pd.DatetimeIndex(date_labels,name="date"),
                             columns=[*META,*(f"shares_{slot}" for slot in SLOTS),*MOVES])
    return Result(date_output,trade_log,targets,cash_log,pending)
