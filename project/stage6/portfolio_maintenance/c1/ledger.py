"""One event timeline, using A for allocations and a continuous economic ledger."""
from dataclasses import dataclass, replace
from math import isclose, isfinite

from ..engine import make_plan, minimum_new
from ..state import Cash, Position, Q, State, Target
from .protocol import METHODS, plan_flows


ABS = 1e-7
REL = 1e-12
WEIGHT_EPS = 1e-10
L_TO_A = dict(zip(METHODS, ("M0","M1","M2","M3","M4_L1","M4_L2","M5"), strict=True))


@dataclass(frozen=True)
class Book:
    holdings: tuple[float, ...]
    free: float
    strategic: float
    locked: float
    receivable: float
    pending: float

    @property
    def total(self):
        return sum(self.holdings) + self.free + self.strategic + self.locked + self.receivable


@dataclass(frozen=True)
class Intent:
    day: object
    session: int
    ticket: tuple
    authorized: float
    exact_instruction: bool = False


def close(expected, observed):
    if not isclose(expected, observed, rel_tol=REL, abs_tol=ABS):
        raise ArithmeticError(f"economic residual {observed-expected:g}")
    return observed - expected


def as_rat(number):
    return Q(str(number))


def opening(case):
    amount = as_rat(case.initial)
    initial, target = (tuple(map(Q, w)) for w in (case.initial_weights or case.weights,case.weights))
    if any(len(w) != len(case.market.assets)+1 or min(w) < 0 or sum(w) != 1 for w in (initial,target)):
        raise ValueError("invalid opening or target weights")
    if (amount <= 0 or any(not isfinite(n) or n < 0 for n in (case.locked,case.receivable,case.pending))
            or case.locked + case.receivable >= amount):
        raise ValueError("invalid opening balances")
    controlled = amount - as_rat(case.locked) - as_rat(case.receivable)
    book = Book(tuple(float(controlled*w) for w in initial[:-1]), 0., float(controlled*initial[-1]),
                case.locked, case.receivable, case.pending)
    close(case.initial, book.total)
    return book, target


def route(book, market, target, budget, method):
    state = State(tuple(Position(asset, amount, 1.) for asset,amount in
                        zip(market.assets,book.holdings,strict=True)),
                  tuple(Cash(f"c-{kind}",kind,amount) for kind,amount in (
                      ("old",book.free), ("strategic",book.strategic), ("locked",book.locked),
                      ("receivable",book.receivable), ("pending",book.pending))))
    authority = Target(tuple(zip(market.assets,target[:-1],strict=True)),target[-1])
    plan = make_plan(state,authority,L_TO_A[method],budget=budget)
    if plan.status not in ("planned","no_trade","no_budget"):
        raise ValueError(f"A planning gate {plan.status}: {plan.reason}")
    ordering = dict(zip(plan.basis.assets,plan.projection.deltas[:-1],strict=True))
    delta = tuple(ordering[a] for a in market.assets)+(plan.projection.deltas[-1],)
    return delta, minimum_new(plan.basis)


def execute(book, delta, *, maximum, allow_sell=False, fee=0.):
    """Simultaneous ideal positions at an observed valuation; explicit authority and fee."""
    old = tuple(map(as_rat,(*book.holdings,book.strategic)))
    cash, cap, fee = map(as_rat,(book.free,maximum,fee))
    if len(delta) != len(old) or cap < 0 or fee < 0:
        raise ValueError("invalid execution contract")
    changes = tuple(map(as_rat,delta))
    after = tuple(a+b for a,b in zip(old,changes,strict=True))
    net = sum(changes) + fee
    if (min(after) < 0 or (not allow_sell and min(changes) < 0)
            or net > min(cash,cap)):
        raise ValueError("cash, quantity or sale authorization unavailable")
    result = replace(book,holdings=tuple(map(float,after[:-1])),strategic=float(after[-1]),
                     free=float(cash-net))
    close(book.total-float(fee),result.total)
    return result


def deviations(book, target):
    actual = tuple(v / book.total for v in (*book.holdings,book.strategic,
                                            book.free + book.locked + book.receivable))
    gaps = tuple(abs(w-float(t)) for w,t in zip(actual,(*target,0),strict=True))
    return sum(gaps), max(gaps), actual


def minimum_cash(book, target):
    if book.locked or book.receivable:
        return None
    asset_values = (*book.holdings,book.strategic)
    if any(v and not w for v,w in zip(asset_values,target,strict=True)):
        return None
    threshold = max(v / float(w) for v,w in zip(asset_values,target,strict=True) if w)
    return max(0.,threshold-book.total)


def path(case, method, *, scheduled=None):
    if method not in METHODS:
        raise ValueError("unknown maintenance method")
    book, target = opening(case)
    market = case.market
    scheduled = plan_flows(case) if scheduled is None else scheduled
    schedule = sorted(scheduled.items())
    if any(not isfinite(x) for _,x in schedule) or any(
            d not in market.calendar for d,_ in schedule):
        raise ValueError("invalid flow amount or off-calendar event")
    future_flow = iter(schedule)
    due = next(future_flow,None)
    net = case.initial if case.history_net is None else case.history_net
    high = net if case.historic_high is None else case.historic_high
    if not isfinite(net) or not isfinite(high) or high < max(0.,net):
        raise ValueError("invalid historical N/H")
    units = book.total  # initial investment unit price = 1
    marks = (1.,)*len(book.holdings)
    intent = None
    rows, events, anomalies = [],[],[]
    calendar = {d:i for i,d in enumerate(market.calendar)}

    for i,p in enumerate(market.points):
        prior = book.total
        if i:
            if (p.returns is None or len(p.returns) != len(marks)
                    or any(not isfinite(r) or r <= -1 for r in p.returns)):
                raise ValueError(f"missing or invalid return on {p.day}; cannot bridge")
            if p.day <= market.points[i-1].day or p.session <= market.points[i-1].session:
                raise ValueError("market clock not strictly increasing")
            factors = tuple(1 + r for r in p.returns)
            marks = tuple(a*b for a,b in zip(marks,factors,strict=True))
            book = replace(book,holdings=tuple(a*b for a,b in zip(book.holdings,factors,strict=True)))
        marked = book.total
        before_exec = deviations(book,target)[0]
        turnover = buy = sell = strategic_shift = 0.
        buys = sales = 0
        executed = False
        decision_date = ""
        wait_sessions = 0
        actual_delta = (Q(0),)*(len(marks)+1)
        if intent is not None:
            if p.day <= intent.day:
                raise ArithmeticError("same or past endpoint execution not permitted")
            decision_date = intent.day
            wait_sessions = p.session-intent.session
            if not p.executable:
                anomalies.append(dict(date=p.day, reason="intent_waits_unexecutable",
                                      decision=decision_date, amount=intent.authorized))
            else:
                try:
                    if intent.exact_instruction:
                        if book.locked or book.receivable:
                            raise ValueError("restricted money invalidates ideal exact instruction")
                        delta,_ = route(book,market,target,book.free,"L5")
                    else:
                        delta = intent.ticket
                    book = execute(book,delta,maximum=(book.free if intent.exact_instruction
                                                        else intent.authorized),
                                   allow_sell=intent.exact_instruction)
                    actual_delta = delta
                    buy = float(sum(x for x in delta[:-1] if x > 0))
                    sell = float(-sum(x for x in delta[:-1] if x < 0))
                    buys, sales = sum(x > 0 for x in delta[:-1]),sum(x < 0 for x in delta[:-1])
                    strategic_shift = float(delta[-1])
                    turnover = (buy+sell)/prior
                    executed = True
                except ValueError as error:
                    anomalies.append(dict(date=p.day,reason="intent_rejected",decision=decision_date,
                                          detail=str(error),amount=intent.authorized))
                intent = None
        after_exec = deviations(book,target)[0]
        pre_flow = book.total
        close(marked, pre_flow)
        nav = pre_flow/units
        inflow = outflow = 0.
        while due is not None and due[0] <= p.day and p.executable:
            planned, flow = due
            if flow < 0 and -as_rat(flow) > as_rat(book.free):
                status = "exit_unfunded"
                anomalies.append(dict(date=p.day,reason=status,amount=-flow,scheduled=planned))
            else:
                status = "confirmed"
                book = replace(book,free=float(as_rat(book.free)+as_rat(flow)))
                units += flow/nav
                net += flow
                high = max(high,net)
                if flow > 0:
                    inflow += flow
                else:
                    outflow -= flow
            events.append(dict(kind="external_flow",scheduled=planned,observed=p.day,
                               status=status,amount=flow,wait_sessions=calendar[p.day]-calendar[planned]))
            due = next(future_flow,None)
        if book.total <= 0 or units <= 0:
            raise ValueError("empty end state is outside C1 performance contract")
        residual = close(marked + inflow - outflow,book.total)
        close(nav,book.total/units)
        l1, maximum, actual = deviations(book,target)
        equity = sum(actual[k] for k,a in enumerate(market.assets) if a in ("dividend","growth"))
        queued = False
        decision_budget = 0.
        announced = ()
        if inflow and method != "L0":
            decision_budget = min(max(0.,inflow-outflow),book.free)
            if decision_budget:
                try:
                    exact = method == "L5"
                    delta = () if exact else route(book,market,target,decision_budget,method)[0]
                    if exact or any(delta):
                        intent = Intent(p.day,p.session,delta,decision_budget,exact)
                        announced = tuple(float(x) for x in delta)
                        queued = True
                except ValueError as error:
                    anomalies.append(dict(date=p.day,reason="decision_rejected",detail=str(error),
                                          amount=decision_budget))
        row = dict(date=p.day,session=p.session,span_sessions=p.session-market.points[i-1].session if i else 0,
                   executable=p.executable,value=book.total,pre_flow_value=pre_flow,pooling_units=units,
                   nav=nav,market_pnl=marked-prior,flow_in=inflow,flow_out=outflow,cash_flow_net=net,
                   historical_high=high,free=book.free,strategic=book.strategic,locked=book.locked,
                   receivable=book.receivable,unconfirmed=book.pending,l1=l1,max_gap=maximum,
                   l1_before_trade=before_exec,l1_after_trade=after_exec,
                   trade_l1_improvement=before_exec-after_exec,equity=equity,
                   equity_gap=equity-sum(float(target[k]) for k,a in enumerate(market.assets)
                                         if a in ("dividend","growth")),
                   minimum_extra_cash=minimum_cash(book,target),executed=executed,
                   decision_date=decision_date,decision_budget=decision_budget,queued=queued,
                   scheduled_maintenance=announced,execution_wait_sessions=wait_sessions,
                   waiting_cash_budget=(intent.authorized if intent else 0.),
                   buy=buy,sell=sell,buys=buys,sells=sales,orders=buys+sales,
                   strategic_move=strategic_shift,turnover=turnover,residual=residual)
        for k,a in enumerate(market.assets):
            row.update({a+"_value":book.holdings[k],a+"_economic_units":book.holdings[k]/marks[k],
                        a+"_weight":actual[k],a+"_trade_amount":float(actual_delta[k])})
        rows.append(row)
    if intent is not None:
        anomalies.append(dict(date=market.points[-1].day,reason="intent_right_censored",
                              decision=intent.day,amount=intent.authorized))
    for planned,flow in (() if due is None else (due,*future_flow)):
        anomalies.append(dict(date=market.points[-1].day,reason="flow_not_confirmed",
                              amount=flow,scheduled=planned))
    return rows,events,anomalies
