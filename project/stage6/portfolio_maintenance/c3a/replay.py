"""B1 to B2 replay and independent normal/abnormal settlement controls."""
from ..b2.adapter import proposed_intents
from ..b2.contract import Instrument
from ..b2.scenarios import Scenario,registered,summarize,opening
from ..state import Q
from .funding import Wallet
from .trading import Fee,b1_plan,plan_orders,buy_fill


NORMAL = {
    "N01": dict(etf=100,free_base=795,economic_value=995,fees=5,etf_sellable=100),
    "N02": dict(etf=200,free_base=590,economic_value=990,fees=10,etf_sellable=0),
    "N04": dict(etf=0,receivable=0,free_for_trade=195,withdrawable=95,economic_value=195),
    "N05": dict(fund=Q("49.50"),free_base=900,receivable=Q(".10"),held_settlement_cash=Q(".40"),
                economic_value=Q("999.50"),fund_sellable=0),
    "N06": dict(fund=20,receivable=Q("19.50"),held_settlement_cash=40,economic_value=Q("99.50")),
}
ABNORMAL={"N03","P02","P03","E01","E02","E03","E04","E05","E06","E07","E08","D01","D02","D04","D05"}


def end_value(book):
    return book.totals()["economic_value"]


def record_run(case):
    machine,states=case.run()
    trace=[]
    for report,book,pending,alerts in states:
        evt=report.event
        trace.append(dict(case=case.id,received=evt["received"],occurred=evt["at"],event=evt["kind"],
                          result=report.status,reason=report.reason,order=evt.get("order",""),
                          pending=len(pending),alerts=len(alerts),**book.totals(),
                          **{f"held_{code}":book.holdings(code) for code in book.positions}))
    return machine,trace


def normal_link(initial,minimum):
    wallet=Wallet()
    wallet.add("external",Q(initial),"external",(("D","buy"),))
    cash=Fee(floor=Q(minimum))
    h,p,w={"D":Q(0)},{"D":Q(2)},{"D":Q(1)}
    candidate=b1_plan(h,p,w,Q(initial),Q(initial),cash,"R2")
    simplified,_=plan_orders(h,p,w,wallet,0,cash,"R2")
    assert len(simplified)==1
    ticket=simplified[0]
    expected=(initial-minimum)//200*100
    assert ticket.units==expected
    limits={"512890":("2",str(ticket.maximum),str(minimum))}
    intent=proposed_intents(candidate,etf_limits=limits)[0]
    assert Q(intent["size"])==ticket.units and intent["side"]=="buy"
    instrument=intent["code"]
    rule=Instrument(instrument,"ETF",trade_proceeds=True,withdraw_proceeds=True)
    raw=opening(cash=initial)
    raw["instruments"]+= (rule,)
    raw["positions"][instrument]={"mark":2}
    case=Scenario(f"link-{initial}-{minimum}","B1 to B2 fixed lot",raw)
    case.authority(cap=initial,scope=[(instrument,"buy")])
    case.add("reserve",order="o",grant="g",**intent)
    case.add("submit",order="o",request="order-o")
    case.add("accept",order="o")
    if minimum:
        case.add("market",code=instrument,tradable="open",mark=2)
    case.execution(code=instrument,units=expected,fee=minimum,session=2)
    paid=expected*2+minimum
    case.settle(pay=paid,units=expected,session=2)
    case.add("shares_available",fill="fill",units=expected,session=3)
    machine,trace=record_run(case)
    actual=machine.snapshot()
    qty,notional,fee,loss=buy_fill(ticket,wallet,1,Q(2),cash)
    assert (qty,notional,fee,loss)==(expected,expected*2,minimum,0)
    assert actual.holdings(instrument)==qty and actual.positions[instrument].sellable==qty
    assert actual.totals()["free_base"]==wallet.total==initial-paid
    assert end_value(actual)==wallet.total+qty*2==initial-minimum
    return dict(case=case.id,scope="exact_simplified_B1_and_B2",cash=wallet.total,
                economic=end_value(actual),net_in=initial,shares=qty,paid=paid,fee=fee,
                availability="next_session",residual=0),trace


def sale_scope(enabled):
    s=Scenario(f"sale-permission-{enabled}","sale stages with explicit downstream use",
               opening(cash=0,etf=200))
    s.authority(cap=400,sale_cash=enabled)
    s.order(side="sell",size=200)
    s.execution(side="sell",units=200,fee=5)
    s.settle(receive=395)
    s.add("cash_available",source="fill",amount=395,availability="trade")
    new=dict(order="new",grant="g",code="ETF",side="buy",size=100,
             price_cap=2,amount=205,fee_buffer=5)
    s.add("reserve",result="applied" if enabled else "rejected",**new)
    machine,trace=record_run(s)
    book=machine.snapshot()
    assert trace[5]["receivable"]==395
    assert trace[6]["held_settlement_cash"]==395 and trace[6]["free_for_trade"]==0
    assert book.totals()["withdrawable"]==0 and end_value(book)==395
    assert ("new" in book.orders)==enabled
    return dict(case=s.id,scope="B2 staged settlement",cash=book.totals()["free_for_trade"],
                economic=end_value(book),net_in=400,shares=0,paid=0,fee=5,
                availability="trade_only_with_explicit_permission",residual=0),trace


def reconcile():
    bounds,trace,exceptions=[],[],[]
    for args in ((500,0),(505,5),(220,1)):
        row,events=normal_link(*args)
        bounds.append(row)
        trace.extend(events)
    for permitted in (False,True):
        row,events=sale_scope(permitted)
        bounds.append(row)
        trace.extend(events)
    for case in registered():
        if case.id not in NORMAL and case.id not in ABNORMAL:
            continue
        machine,events=record_run(case)
        trace.extend(events)
        state=summarize(machine)
        if case.id in NORMAL:
            assert all(state[k]==v for k,v in NORMAL[case.id].items())
            bounds.append(dict(case=case.id,scope="independent_B2_endpoint_control",cash=state["free_base"],
                               economic=state["economic_value"],shares=state["etf"]+state["fund"],
                               fee=state["fees"],available_to_trade=state["free_for_trade"],
                               withdrawable=state["withdrawable"],receivable=state["receivable"],
                               held_cash=state["held_settlement_cash"],residual=0))
        else:
            snapshot=machine.snapshot()
            exceptions.append(dict(case=case.id,phase="B2_only",states="|".join(x["result"] for x in events),
                                   open_orders=sum(o.status not in ("filled","canceled","rejected")
                                                   for o in snapshot.orders.values()),
                                   cash_held=state["order_locked"],receivable=state["receivable"],
                                   payable=state["payable"],pending=len(machine.pending),alerts=len(machine.alerts),
                                   economic=state["economic_value"]))
    return bounds,trace,exceptions
