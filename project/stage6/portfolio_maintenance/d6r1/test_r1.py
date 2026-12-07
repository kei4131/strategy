"""Counterexamples and injected violations for D6-R1."""
from copy import deepcopy
from dataclasses import replace
from datetime import date
import unittest

from ..c3a.trading import Fee
from ..c3a.policy import monitor
from ..d6.ledger import D6Ledger
from ..d6.policy import Costs,Q
from ..d6.scenarios import DEFAULT,PLAIN
from ..d6.test_d6 import case
from .ledger import FeeGrant,RevisedLedger,single
from .audit import audit,FAIL,UNKNOWN,PASS,NA
from .run import external_example


def wait_replay():
    c,p,*_=case("affordable-arrival")
    result=[]
    for mode in ("upgrade","cancellation","expiry","recovery"):
        for label,klass in (("D6",D6Ledger),("R1",RevisedLedger)):
            pol=replace(c.policy,days=2)
            params={"cancellations":{5:(6,)} if mode=="cancellation" else {}} if label=="R1" else {}
            book=klass(replace(c,policy=pol),p,{},[],actual={},forecast={6:Q(500)},**params)
            book.held={"D":Q(1000),"B":Q(1000)}
            book.cash.cash.clear()
            book.wait_from=3 if mode=="expiry" else 4
            book.filled_today=0
            price={"upgrade":Q(2),"cancellation":Q("1.4"),"expiry":Q("1.4"),"recovery":Q(1)}[mode]
            book.marks={"D":price,"B":Q(1)}
            book.i=5
            book.p=p[5]
            book.open_ok=True
            sig,prices=book.signature()
            book.gate.record(4,sig+("ordinary",),prices)
            book.active_request(monitor({a:n*book.marks[a] for a,n in book.held.items()},
                                        book.case.weights,book.total(book.marks)),True,True)
            result.append(dict(engine=label,event=mode,session=5,gate_open=False,wait_after=book.wait_from,
                               events="|".join(x["state"] for x in book.actions),
                               reason=next((x.get("reason") for x in book.actions if "reason" in x),""),
                               orders=len(book.orders)))
    return result


def simulated(name="equity-up",**options):
    c,p,a,f,x=case(name)
    book=RevisedLedger(replace(c,**options),p,{},[],a,f,x)
    rows,events,needs,_=book.run()
    scored=[dict(row,risk_sleeve=r["sleeve"],**before)
            for row,r,before in zip(rows,book.risk_observations,book.preflow,strict=True)]
    return book,scored,events,needs


class RevisionTests(unittest.TestCase):
    def test_ticket_and_whole_checks_are_independent(self):
        for ticket,complete,expect in ((Q(5),Q(5),(True,True)),
            (Q(11),Q(5),(False,True)),(Q(5),Q(11),(True,False)),
            (Q(11),Q(11),(False,False))):
            self.assertEqual((single(Q(1000),ticket,DEFAULT,None,False)=="ordinary",
                              Costs().allowed(complete,Q(1000),Q(".01"))),expect)

    def test_threshold_equality_and_explicit_grant(self):
        p=DEFAULT
        g=FeeGrant("only-sale","sale",frozenset({"D"}),4)
        self.assertEqual(single(Q(1000),Q(5),p,None,False),"ordinary")
        self.assertEqual(single(Q(1000),Q(10),p,None,True),"requires_exception")
        self.assertEqual(single(Q(1000),Q(10),p,g,True),"exception")
        self.assertEqual(single(Q(1000),Q(10),p,g,False),"requires_exception")
        self.assertEqual(single(Q(1000),Q(11),p,g,True),"hard_limit")
        self.assertEqual(single(Q(1000),Q(99),PLAIN,None,False),"ordinary")
        self.assertFalse(g.allows("followup","D",4))
        self.assertFalse(g.allows("sale","D",5))

    def test_waiting_updates_before_closed_gate(self):
        rows=wait_replay()
        for row in rows:
            self.assertEqual(row["orders"],0)
            if row["engine"]=="R1" or row["event"]=="recovery":
                self.assertIsNone(row["wait_after"])
            else:
                self.assertIsNotNone(row["wait_after"])

    def test_unknown_and_delayed_demand_do_not_restart_sale(self):
        for case_id in ("unknown","halting","settle-denied"):
            book,rows,e,needs=simulated(case_id)
            sales=[x for x in e if x["state"]=="filled" and x["side"]=="sell"]
            self.assertLessEqual(len(sales),1)
            if case_id=="unknown":
                self.assertTrue(needs[0]["state"].startswith("right_censored"))

    def test_open_price_cost_change_and_actual_sale_preserved(self):
        c,p,a,f,x=case("equity-up")
        c=replace(c,initial=5000,fee=Fee(floor=Q(3)),
                  policy=replace(c.policy,soft=Q(".01"),hard=Q(".01")))
        p[8]=replace(p[8],opens={"D":Q(2),"B":Q(".20"),"G":Q(1)})
        book=RevisedLedger(c,p[:9],{},[],a,f,x)
        _,events,needs,_=book.run()
        self.assertEqual([z["side"] for z in events if z["state"]=="filled" and z["need"]],["sell"])
        self.assertEqual(needs[0]["state"],"buy_recheck:single_ticket_cost")
        self.assertEqual(book.demand_costs[0]["actual_direct"],3)

    def test_external_confirmed_overage_kept(self):
        record=external_example()[0]
        self.assertEqual(record["fee"],13)
        self.assertGreater(record["alerts"],0)

    def test_independent_fault_injections(self):
        book,rows,events,needs=simulated()
        def check(ev=events, ns=needs, time=book.wait_proof, p=book.case.policy):
            return {name for name,status,_,_ in audit(rows,ev,ns,book.demand_costs,book.proof,
                    time,book.grants,p) if status==FAIL}
        self.assertFalse(check())
        e=deepcopy(events)
        z=next(r for r in e if r["state"]=="filled" and r.get("need") and r["side"]=="buy")
        z["fee"]=Q(50)
        s=next(iter(z["draws_json"]))
        other="separate-demand/D"
        for field in ("draws_json","reservation_json","source_after_json"):
            z[field][other]=z[field].pop(s)
        self.assertTrue({"single_fee","cross_demand","economic_reconciliation"}<=check(ev=e,p=DEFAULT))
        n=deepcopy(needs)
        n[0]["end"]=rows[0]["date"]
        self.assertIn("restoration",check(ns=n))
        w=[dict(case="bad",session=6,date=date(2001,1,9),fresh=True,severity="severe",
                start=5,deadline=8,cancelled=False,exit="")]
        self.assertIn("wait_exit",check(time=w))

    def test_independent_missing_evidence_and_no_fee_contract(self):
        book,rows,events,needs=simulated()
        z=next(e for e in events if e["state"]=="filled")
        minimal={k:v for k,v in z.items() if k!="session"}
        chosen=[minimal]+[e for e in events if e is not z]
        checks=audit(rows,chosen,needs,book.demand_costs,book.proof,book.wait_proof,book.grants,book.case.policy)
        self.assertTrue(any(name=="authority" and status==UNKNOWN for name,status,*_ in checks))
        self.assertTrue(any(name=="single_fee" and status==NA for name,status,*_ in checks))
