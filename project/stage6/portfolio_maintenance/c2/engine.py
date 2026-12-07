"""Single-slot maintenance research with isolated decision and execution clocks."""
from dataclasses import dataclass, replace
from math import isfinite
from collections import Counter

from ..c1.ledger import close, deviations, execute, minimum_cash, opening, route
from ..c1.protocol import plan_flows
from ..state import Q
from .protocol import calendar_key


EPS = 1e-10


def new_rat(x):
    return Q(str(x))


def shape(book, target, assets):
    l1, largest, weights = deviations(book,target)
    use = [i for i,name in enumerate(assets) if name in ("dividend","growth")]
    eq = sum(weights[i] for i in use)
    signed = eq - sum(float(target[i]) for i in use)
    internal = None
    if eq:
        internal = max((abs(weights[i]/eq-float(target[i])/sum(float(target[j]) for j in use))
                        for i in use),default=0.) if any(target[i] for i in use) else None
    single=max(abs(w-float(t)) for w,t in zip(weights[:-1],target,strict=True))
    return dict(l1=l1,asset=single,largest=largest,equity=abs(signed),signed=signed,eq=eq,internal=internal)


def amounts(book, market, target, rule, cap, active, forbidden=()):
    if not active:
        return route(book,market,target,min(cap,book.free),rule.allocation)[0]
    if rule.rb == "RB0":
        return route(book,market,target,min(cap,book.free),"L2")[0]
    if book.locked or book.receivable:
        raise ValueError("restricted balances prevent all-target restoration")
    full = route(book,market,target,min(cap,book.free),"L5")[0]
    if rule.rb == "RB1":
        factor = 1.
    elif rule.rb == "RB4":
        factor = rule.partial
    else:
        state = shape(book,target,market.assets)
        metrics = [state[rule.metric]]
        if sum(w > 0 for w in target) > 2:
            metrics.extend((state["equity"],state["asset"],state["internal"] or 0.))
        boundary = rule.band*(.5 if rule.rb == "RB3" else 1.)
        factor = max((1-boundary/d for d in metrics if d),default=0.)
        factor = max(0.,factor)
    # Internal conditional equity ratio is not linear in the portfolio ray.
    # Bound it separately by solving (constant + f*slope)/(constant + f*slope).
    if rule.rb in ("RB2","RB3") and sum(w > 0 for w in target) > 2:
        indices = [i for i,a in enumerate(market.assets) if a in ("dividend","growth")]
        eq0 = sum(book.holdings[i] for i in indices)
        eq1 = float(sum(target[i] for i in indices))*book.total
        if eq1:
            for i in indices:
                goal = float(target[i])*book.total/eq1
                imbalance = abs(book.holdings[i]-goal*eq0)
                denominator = imbalance+boundary*(eq1-eq0)
                if denominator > 0:
                    factor = max(factor,(imbalance-boundary*eq0)/denominator)
    delta = tuple(v*new_rat(factor) for v in full)
    if any(abs(float(v)) > EPS and k in forbidden
           for k,v in zip((*market.assets,"cash"),delta,strict=True)):
        raise ValueError("target-line conflicts with a frozen sleeve")
    return delta


@dataclass(frozen=True)
class Intent:
    key: int
    day: object
    session: int
    budget: float
    active: bool
    fixed: tuple | None
    uncertain: bool = False


def visible_plan(case, schedule):
    if case.flow in {"monthly100","monthly5pct","pause12","once500"}:
        return schedule
    return {}


def next_projection(known, days, current, limit):
    items = [(day,x) for day,x in known.items() if day in days and days[day] > current and x > 0]
    end = min((days[t] for t,_ in items),default=None)
    total = sum(x for d,x in items if days[d] <= limit)
    return end,total


def simulate(case, rule, *, scheduled=None, known=None, unknown=(), forbidden=()):
    book,target = opening(case)
    market = case.market
    actual = plan_flows(case) if scheduled is None else scheduled
    expected = visible_plan(case,actual) if known is None and scheduled is None else (known or {})
    calendar = {d:i+market.points[0].session for i,d in enumerate(market.calendar)}
    if any(k not in calendar or not isfinite(x) for k,x in actual.items()):
        raise ValueError("invalid external cash event")
    future = iter(sorted(actual.items()))
    due = next(future,None)
    rows,orders,waits = [],[],[]
    count = Counter()
    intent = waiting = None
    deferred_inflow = 0.
    deferred_active = False
    last_key = None
    streak, first_over, armed = 0,None,True
    units = book.total
    net = case.initial if case.history_net is None else case.history_net
    high = net if case.historic_high is None else case.historic_high
    if high < max(net,0):
        raise ValueError("invalid historical N/H")
    clock = rule.clock
    next_id = 0
    for i,p in enumerate(market.points):
        old = book.total
        if i:
            if p.returns is None or any(not isfinite(x) or x<=-1 for x in p.returns):
                raise ValueError("missing economic endpoint")
            book = replace(book,holdings=tuple(v*(1+r) for v,r in zip(book.holdings,p.returns,strict=True)))
        marked = book.total
        open_shape = shape(book,target,market.assets)
        buys=sells=0
        buy=sell=cash_move=active_turn=0.
        executed=False
        if intent is not None:
            err = ""
            direction=None
            if p.session <= intent.session:
                raise ArithmeticError("same-endpoint execution")
            if p.session in unknown or intent.uncertain:
                status="unknown"
                intent=replace(intent,uncertain=True)
            elif p.session-intent.session > rule.age:
                status="expired"
            elif not p.executable:
                status="blocked"
            else:
                try:
                    direction=intent.fixed if intent.fixed is not None else amounts(
                        book,market,target,rule,intent.budget,intent.active,forbidden)
                    if not any(direction):
                        status="empty"
                    else:
                        book=execute(book,direction,maximum=intent.budget,
                                     allow_sell=intent.active and rule.rb!="RB0")
                        buy=float(sum(x for x in direction[:-1] if x>0))
                        sell=float(-sum(x for x in direction[:-1] if x<0))
                        buys=sum(x>0 for x in direction[:-1])
                        sells=sum(x<0 for x in direction[:-1])
                        cash_move=float(direction[-1])
                        active_turn=(buy+sell)/old if intent.active else 0.
                        count["active_executed" if intent.active else "flow_executed"]+=1
                        executed=True
                        status="executed"
                except ValueError as error:
                    err=str(error)
                    status="rejected"
            orders.append(dict(id=intent.key,state=status,date=p.day,decision=intent.day,
                               age=p.session-intent.session,active=intent.active,budget=intent.budget,
                               buy=buy,sell=sell,error=err,amounts=str(tuple(map(float,direction))) if direction else ""))
            count[status]+=1
            if status not in ("blocked","unknown"):
                intent=None
        post = shape(book,target,market.assets)
        nav = book.total/units
        inc=out=0.
        while due is not None and due[0]<=p.day:
            d,x=due
            if x<0 and -x>book.free-(intent.budget if intent else 0.):
                count["unfunded_exit"]+=1
            else:
                book=replace(book,free=float(new_rat(book.free)+new_rat(x)))
                units+=x/nav
                net+=x
                high=max(net,high)
                inc+=max(0.,x)
                out+=max(0.,-x)
                orders.append(dict(id="",state="cash_confirmed",date=p.day,decision=d,budget=x))
            due=next(future,None)
        if book.total<=0 or units<=0:
            raise ValueError("zero economic base")
        residual=close(marked+inc-out,book.total)
        close(nav,book.total/units)
        final=shape(book,target,market.assets)

        key=calendar_key(p.day,clock) if clock!="flow" else None
        periodic=bool(i and key is not None and key!=last_key)
        last_key=key
        check=bool(periodic or inc or (i and rule.mode=="accumulate"))
        if periodic and inc:
            count["coincident"]+=1
        magnitude=post[rule.metric]
        over=magnitude>rule.band+EPS
        previous=streak
        streak=streak+1 if over else 0
        if over:
            count["over_observations"]+=1
            if not previous:
                first_over=p.session
                count["over_episodes"]+=1
        if magnitude<=rule.band*rule.hysteresis+EPS:
            armed=True
        qualifies=over and streak>=rule.streak and p.session-first_over>=rule.duration and armed
        active=False
        budget_request=inc
        gap=minimum_cash(book,target)
        if waiting is not None:
            waiting["max_equity_gap"]=max(waiting["max_equity_gap"],abs(post["signed"]))
            waiting["cash_integral"]+=book.free/book.total
            waiting["observations"]+=1
            waiting["confirmed_inflow"]+=inc
            if not over:
                resolution=("market" if open_shape[rule.metric]<=rule.band+EPS else
                            "buy_after_inflow" if waiting["confirmed_inflow"] else "buy_existing_cash")
                wait_finish(waiting,p,waits,resolution)
                waiting=None
        if rule.mode=="period":
            active=periodic
        elif rule.mode=="threshold":
            active=check and qualifies
        elif rule.mode=="flow_sell":
            active=bool(inc)
        elif rule.mode=="accumulate":
            budget_request=book.free if (periodic or book.free>=300 or qualifies) else 0.
        elif rule.mode=="idle":
            budget_request=0.
        elif rule.mode=="hybrid" and check and qualifies:
            if gap is not None and gap<=EPS and book.free>EPS:
                budget_request=book.free
            else:
                severe=bool(rule.severe and magnitude>=rule.severe*rule.band)
                if waiting is None:
                    end,_=next_projection(expected,calendar,p.session,p.session)
                    deadline=(end if end is not None else p.session) if rule.wait<0 else p.session+rule.wait
                    _,forecast=next_projection(expected,calendar,p.session,deadline)
                    waiting=dict(start=p.day,session=p.session,deadline=deadline,reason="cash_gap",
                                 deviation=magnitude,authorized=book.free,extra_gap=gap,known_flow=forecast,
                                 max_equity_gap=abs(post["signed"]),cash_integral=book.free/book.total,
                                 observations=1,confirmed_inflow=0.)
                active=severe or p.session>=waiting["deadline"]
                if active and intent is None:
                    wait_finish(waiting,p,waits,"severe_sell_candidate" if severe else "expiry_sell_candidate")
                    waiting=None
        elif rule.mode=="inflow" and not inc:
            budget_request=0.
        demand=active or budget_request>EPS
        if check:
            count["checks"]+=1
            if not demand:
                count["no_demand_check"]+=1
        if demand:
            count["triggers"]+=1
        if intent and demand:
            deferred_inflow+=budget_request if rule.mode!="accumulate" else inc
            deferred_active|=active
            if rule.merge=="replace" and not intent.uncertain:
                orders.append(dict(id=intent.key,state="replaced",date=p.day,decision=intent.day,
                                   budget=intent.budget))
                count["replaced"]+=1
                deferred_inflow+=0. if intent.active else intent.budget
                deferred_active|=intent.active
                intent=None
                budget_request=0.
            else:
                count["merged_demands"]+=1
        prior_plans=count["plans"]
        if intent is None and (demand or deferred_inflow>EPS or deferred_active):
            active=active or deferred_active
            # Deferred checks must still qualify using the currently observed state.
            if active and rule.mode in ("threshold","hybrid") and not over:
                active=False
            requested=budget_request+deferred_inflow
            cap=book.free if active else min(book.free,max(0.,requested))
            deferred_inflow=0.
            deferred_active=False
            try:
                computed=amounts(book,market,target,rule,cap,active,forbidden)
                if any(computed):
                    next_id+=1
                    intent=Intent(next_id,p.day,p.session,cap,active,computed if rule.info=="I" else None)
                    count["plans"]+=1
                    orders.append(dict(id=next_id,state="generated",date=p.day,decision=p.day,
                                       active=active,budget=cap,amounts=str(tuple(map(float,computed)))))
                    if active and rule.hysteresis<1:
                        armed=False
                else:
                    count["no_trade_demand"]+=1
            except ValueError as error:
                count["invalid_plan"]+=1
                orders.append(dict(id="",state="invalid_plan",date=p.day,decision=p.day,budget=cap,error=str(error)))
        if check and count["plans"]==prior_plans:
            count["checks_without_new_plan"]+=1
        row=dict(date=p.day,session=p.session,span_sessions=p.session-market.points[i-1].session if i else 0,
                 value=book.total,nav=nav,flow_in=inc,flow_out=out,free=book.free,strategic=book.strategic,
                 locked=book.locked,receivable=book.receivable,unconfirmed=book.pending,
                 cash_flow_net=net,historical_high=high,market_pnl=marked-old,
                 l1=final["l1"],max_gap=final["largest"],single_gap=final["asset"],equity=final["eq"],equity_gap=final["signed"],
                 l1_before_trade=open_shape["l1"],l1_after_trade=post["l1"],l1_before_flow=post["l1"],
                 l1_after_flow=final["l1"],trade_l1_improvement=open_shape["l1"]-post["l1"],
                 internal_l1=internal_l1(book,target),internal_equity_gap=final["internal"],
                 minimum_extra_cash=gap,executed=executed,orders=buys+sells,buy=buy,sell=sell,buys=buys,sells=sells,
                 strategic_move=cash_move,turnover=(buy+sell)/old,active_turnover=active_turn,residual=residual,
                 committed=(intent.budget if intent else 0.))
        rows.append(row)
    if waiting is not None:
        wait_finish(waiting,p,waits,"right_censored")
    if intent is not None:
        count["end_unfinished"]+=1
        orders.append(dict(id=intent.key,state="end_unknown" if intent.uncertain else "right_censored",
                           date=p.day,decision=intent.day,budget=intent.budget))
    return rows,orders,waits,count


def internal_l1(book,target):
    values=(*book.holdings,book.strategic)
    total=sum(values)
    if total:
        return sum(abs(v/total-float(w)) for v,w in zip(values,target,strict=True))
    return None


def wait_finish(record,point,results,outcome):
    results.append(dict(**record,end=point.day,elapsed=point.session-record["session"],
                        calendar_days=(point.day-record["start"]).days,outcome=outcome,
                        mean_cash_weight=record["cash_integral"]/record["observations"],
                        censored=outcome=="right_censored"))
