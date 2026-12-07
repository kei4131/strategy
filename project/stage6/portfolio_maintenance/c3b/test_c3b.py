"""Independent tests for lifecycle, trading gates and bounded feasibility."""
from dataclasses import replace
from datetime import date,timedelta
import unittest

from ..state import Q
from ..c3a.funding import Wallet
from ..c3a.market import Point
from ..c3a.trading import Fee
from ..c1.metrics import summarize
from .allocation import budget_orders,fee_ratio,oracle,preflight,quote
from .engine import Case,simulate,schedule
from .mechanism import Gate,SellPermit,waiting_choice


def tape(drifts,blocked=()):
    base=date(2000,1,3)
    return [Point(base+timedelta(days=i*7),{} if i in blocked else {"D":Q(d),"B":Q(b),"G":Q(1)},
                  {"D":Q(d),"B":Q(b),"G":Q(1)},i not in blocked)
            for i,(d,b) in enumerate(drifts)]


def bridge_market():
    return tape([(1,1)]*3+[(2,1)]*18)


class B0(unittest.TestCase):
    def test_gate_severe_is_not_a_repeat_permission(self):
        gate=Gate()
        gate.record(0,("cash0","owned"),(Q(100),))
        self.assertTrue(all(not gate.eligible(i,("cash0","owned"),(Q(100),)) for i in range(1,21)))
        self.assertTrue(gate.eligible(21,("cash0","owned"),(Q(100),)))
        self.assertFalse(gate.eligible(5,("cash0","owned"),(Q(100),),active="old"))

    def test_resources_and_substantive_price_reopen_only_after_cooldown(self):
        g=Gate()
        g.record(0,(100,),(Q(100),))
        self.assertFalse(g.eligible(4,(200,),(Q(80),)))
        self.assertTrue(g.eligible(5,(200,),(Q(100),)))
        self.assertFalse(g.eligible(5,(100,),(Q(102),)))
        self.assertTrue(g.eligible(5,(100,),(Q(105),)))
        self.assertTrue(g.eligible(7,(100,"new_tool"),(Q(100),)))

    def test_reduce_risk_is_separate_from_dual_leg(self):
        h={"D":Q(900),"B":Q(0)}
        p={"D":Q(1),"B":Q(100)}
        w={"D":Q(".5"),"B":Q(".5")}
        lot=dict(D=100,B=100)
        wallet=Wallet()
        permit=SellPermit(frozenset({("D","sell")}),Q(500),5,reuse=True)
        stat,sales,_=preflight(h,p,w,wallet,0,Fee(),lot,"R2",permit)
        self.assertTrue(stat.startswith("no_followup_candidate"))
        self.assertEqual(sales,())
        rr=replace(permit,purpose="risk_reduction",reuse=False)
        status,sales,_=preflight(h,p,w,wallet,0,Fee(),lot,"R2",rr,purpose="risk_reduction")
        self.assertEqual(status,"separate_risk_reduction")
        self.assertEqual(sales[0][1],400)
        self.assertFalse(rr.accepts(sales,h,6,"risk_reduction"))
        self.assertFalse(rr.accepts(sales,h,0,"rebalance"))

    def test_preflight_blocks_sell_when_next_leg_unaffordable(self):
        p=tape([(1,100)]*5+[(3,100)]*40)
        r,j,n,c=simulate(Case("scarce",2000,flows="none",active="F",fee=Fee()),p,{},[])
        self.assertGreater(c["severe_warnings"],20)
        self.assertLess(c["active_reviews"],c["severe_warnings"])
        self.assertGreater(c["temporarily_no_candidate"],0)
        self.assertEqual(sum(x["sells"] for x in r),0)
        self.assertFalse(n)

    def test_deposit_can_reopen_an_unreachable_case(self):
        p=tape([(1,10)]*3+[(3,10)]*22)
        case=Case("resource",2000,active="F",fee=Fee())
        r,j,n,c=simulate(case,p,{},[],actual={18:Q(1500)})
        self.assertGreater(c["temporarily_no_candidate"],0)
        self.assertTrue(any(x["state"]=="filled" and x.get("asset")=="B" and x["date"]>p[18].day for x in j))
        self.assertEqual(r[-1]["cash_flow_net"],3500)

    def test_same_demand_survives_delayed_receipt_and_completes(self):
        p=bridge_market()
        r,j,n,c=simulate(Case("settle",2000,active="F",fee=Fee(),lag=5),p,{},[],actual={})
        self.assertGreater(c["blocked_duplicate"],0)
        self.assertEqual(len(n),1)
        self.assertEqual(n[0]["state"],"completed")
        fills=[e for e in j if e.get("need") and e["state"]=="filled"]
        self.assertEqual([e["side"] for e in fills],["sell","buy"])
        self.assertEqual(fills[0]["need"],fills[1]["need"])
        receipt=next(e for e in j if e.get("origin")=="sale")
        self.assertLess(fills[0]["date"],receipt["date"])
        self.assertLess(receipt["date"],fills[1]["date"])
        self.assertTrue(any(x["receivable"]>0 for x in r))

    def test_receipt_without_reuse_permission_stays_outside_budget(self):
        c=Case("locked",2000,active="F",fee=Fee(),lag=2,release_permission=False)
        r,j,n,count=simulate(c,bridge_market()[:11],{},[],actual={})
        self.assertEqual(sum(x["sells"] for x in r),1)
        self.assertEqual(r[-1]["eligible"],0)
        self.assertGreater(r[-1]["free"],0)
        self.assertEqual(n[-1]["state"],"right_censored_await_permission")
        self.assertTrue(any(q.get("origin")=="sale" and q["state"]=="cash_not_authorized" for q in j))

    def test_unknown_order_keeps_original_demand_only(self):
        r,j,n,c=simulate(Case("unknown",2000,active="F",fee=Fee()),bridge_market(),{},[],
                         actual={},faults={4:"unknown"})
        self.assertEqual(n[-1]["state"],"right_censored_manual_review")
        self.assertEqual(c["demand_created"],1)
        self.assertEqual(sum(x["sells"] for x in r),0)
        self.assertEqual(c["unknown_quarantine"],1)

    def test_partial_fill_can_leave_risk_outside(self):
        c=Case("partial",2000,active="F",partial=Q(".4"),fee=Fee())
        r,j,n,k=simulate(c,bridge_market(),{},[],actual={})
        self.assertTrue(any(x["state"]=="filled_still_outside" for x in n))
        self.assertGreater(sum(x["sells"] for x in r),0)

    def test_waits_distinguish_forecast_and_actual_budget(self):
        k=dict(severe=False,elapsed=1,forecast=200)
        self.assertEqual(waiting_choice("F",forecast_works=False,**k),"fixed_wait")
        self.assertEqual(waiting_choice("G",forecast_works=True,**k),"capacity_wait")
        self.assertEqual(waiting_choice("G",forecast_works=False,**k),"review")
        k["severe"]=True
        self.assertEqual(waiting_choice("F",forecast_works=True,**k),"review")


class B1B5(unittest.TestCase):
    def test_total_can_buy_lot_while_target_budget_cannot(self):
        w={"D":Q(".5"),"B":Q(".5")}
        r,n,both=oracle({"D":Q(1),"B":Q(10)},w,{"D":100,"B":100},Q(1500),Fee())
        self.assertGreater(both,0)
        self.assertLessEqual(Q(1000),1500)
        self.assertGreater(Q(1000),750)
        self.assertGreater(r[0],0)

    def test_oracle_can_find_candidate_missing_from_r2(self):
        w={"D":Q(".5"),"B":Q(".5")}
        p={"D":Q(1),"B":Q(1)}
        a,n,b=oracle(p,w,{"D":100,"B":100},Q(100),Fee())
        wallet=Wallet()
        wallet.add("base",Q(100),"external",[(x,"buy") for x in w])
        x,status=quote(dict.fromkeys(w,Q(0)),p,w,wallet,0,Fee(),{"D":100,"B":100},"R2")
        self.assertEqual(a[0],1)
        self.assertEqual(n,3)
        self.assertEqual(x,[])

    def test_lower_unit_counterfactual_uses_same_price_and_economics(self):
        market=tape([(1,10)]*6)
        a=Case("lots",1500,fee=Fee())
        r,*_=simulate(a,market,{},[],actual={})
        t,*_=simulate(replace(a,lot_b=10),market,{},[],actual={})
        self.assertEqual(r[-1]["B_shares"],"0")
        self.assertGreater(Q(t[-1]["B_shares"]),0)
        self.assertEqual(r[-1]["value"],t[-1]["value"])
        self.assertTrue(all(Q(row["B_shares"])%10==0 for row in t))

    def test_arithmetic_fee_gate_budget_and_net_nav(self):
        f=Fee(floor=Q(5))
        c=Case("cost",1000,fee=f)
        p=tape([(1,1)]*5)
        r,*_=simulate(c,p,{},[],actual={})
        q,*_=simulate(replace(c,fee_limit=Q(".005")),p,{},[],actual={})
        self.assertEqual(sum(x["fees"] for x in r),10)
        self.assertEqual(r[-1]["nav"],.99)
        self.assertEqual(q[-1]["nav"],1.)
        self.assertEqual(fee_ratio([("D",100,100,5,0)]),Q(".05"))
        result,_=summarize(r,c)
        self.assertEqual(result["investment_gain"],-10.)

    def test_allocation_cannot_reuse_reserved_source(self):
        wallet=Wallet()
        wallet.add("onlyD",Q(100),"external",[("D","buy")])
        wallet.add("onlyB",Q(100),"external",[("B","buy")],expiry=0)
        plan=budget_orders([("D",100,100,0,0),("D",100,100,0,0),("B",100,100,0,0)],wallet,0)
        self.assertEqual(len(plan),2)
        self.assertEqual(wallet.locked,200)

    def test_calendar_change_keeps_flows_and_does_not_use_future_price(self):
        p=tape([(1,1)]*5)
        p[1]=replace(p[1],opens={"D":Q(1),"B":Q(1)},common=False)
        c=Case("calendar",1000,fee=Fee())
        r,j,*_=simulate(c,p,{},[],actual={3:Q(100)})
        t,k,*_=simulate(replace(c,calendar="related"),p,{},[],actual={3:Q(100)})
        self.assertEqual([x["flow_in"] for x in r],[x["flow_in"] for x in t])
        self.assertEqual(r[1]["buys"],0)
        self.assertGreater(t[1]["buys"],0)

    def test_irregular_future_changes_do_not_change_prefix(self):
        c=Case("irr",2000,active="G",flows="irregular",fee=Fee())
        p=bridge_market()
        r,j,*_=simulate(c,p,{},[],actual={7:Q(100)})
        a,k,*_=simulate(c,p,{},[],actual={7:Q(900)})
        self.assertEqual(r[:7],a[:7])
        self.assertEqual([x for x in j if x["date"]<p[7].day],[x for x in k if x["date"]<p[7].day])

    def test_pareto_excludes_unestablished_sleeve_and_tracks_tradeoffs(self):
        from .run import pareto
        a=dict(case="scale-3000-lot10",first_all_sleeves="date",l1_mean=.1,
               total_cost=30,filled=20,mean_free_weight=.1)
        b=dict(a,case="alloc-R0",first_all_sleeves=None,total_cost=0,filled=0)
        c=dict(a,case="alloc-R1",l1_mean=.2,total_cost=10,filled=10)
        d=dict(a,case="alloc-R5",total_cost=40,filled=30)
        out={r["case"]:r for r in pareto([a,b,c,d])}
        self.assertFalse(out[b["case"]]["eligible"])
        self.assertFalse(out[d["case"]]["nondominated"])
        self.assertTrue(out[a["case"]]["nondominated"])
        self.assertTrue(out[c["case"]]["nondominated"])