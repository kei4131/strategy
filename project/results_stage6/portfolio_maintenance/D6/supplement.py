"""Targeted supplementary verification with explicit synthetic external messages."""
import argparse
from dataclasses import replace
from pathlib import Path

from project.stage6.portfolio_maintenance.b1.contract import Authority,Tool
from project.stage6.portfolio_maintenance.b1.planner import make_plan
from project.stage6.portfolio_maintenance.b2.scenarios import Scenario
from project.stage6.portfolio_maintenance.c1.run import csv_write
from project.stage6.portfolio_maintenance.c3a.market import load_market
from project.stage6.portfolio_maintenance.c3b.engine import schedule
from project.stage6.portfolio_maintenance.d6.scenarios import matrix,tape
from project.stage6.portfolio_maintenance.c3a.replay import sale_scope
from project.stage6.portfolio_maintenance.c3a.funding import Wallet
from project.stage6.portfolio_maintenance.c3a.trading import Fee
from project.stage6.portfolio_maintenance.c3b.allocation import preflight
from project.stage6.portfolio_maintenance.c3b.mechanism import SellPermit
from project.stage6.portfolio_maintenance.d6.ledger import D6Ledger
from project.stage6.portfolio_maintenance.d6.test_d6 import case
from project.stage6.portfolio_maintenance.state import Cash,Position,Q,State,Target


class CancellationLedger(D6Ledger):
    def active_request(self, risk, month, week):
        if self.i==5:
            self.forecast.pop(7,None)
            self.event("confirmed_plan_cancellation",arrival_session=7,economic_cash_change=0)
        super().active_request(risk,month,week)


def cases():
    s=Scenario("D6-reauthorization","expired versus independently submitted new grant",
               expected=dict(free_base=795,economic_value=995,etf=100))
    s.authority(cap=205,grant="old",expires=4)
    s.add("reserve",grant="old",order="old",code="ETF",side="buy",size=100,
          amount=205,price_cap=2,fee_buffer=5,at=5,result="rejected")
    s.authority(cap=205,grant="new")
    s.order(oid="authorized",grant="new",size=100,price=2,fee=5)
    s.execution(oid="authorized",session=10)
    s.settle(pay=205,units=100,session=10)
    ledger,trace=s.run()
    yield dict(scenario="independent_new_grant",state=trace[2][0].status,
               end_value=ledger.snapshot().totals()["economic_value"],orders=len(ledger.snapshot().orders))

    historical,*_=load_market()
    checked=0
    for c in matrix():
        slice_=[p for p in historical if c.window[0]<=str(p.day)<=c.window[1]]
        dates_only=[replace(p,common=True) for p in slice_]
        assert schedule(c,slice_)==schedule(c,dates_only),c.id
        checked+=1
    yield dict(scenario="cash_schedule_calendar_audit",state="no_halt_changes_known_scheduled_amount",
               historical_paths=checked)
    c,*_=case("equity-up")
    for label,eq,bond in (("gradual_up",Q(".04"),Q(0)),("gradual_down",Q("-.018"),Q(0)),
                          ("gradual_joint_drawdown",Q("-.018"),Q("-.01"))):
        trajectory=tape([(Q(1),Q(1))]*4+[(1+eq*i,1+bond*i) for i in range(1,31)])
        ledger=D6Ledger(replace(c,id=label),trajectory,{},[],{},{},{})
        rows,events,demands,_=ledger.run()
        sales=sum(r["sells"] for r in rows)
        if eq<0:
            assert sales==0
        yield dict(scenario=label,state="synthetic_persistent_market_move",
                   valuations=len(rows),sales=sales,buy=sum(r["buys"] for r in rows),
                   end_value=rows[-1]["value"],end_equity=rows[-1]["equity"],residual=max(r["residual"] for r in rows))
    name="cost_recheck_after_irrevocable_sale"
    c,p,a,f,x=case("equity-up")
    c=replace(c,initial=5000,fee=Fee(floor=Q(3)),policy=replace(c.policy,complete_cost=Q(".004")))
    p[8]=replace(p[8],opens={"D":Q(2),"B":Q(".20"),"G":Q(1)})
    rows,e,_,_=D6Ledger(c,p[:9],{},[],a,f,x).run()
    demand=[z for z in e if z["state"]=="filled" and z["need"]]
    assert len(demand)==1 and demand[0]["gross"]==1000 and demand[0]["paid"]==997
    assert any(z.get("reason")=="buy_recheck:whole_demand_cost" for z in e)
    for z in e:
        if z.get("need") and z["state"] in ("filled","cost_recheck","paused_before_trade","active_lane_manual_review"):
            yield dict(scenario=name,**z,value_at_end=rows[-1]["value"])
    c,p,_,fallback,x=case("cancelled-flow")
    a=CancellationLedger(c,p[:8],{},[],{},fallback.copy(),x)
    rows,events,_,_=a.run()
    assert rows[-1]["cash_flow_net"]==2000 and any(z["state"]=="confirmed_plan_cancellation" for z in events)
    for z in events:
        if z["state"] in ("waiting","confirmed_plan_cancellation","wait_review","temporarily_no_candidate"):
            yield dict(scenario="known_cancellation_before_due",**z)
    vis,proceeds=sale_scope(False)
    h={"D":Q(900),"B":Q(0)}
    p={"D":Q(1),"B":Q(100)}
    permit=SellPermit(frozenset({("D","sell")}),Q(500),5,purpose="risk_reduction",reuse=False)
    reason,positions,_=preflight(h,p,dict.fromkeys(p,Q(".5")),Wallet(),0,Fee(),
                                  dict.fromkeys(p,100),"R2",permit,purpose="risk_reduction")
    assert positions[0][1]==400 and proceeds[-1]["result"]=="rejected"
    yield dict(scenario="independent_reduction",state=reason,planned_sale=400,
               settlement_fixture_value=vis["economic"],use_of_proceeds=proceeds[-1]["result"])
    portfolio=State(tuple(Position(a,h,1) for a,h in (("D",400),("G",100),("B",500),("F",0))),
                    (Cash("existing","old",40),Cash("deposit","received",200)))
    weights=Target((("D",Q(".4")),("G",Q(".1")),("B",Q(".3")),("F",Q(".2"))))
    instruments=tuple(Tool(a,a,"ETF",step=Q(100),commission_floor=Q(5)) for a in ("D","G","B"))+(
        Tool("F","synthetic-fund","fund",step=Q(1),minimum=Q(10),buy_fee=Q(".01")),)
    for method in ("R1","R2","R3"):
        plan=make_plan(portfolio,weights,instruments,Authority(230,True),method)
        projection=plan.projection
        assert projection and projection.residual==0 and projection.paid<=230
        assert projection.total+projection.fees+projection.price_loss==1240
        for ticket in projection.tickets:
            yield dict(scenario="four_asset_mixed",state=plan.status,method=method,asset=ticket.asset,
                       gross=ticket.gross,paid=ticket.cash,direct_cost=ticket.cost,
                       end_value=projection.total,end_free=projection.free,residual=projection.residual)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    csv_write(parser.parse_args().output,list(cases()))
