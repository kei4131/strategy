"""Data admission, exact cash and share accounting, and execution hand checks."""
from dataclasses import replace
from datetime import date,timedelta
from types import SimpleNamespace
import unittest

from ..c1.metrics import summarize
from ..state import Q
from .funding import Wallet
from .ledger import Case,legal_capacity,simulate
from .market import Point,load_market
from .policy import extra_needed,monitor,timing
from .replay import reconcile
from .trading import Fee,plan_orders


def toy(prices, blocked=()):
    matrix=[(p,Q(10)) if not isinstance(p,tuple) else p for p in prices]
    return tuple(Point(date(2000,1,1)+timedelta(days=i),
                       {} if i in blocked else {"D":Q(p),"B":Q(b)},
                       {"D":Q(p),"B":Q(b)},i not in blocked)
                 for i,(p,b) in enumerate(matrix))


class ShareContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.market=load_market()

    def test_archive_quote_is_raw_not_total_return_level(self):
        points,splits,events,missing,_=self.market
        self.assertEqual((len(points),len(missing),len(events)),(1910,2,5))
        self.assertEqual(splits[(date(2021,10,25),"D")],2)
        raw=next(p for p in points if p.day==date(2021,10,25))
        self.assertEqual(raw.opens["D"],Q(".870"))
        self.assertEqual(raw.marks["D"],Q(".801"))

    def test_exact_fee_and_trade_threshold(self):
        fee=Fee(Q(".0003"),Q(5),Q(".0002"))
        self.assertEqual(fee.amounts(0,Q(1)),(0,0,0))
        self.assertEqual(fee.amounts(100,Q(2)),(200,5,Q(".04")))
        for amount,fill in ((Q("204.99"),False),(Q("205.04"),True)):
            w=Wallet()
            w.add("x",amount,"arrival",[("D","buy")])
            orders,_=plan_orders({"D":Q(0)},{"D":Q(2)},{"D":Q(1)},w,0,fee,"R2")
            self.assertEqual(bool(orders),fill)

    def test_50_and_100_accumulate_without_losing_cash(self):
        c=Case("acc",50,"T2")
        r,j,_=simulate(c,toy([1]*8),{},[],schedule={2:Q(50),4:Q(100)})
        self.assertEqual(r[1]["free"],50.)
        self.assertEqual(r[2]["locked"],0.)
        self.assertEqual(r[5]["D_shares"],"100")
        self.assertEqual(r[-1]["cash_flow_net"],200.)
        self.assertEqual(r[-1]["value"],200.)
        self.assertEqual(r[-1]["fee"],0)
        self.assertTrue(all(row["residual"]==0 for row in r))
        self.assertTrue(any(x["state"]=="no_legal_order" for x in j))

    def test_fees_enter_twr_and_denominator(self):
        c=Case("fees",1000,"T3",Fee(floor=Q(5)))
        r,j,_=simulate(c,toy([1]*4),{},[],schedule={})
        self.assertGreater(sum(row["fee"] for row in r),0)
        end=r[-1]
        self.assertEqual(end["value"],1000-sum(row["fee"] for row in r))
        self.assertAlmostEqual(end["nav"]-1,end["value"]/1000-1)
        self.assertAlmostEqual(end["equity"],int(end["D_shares"])/end["value"])
        stats,_=summarize(r,c)
        self.assertAlmostEqual(stats["investment_gain"],-sum(row["fee"] for row in r))

    def test_split_conserves_held_value(self):
        c=Case("split",400,"T2")
        points=toy([1,1,1,".5",".5"])
        r,j,_=simulate(c,points,{(points[3].day,"D"):Q(2)},[],schedule={})
        self.assertEqual(r[3]["value"],r[2]["value"])
        self.assertEqual(Q(r[3]["D_shares"]),2*Q(r[2]["D_shares"]))
        self.assertEqual(len([x for x in j if x["state"]=="split"]),1)

    def test_distribution_once_with_record_date_and_no_external_n(self):
        c=Case("dividend",2000,"T2")
        p=toy([(Q(1),Q(x)) for x in (10,10,10,9,9,9)])
        dividend=SimpleNamespace(record_date=p[2].day,ex_date=p[3].day,pay_date=p[5].day,
                                 event_id="bond-cash",per_old_share=1)
        r,j,_=simulate(c,p,{},[(dividend,"synthetic","")],schedule={})
        self.assertEqual(r[3]["receivable"],100.)
        self.assertEqual(r[5]["receivable"],0.)
        self.assertEqual(r[5]["cash_flow_net"],2000.)
        self.assertEqual(r[5]["value"],r[2]["value"])
        self.assertEqual(len([e for e in j if e["state"]=="dividend_accrued"]),1)

    def test_blocked_quote_delays_and_future_price_does_not_size(self):
        c=Case("clock",400,"T2")
        a=toy([1,1,1,1],blocked=(1,))
        b=toy([1,1,3,1],blocked=(1,))
        ra,ja,_=simulate(c,a,{},[],schedule={})
        rb,jb,_=simulate(c,b,{},[],schedule={})
        self.assertEqual(ra[:2],rb[:2])
        self.assertEqual([x for x in ja if x["date"]==a[0].day],
                         [x for x in jb if x["date"]==b[0].day])
        self.assertEqual(ra[2]["buys"],1)
        self.assertEqual(rb[2]["buys"],0)
        self.assertTrue(any(e["state"]=="price_budget_rejected" for e in jb))

    def test_fixed_fees_break_scale_invariance(self):
        lo=Case("lo",1000,"T1",fraction=True)
        p=toy([1]*5)
        a,*_=simulate(lo,p,{},[],schedule={2:Q(100)})
        b,*_=simulate(replace(lo,initial=2000),p,{},[],schedule={2:Q(200)})
        self.assertTrue(all(x["nav"]==y["nav"] and x["l1"]==y["l1"] for x,y in zip(a,b)))
        lo=replace(lo,fraction=False,fee=Fee(floor=Q(5)))
        a,*_=simulate(lo,p,{},[],schedule={})
        b,*_=simulate(replace(lo,initial=2000),p,{},[],schedule={})
        self.assertNotEqual(a[-1]["nav"],b[-1]["nav"])


class Authorization(unittest.TestCase):
    def test_distinct_scopes_expiry_and_no_repeated_commitment(self):
        w=Wallet()
        w.add("old",Q(100),"deposit",[("D","buy")],expiry=2)
        old=w.reserve("D",1,Q(100))
        w.add("other",Q(200),"deposit",[("B","buy")])
        self.assertIsNone(w.reserve("D",1,Q(1)))
        self.assertFalse(w.pay("B",1,old,Q(1)))
        self.assertFalse(w.pay("D",3,old,Q(1)))
        w.release(old)
        self.assertEqual(w.budget(["D"],3),0)
        self.assertEqual(w.budget(["B"],3),200)
        self.assertEqual(w.total,300)

    def test_unauthorized_and_locked_cash_isolated(self):
        w=Wallet()
        w.add("dividend",Q(100),"distribution",[])
        w.add("eligible",Q(50),"deposit",[("D","buy")])
        tags=w.reserve("D",0,Q(50))
        self.assertEqual(w.total,150)
        self.assertEqual(w.locked,50)
        self.assertEqual(w.budget(["D"],0),0)
        self.assertTrue(w.pay("D",0,tags,Q(45)))
        self.assertEqual(w.total,105)

    def test_internal_trigger_with_no_total_equity_change(self):
        w={"D":Q(".4"),"G":Q(".1"),"B":Q(".5")}
        m=monitor({"D":Q(300),"G":Q(200),"B":Q(500)},w,Q(1000))
        self.assertEqual(m.equity_signed,0)
        self.assertEqual(m.internal,Q(".2"))
        self.assertEqual(m.triggers(Q(".05")),("sleeve","internal"))

    def test_funding_wait_uses_known_plan_and_real_lots(self):
        case=Case("wait",1000,"T4")
        h={"D":Q(600),"B":Q(40)}
        p={"D":Q(1),"B":Q(10)}
        v={"D":Q(600),"B":Q(400)}
        w=Wallet()
        m=monitor(v,case.weights,Q(1000))
        gap=extra_needed(v,case.weights,Q(1000),Q(".05"))
        self.assertEqual(gap,Q(1000,11))
        now,later=legal_capacity(case,h,p,case.weights,w,0,0,Q(200))
        self.assertFalse(now or later)  # bond lots cost 1000 here
        self.assertEqual(timing("G",m,0,200,gap,now,later,0),"insufficient_forecast_candidate")
        h,p={"D":Q(600),"B":Q(400)},{"D":Q(1),"B":Q(1)}
        now,later=legal_capacity(case,h,p,case.weights,w,0,0,Q(200))
        self.assertTrue(later)
        self.assertEqual(timing("G",m,0,200,gap,now,later,0),"capacity_wait")
        self.assertEqual(w.total,0)
        self.assertEqual(timing("G",m,0,0,gap,False,False,1),"no_known_cash_candidate")
        self.assertEqual(timing("F",m,0,0,gap,False,False,1),"fixed_wait")
        self.assertEqual(timing("F",m,0,0,gap,False,False,5),"expired_candidate")

    def test_b1_b2_equivalence_and_exceptions(self):
        cases,events,exceptions=reconcile()
        self.assertEqual(len(cases),10)
        self.assertTrue(all(x["residual"]==0 for x in cases))
        self.assertTrue(any(e["result"]=="duplicate" for e in events))
        self.assertTrue(any(x["open_orders"] for x in exceptions))
        self.assertTrue(any(x["alerts"] for x in exceptions))

    def test_intent_candidate_not_completed_rebalance(self):
        c=Case("read",2000,"T4",sell="F",lag=2)
        p=toy([1,1,1,3,3,3],blocked=(4,5))
        r,j,w=simulate(c,p,{},[],schedule={})
        self.assertTrue(any(x["state"]=="severe_candidate" for x in w))
        self.assertTrue(any(x["state"]=="right_censored" for x in j))
        self.assertEqual(sum(x["sells"] for x in r),0)
