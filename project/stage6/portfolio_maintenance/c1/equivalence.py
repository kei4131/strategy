"""Independent normal-path comparison at common continuous/B2 precision."""
from ..b2.scenarios import Scenario, opening
from .ledger import Book, close, execute, path
from .market import synthetic
from .protocol import Case


def checks():
    result = []
    for name, fee in (("EV0",0),("EV5",5)):
        principal, payment = 100.,200+fee
        clock = synthetic("b2_equivalence", [(0.,)]*3, assets=("dividend",))
        case = Case(name,"S_EQ",clock,("1","0"),principal,"none",("0","1"))
        schedule = {clock.calendar[1]:payment}
        rows,flows,_ = path(case,"L1",scheduled=schedule)
        s = Scenario(name,"Exact-price confirmation", opening(cash=100))
        s.add("deposit", amount=payment)
        s.authority(cap=payment)
        s.order(price=2,fee=fee)
        s.execution(price=2,fee=fee,session=2)
        s.settle(pay=payment,units=100,session=2)
        b2,_ = s.run()
        actual = b2.snapshot()
        b2funds = actual.totals()
        observed = next(r for r in rows if r['executed'])
        if fee:
            # Fee earmarked from explicitly approved gross payment, outside the zero-cost path.
            funded = Book((0.,),payment,principal,0.,0.,0.)
            ideal = execute(funded,(200,0),maximum=payment,fee=fee)
            observed = dict(dividend_value=ideal.holdings[0],free=ideal.free,value=ideal.total,
                            strategic=ideal.strategic,cash_flow_net=principal+payment,
                            decision_date=clock.calendar[1],date=clock.calendar[2])
        b2_new_flow = sum(o.event["amount"] for o in b2.history
                          if o.event["kind"] == "deposit" and o.status == "applied")
        # The ideal book earmarks original cash as strategic; B2 classifies the
        # same unspent 100 as free. Compare both available and total cash explicitly.
        matched = {
            "same_shares": close(float(actual.holdings("ETF")),observed["dividend_value"]/2),
            "same_order_cash": close(float(b2funds["free_base"])-principal,observed["free"]),
            "same_total_cash": close(float(b2funds["free_base"]),observed["free"]+observed["strategic"]),
            "same_economic": close(float(b2funds["economic_value"]),observed["value"]),
            "same_net_contribution": close(principal+b2_new_flow,observed["cash_flow_net"]),
            "same_fees": close(float(actual.fills["fill"].fee),fee),
        }
        assert flows[0]["status"] == "confirmed" and len(b2.pending) == 0
        assert actual.fills["fill"].settlement(actual.orders["o"]) == "complete"
        result.append(dict(case=name,quantity=observed["dividend_value"]/2,
                           scoped_available_cash=observed["free"],
                           cash_total=observed["free"]+observed["strategic"],fees=fee,
                           economic=observed["value"],net_contributed=observed["cash_flow_net"],
                           execution_clock="next_observable_endpoint",
                           b2_phase="confirmed_settled",max_abs_residual=max(map(abs,matched.values())),
                           **matched))
    return result
