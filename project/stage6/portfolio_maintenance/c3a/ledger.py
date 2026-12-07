"""Long-horizon original-share ledger using scoped cash and separate corporate actions."""
from copy import deepcopy
from dataclasses import dataclass

from ..state import Q
from ..b2.precision import rounded
from .funding import Wallet,ZERO
from .market import q
from .policy import extra_needed,monitor,timing
from .trading import Fee, buy_fill, plan_orders


@dataclass(frozen=True)
class Case:
    id: str
    initial: int
    mode: str
    fee: Fee=Fee()
    fraction: bool=False
    funds: str="100"
    method: str="R2"
    sell: str=""
    fraction_repair: Q=Q(1)
    repair_edge: Q | None=None
    lag: int=0
    reuse: bool=False
    dividends: bool=False
    expansion: bool=False
    accumulate: int=0
    history_net: float | None=None

    @property
    def weights(self):
        if self.expansion:
            return {"D":Q(".4"),"G":Q(".1"),"B":Q(".5")}
        return {"D":Q(".5"),"B":Q(".5")}


def flows(case,points):
    months={}
    for i,p in enumerate(points):
        if p.common:
            months.setdefault((p.day.year,p.day.month),i)
    indexes=[i for i in months.values() if i]
    if case.funds=="none":
        return {}
    if case.funds=="irregular":
        pattern=(0,0,100,0,500,0,50)
        return {i:Q(pattern[k%len(pattern)]) for k,i in enumerate(indexes) if pattern[k%len(pattern)]}
    if case.funds=="pause":
        return {i:Q(100) for k,i in enumerate(indexes) if not 24<=k<36}
    amount=Q(case.initial,20) if case.funds=="5pct" else Q(case.funds)
    return dict.fromkeys(indexes,amount)


def values(held,marks):
    return {a:h*marks[a] for a,h in held.items()}


def validate(held,wallet,claims,fraction):
    wallet.validate()
    if any(h<0 or (not fraction and h.denominator!=1) for h in held.values()):
        raise ArithmeticError("unlawful position conservation")
    if any(x[0]<0 for x in claims.values()):
        raise ArithmeticError("invalid receivable")


def simulate(case,points,splits,events,*,schedule=None,known=None):
    weights=case.weights
    held=dict.fromkeys(weights,ZERO)
    cash=Wallet()
    scope=tuple((a,"buy") for a in weights)
    strat=ZERO
    cash.add("initial",Q(case.initial)-strat,"opening",scope)
    marks={a:points[0].marks[a] for a in held}
    actual=flows(case,points) if schedule is None else schedule
    forecast=(actual if case.funds not in ("irregular","none") else {}) if known is None and schedule is None else (known or {})
    claims,entitled={},{}
    nav_units=float(case.initial)
    net=Q(case.initial)
    prior=net
    orders=[]
    pending_at=-1
    ledger,journal,waiting=[],[],[]
    last_action=-1
    wait_from=None
    sale_need=""
    followup_need=""
    next_need=0

    for i,p in enumerate(points):
        pnl=ZERO
        floor_cost=ZERO
        buys=sells=0
        buy=sell=fees=loss=issue=ZERO
        before_units=held.copy()
        filled_needs=set()
        movement=dict.fromkeys(held,ZERO)
        splits_today=set()
        for a in held:
            if (p.day,a) in splits:
                factor=splits[p.day,a]
                if factor<=0:
                    raise ValueError("illegal split")
                original=held[a]*marks[a]
                held[a]*=factor
                marks[a]/=factor
                if held[a]*marks[a]!=original:
                    raise ArithmeticError("split changed value")
                movement[a]=held[a]-before_units[a]
                splits_today.add(a)
                journal.append(dict(date=p.day,state="split",asset=a,old_shares=before_units[a],
                                    shares=held[a],economic_value=original,split_factor=factor))
        for e,_,_ in events:
            if p.day==e.ex_date and e.event_id in entitled:
                old=entitled[e.event_id]
                issue=rounded(old*q(e.per_old_share))
                claims[e.event_id]=(issue,"dividend",e.pay_date, "")
                pnl+=issue
                journal.append(dict(date=p.day,state="dividend_accrued",asset="B",amount=issue,
                                    old_shares=old,event=e.event_id))
        open_prices={a:p.opens.get(a,marks[a]) for a in held}
        pnl+=sum((held[a]*(open_prices[a]-marks[a]) for a in held),ZERO)
        marks=open_prices
        reference_total=sum(values(held,marks).values(),cash.total+strat+sum(x[0] for x in claims.values()))
        pretrade=monitor(values(held,marks),weights,reference_total)
        l1_open_before=l1_of(values(held,marks),weights,reference_total)
        for order in tuple(orders):
            state="blocked"
            px=marks[order.asset]
            if i-pending_at>20 or order.asset in splits_today:
                cash.release(order.reservations)
                state="expired" if i-pending_at>20 else "corporate_action_invalidated"
            elif p.common:
                if order.side=="buy":
                    result=buy_fill(order,cash,i,px,case.fee,case.fraction)
                else:
                    if order.units>held[order.asset]:
                        raise ArithmeticError("simulated sale exceeds sellable stock")
                    result=(order.units,*case.fee.amounts(order.units,px))
                if result:
                    n,g,f,s=result
                    if order.side=="buy":
                        held[order.asset]+=n
                        movement[order.asset]+=n
                        pnl+=n*px-g-f-s
                        buy+=g
                        buys+=1
                    else:
                        held[order.asset]-=n
                        movement[order.asset]-=n
                        pnl+=g-f-s-n*px
                        if g<f+s:
                            raise ArithmeticError("proceeds negative under scenario")
                        ident=f"sale-{i}-{order.asset}"
                        claims[ident]=(g-f-s,"sale",i+case.lag,order.paired_need)
                        sell+=g
                        sells+=1
                    fees+=f
                    floor_cost+=f-rounded(g*case.fee.rate)
                    loss+=s
                    journal.append(dict(date=p.day,state="filled",asset=order.asset,side=order.side,
                                        shares=n,open_price=px,gross=g,fee=f,slippage=s,
                                        cash_payment=g+f+s if order.side=="buy" else g-f-s,
                                        execution_position_value=n*px,
                                        source="|".join(order.reservations),decision=points[pending_at].day,
                                        need=order.paired_need,lag=i-pending_at))
                    state="done"
                    if order.paired_need:
                        filled_needs.add(order.paired_need)
                else:
                    state="price_budget_rejected"
            if state!="blocked":
                orders.remove(order)
            if state!="done":
                journal.append(dict(date=p.day,state=state,asset=order.asset,side=order.side,shares=order.units,
                                    decision=points[pending_at].day,need=order.paired_need))
        open_after=values(held,marks)
        open_value=sum(open_after.values(),cash.total+strat+sum(x[0] for x in claims.values()))
        open_improvement=l1_open_before-l1_of(open_after,weights,open_value)
        pnl+=sum((held[a]*(p.marks[a]-marks[a]) for a in held),ZERO)
        marks={a:p.marks[a] for a in held}
        new_eligible=False
        for ident,(amount,kind,availability,need) in tuple(claims.items()):
            ready=(p.day>=availability if kind=="dividend" else i>=availability and p.common)
            if ready:
                allowed=case.dividends if kind=="dividend" else case.reuse
                cash.add(ident,amount,kind,scope if allowed else ())
                del claims[ident]
                new_eligible|=allowed
                if kind=="sale" and allowed and need:
                    followup_need=need
                journal.append(dict(date=p.day,state="cash_trade_allowed" if allowed else "cash_unlicensed",
                                    amount=amount,event=ident,origin=kind,need=need))
        for e,_,_ in events:
            if p.day==e.record_date:
                entitled[e.event_id]=held.get("B",ZERO)
        positions=values(held,marks)
        receivable=sum((x[0] for x in claims.values()),ZERO)
        pre=sum(positions.values(),cash.total+strat+receivable)
        if pre-prior!=pnl:
            raise ArithmeticError((p.day,"net asset vs independent cash and price accounting",pre-prior-pnl))
        nav=float(pre)/nav_units
        inc=actual.get(i,ZERO)
        if inc:
            if inc<0:
                raise ValueError("external withdrawals are outside C3-A historical sample")
            cash.add(f"deposit-{i}",inc,"inflow",scope)
            net+=inc
            nav_units+=float(inc)/nav
        total=pre+inc
        risk=monitor(positions,weights,total)
        realized=monitor(positions,weights,pre)
        gross_residual=total-prior-inc-pnl
        validate(held,cash,claims,case.fraction)
        if any(held[a]-before_units[a]!=movement[a] for a in held):
            raise ArithmeticError("unexplained quantity residual")
        # After costs, record actual recovery independently of any candidate or commitment.
        if buys or sells:
            journal.append(dict(date=p.day,state="configuration_recovered" if not realized.triggers(Q(".05"))
                                else "configuration_still_outside",need="|".join(sorted(filled_needs)),
                                equity_gap=abs(realized.equity_signed),sleeve_gap=realized.sleeve,
                                inside_internal=realized.internal<=Q(".05"),receivable=receivable))
        budget=cash.budget(held,i)
        ordinary=bool(i==0 or inc or new_eligible or followup_need)
        if case.accumulate and i and budget<case.accumulate and not followup_need:
            ordinary=False
        active=False
        if case.sell and p.common and not orders and not followup_need:
            severe=realized.triggers(Q(".10"))
            outside=realized.triggers(Q(".05"))
            if outside and (i-last_action>=5 or severe):
                if wait_from is None:
                    wait_from=i
                elapsed=i-wait_from
                planned=sum((n for j,n in forecast.items() if i<j<=wait_from+5),ZERO)
                gap=extra_needed(positions,weights,total,Q(".05"))
                now,later=legal_capacity(case,held,marks,weights,cash,i,budget,planned,receivable)
                if case.sell in ("F","G"):
                    label=timing(case.sell,realized,budget,planned,gap,now,later,elapsed)
                else:
                    label="regular_candidate" if (i==0 or inc or i%21==0) else "monitor"
                if label.endswith("_candidate"):
                    active=True
                    next_need+=1
                    sale_need=f"need-{next_need}"
                    last_action=i
                    waiting.append(dict(date=p.day,start=points[wait_from].day,state=label,
                                        need=sale_need,forecast=planned,current=budget,gap=gap,elapsed=elapsed,
                                        triggers="|".join(outside),legal_current=now,legal_forecast=later))
                    wait_from=None
                elif label in ("fixed_wait","capacity_wait","buy_now"):
                    ordinary|=label=="buy_now"
                    waiting.append(dict(date=p.day,start=points[wait_from].day,state=label,forecast=planned,
                                        current=budget,gap=gap,elapsed=elapsed,triggers="|".join(outside),
                                        legal_current=now,legal_forecast=later))
            elif not outside and wait_from is not None:
                waiting.append(dict(date=p.day,start=points[wait_from].day,
                                    state="market" if not pretrade.triggers(Q(".05")) else "mixed_or_execution",
                                    elapsed=i-wait_from))
                wait_from=None
        if p.common and not orders and (ordinary or active) and (budget or active) and case.method!="R0":
            alpha=case.fraction_repair
            if active and case.repair_edge is not None:
                severity=max(abs(realized.equity_signed),realized.sleeve,realized.internal)
                alpha=max(ZERO,1-case.repair_edge/severity) if severity else ZERO
            origin=sale_need if active else followup_need
            orders,status=plan_orders(held,marks,weights,cash,i,case.fee,case.method,
                                      fraction=case.fraction,selling=active,alpha=alpha,
                                      need=origin,restricted=receivable+strat)
            pending_at=i
            followup_need=""
            if orders:
                for order in orders:
                    journal.append(dict(date=p.day,state="submitted_next_open",asset=order.asset,
                                        side=order.side,shares=order.units,budget=order.maximum,
                                        source="|".join(order.reservations),need=order.paired_need,b1_status=status))
            else:
                journal.append(dict(date=p.day,state="no_legal_order",budget=budget,need=origin,
                                    b1_status=status))
        l1=sum(abs(positions[a]/total-weights[a]) for a in held)+(cash.total+strat+receivable)/total
        max_gap=max(risk.sleeve,(cash.total+strat+receivable)/total)
        l1_pre=sum(abs(positions[a]/pre-weights[a]) for a in held)+(cash.total-inc+strat+receivable)/pre
        record=dict(date=p.day,session=i,span_sessions=int(bool(i and p.common and points[i-1].common)),value=float(total),nav=nav,
                    market_pnl=float(pnl),flow_in=float(inc),flow_out=0.,cash_flow_net=float(net),
                    historical_high=float(net),strategic=float(strat),receivable=float(receivable),
                    locked=float(cash.locked),free=float(cash.total-cash.locked),unconfirmed=0.,
                    pending_payable=0.,eligible_free=float(cash.budget(held,i)),l1=float(l1),max_gap=float(max_gap),
                    equity=float(risk.equity_signed+Q(".5")),equity_gap=float(risk.equity_signed),
                    internal=float(risk.internal),minimum_extra_cash=number_or_none(extra_needed(positions,weights,total)),
                    executed=bool(buys or sells),l1_after_trade=float(l1_pre),trade_l1_improvement=float(open_improvement),
                    orders=buys+sells,strategic_move=0.,buys=buys,sells=sells,buy=float(buy),sell=float(sell),
                    turnover=float((buy+sell)/prior),residual=float(gross_residual),fee=float(fees),
                    slippage=float(loss),minimum_fee_extra=float(floor_cost),common=p.common)
        for a in held:
            record.update({f"{a}_shares":str(held[a]),f"{a}_sellable_next_session":str(held[a]),f"{a}_raw_close":float(marks[a])})
        ledger.append(record)
        prior=total
    for order in orders:
        journal.append(dict(date=p.day,state="right_censored",asset=order.asset,side=order.side,
                            shares=order.units,budget=order.maximum,need=order.paired_need))
    for ident,(amount,kind,_,need) in claims.items():
        journal.append(dict(date=p.day,state="receivable_right_censored",origin=kind,
                            amount=amount,event=ident,need=need))
    if wait_from is not None:
        waiting.append(dict(date=p.day,start=points[wait_from].day,state="right_censored",elapsed=i-wait_from))
    return ledger,journal,waiting


def number_or_none(x):
    return None if x is None else float(x)


def l1_of(positions,weights,total):
    return sum(abs(v/total-weights[a]) for a,v in positions.items())+(total-sum(positions.values()))/total


def legal_capacity(case,held,marks,weights,wallet,step,budget,forecast,restricted=ZERO):
    """Test B1 lots/cost with hypothetical cash in an isolated copy."""
    limits=[]
    for addition in (ZERO,forecast):
        if not (budget or addition):
            limits.append(False)
            continue
        trial=deepcopy(wallet)
        if addition:
            trial.add("not_spendable",addition,"predictive_only",[(a,"buy") for a in held])
        proposed,_=plan_orders(held,marks,weights,trial,step,case.fee,"R2",
                               restricted=restricted)
        new=values(held,marks)
        cost=ZERO
        for order in proposed:
            g,f,s=case.fee.amounts(order.units,marks[order.asset])
            new[order.asset]+=order.units*marks[order.asset]
            cost+=g+f+s-order.units*marks[order.asset]
        total=sum(values(held,marks).values(),trial.total+restricted)-cost
        limits.append(bool(proposed) and not monitor(new,weights,total).triggers(Q(".05")))
    return tuple(limits)
