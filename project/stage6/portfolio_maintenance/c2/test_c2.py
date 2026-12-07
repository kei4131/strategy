"""Numerical checks of policy, clocks, authorization and exceptions."""
from dataclasses import replace
from datetime import date
import unittest

from ..c1.ledger import Book, minimum_cash, close
from ..c1.market import synthetic, audited_markets
from ..c1.protocol import Case, PROXY, registered
from ..c1.metrics import summarize
from ..state import Q
from .engine import amounts, internal_l1, simulate, shape
from .protocol import Rule, W0, FULL, MIX, calendar_key, stresses
from .run import episodes, verify_c1


def fixture(prices, *, blocked=(), initial=None):
    market=synthetic("check", [(x,0.,0.) for x in prices],blocked=blocked)
    return Case("check","SYN",market,PROXY,1000,"none",initial)


def run(case,rule=W0,actual=None,known=None,unknown=()):
    to_dates=lambda entries:{case.market.calendar[i]:x for i,x in entries.items()}
    return simulate(case,rule,scheduled=to_dates(actual or {}),known=to_dates(known or {}),unknown=unknown)


class C2Contract(unittest.TestCase):
    def test_c1_anchor_actual_metrics(self):
        markets,_,_=audited_markets()
        c=next(c for c in registered(markets) if c.id=="H-main-monthly100")
        result=[]
        for rule in (W0,Rule("II_sell",info="II",mode="flow_sell")):
            rows,*_=simulate(c,rule)
            values,_=summarize(rows,c)
            result.append(dict(case=c.id,policy=rule.name,**values))
        self.assertEqual(len(list(verify_c1(result))),2)

    def test_information_cross_notional_and_clock(self):
        c=fixture([.2,-.05,0.])
        acts=[]
        for info in ("I","II"):
            for mode in ("inflow","flow_sell"):
                _,events,_,_=run(c,Rule(info+mode,mode=mode,info=info),{1:40.})
                trade=next(x for x in events if x["state"]=="executed")
                self.assertEqual((trade["decision"],trade["date"]),c.market.calendar[1:3])
                self.assertEqual(trade["budget"],40)
                self.assertEqual(trade["sell"]>0,mode=="flow_sell")
                acts.append(trade)
        self.assertNotEqual(acts[1]["sell"],acts[3]["sell"])
        for a,b in ((0,1),(2,3)):
            self.assertEqual(acts[a]["age"],acts[b]["age"])

    def test_future_marks_inflows_isolate_decision(self):
        a=fixture([.1,0.,.3,0.])
        b=fixture([.1,0.,-.4,0.])
        x,xe,*_=run(a,MIX,{1:40,3:200})
        y,ye,*_=run(b,MIX,{1:40,3:990})
        self.assertEqual(x[:3],y[:3])
        self.assertEqual([r for r in xe if r["date"]<a.market.calendar[3]],
                         [r for r in ye if r["date"]<b.market.calendar[3]])

    def test_calendar_periods_and_week(self):
        a,b=date(2024,12,30),date(2025,1,2)
        self.assertEqual(calendar_key(a,"weekly"),calendar_key(b,"weekly"))
        for key in ("monthly","quarterly","semiannual","annual"):
            self.assertNotEqual(calendar_key(a,key),calendar_key(b,key))
        self.assertNotEqual(calendar_key(a,"daily"),calendar_key(b,"daily"))

    def test_overlapping_triggers_only_one_plan(self):
        c=fixture([.35,0.,0.])
        _,events,_,ct=run(c,replace(FULL,clock="daily"),{1:70})
        planned=[e for e in events if e["state"]=="generated"]
        self.assertEqual(sum(e["date"]==c.market.calendar[1] for e in planned),1)
        self.assertEqual(ct["coincident"],1)

    def test_two_assets_l1_double_equity_threshold(self):
        book=Book((600.,0.,400.),0.,0.,0.,0.,0.)
        s=shape(book,(Q(".5"),Q(0),Q(".5"),Q(0)),("dividend","growth","bond"))
        self.assertAlmostEqual(s["l1"],2*s["equity"])

    def test_up_and_down_trigger_separately(self):
        for p in (.3,-.3):
            r,o,_,counts=run(fixture([p,0.,0.]),replace(FULL,clock="daily"))
            self.assertEqual(counts["active_executed"],1)
            self.assertEqual(r[1]["equity_gap"]>0,p>0)
            self.assertAlmostEqual(r[2]["l1"],0.)

    def test_consecutive_and_duration_filters_allow_reversion(self):
        c=fixture([.3,-.3/1.3,0.,0.])
        for kw in (dict(streak=3),dict(duration=2)):
            r,_,_,ct=run(c,replace(FULL,clock="daily",**kw))
            self.assertEqual(ct["plans"],0)
            self.assertEqual(ct["over_episodes"],1)
            self.assertAlmostEqual(r[-1]["l1"],0)

    def test_complete_boundary_middle_and_partial(self):
        c=fixture([0.])
        book=Book((600.,0.,400.),0.,0.,0.,0.,0.)
        target=tuple(Q(x) for x in PROXY)
        for rb,solve in (("RB1",100),("RB2",50),("RB3",75),("RB4",50)):
            d=amounts(book,c.market,target,replace(FULL,rb=rb),0.,True)
            self.assertAlmostEqual(float(-d[0]),solve)
            self.assertEqual(sum(d),0)

    def test_multisleeve_internal_constraints_and_frozen_failure(self):
        c=fixture([0.])
        target=tuple(Q(x) for x in (".4",".1",".5","0"))
        book=Book((250.,250.,500.),0.,0.,0.,0.,0.)
        rule=replace(FULL,rb="RB2")
        d=amounts(book,c.market,target,rule,0.,True)
        new=replace(book,holdings=tuple(float(x+y) for x,y in zip(book.holdings,d[:-1],strict=True)))
        self.assertLessEqual(shape(new,target,c.market.assets)["internal"],.05+1e-10)
        self.assertAlmostEqual(shape(new,target,c.market.assets)["eq"],.5)
        with self.assertRaisesRegex(ValueError,"frozen sleeve"):
            amounts(book,c.market,target,rule,0.,True,("growth",))

    def test_only_buy_gap_and_unfunded_forecast(self):
        c=fixture([.3,0.,0.,0.])
        r,events,w,_=run(c,replace(MIX,severe=0,wait=20),known={2:500.})
        self.assertEqual(r[-1]["buy"],0.)
        self.assertEqual(w[0]["known_flow"],500)
        self.assertTrue(w[0]["censored"])
        self.assertEqual(minimum_cash(Book((650.,0.,500.),0.,0.,0.,0.,0.),tuple(Q(q) for q in PROXY)),150.)

    def test_wait_to_expiry_and_market_resolution(self):
        r,events,w,_=run(fixture([.3,0.,0.,0.]),replace(MIX,severe=0,wait=2))
        self.assertEqual((w[0]["elapsed"],w[0]["outcome"]),(2,"expiry_sell_candidate"))
        self.assertGreater(r[-1]["sell"],0.)
        _,_,w,_=run(fixture([.3,-.3/1.3,0.]),replace(MIX,severe=0,wait=4))
        self.assertEqual(w[0]["outcome"],"market")

    def test_retain_replace_and_budget_not_double_committed(self):
        c=fixture([0.]*6,blocked=(2,3))
        for rule in (W0,replace(W0,merge="replace")):
            rows,events,_,counts=run(c,rule,{1:100.,2:80.,3:50.})
            self.assertEqual(sum(r["buy"] for r in rows),230)
            self.assertEqual(counts["replaced"]>0,rule.merge=="replace")
            self.assertGreaterEqual(counts["blocked"],1)
            self.assertTrue(all(r["free"]>=r["committed"]>=0 for r in rows))
        self.assertEqual(rows[-1]["free"],0.)

    def test_expired_plan_does_not_execute_or_drop_cash(self):
        c=fixture([0.]*24,blocked=range(2,23))
        rows,events,_,count=run(c,W0,{1:100.})
        self.assertEqual(count["expired"],1)
        self.assertEqual(count["executed"],0)
        self.assertEqual(rows[-1]["free"],100.)
        self.assertEqual(rows[-1]["committed"],0.)

    def test_unknown_order_blocks_reexecution(self):
        r,e,_,counts=run(fixture([0.]*6),W0,{1:100,3:200},unknown=(2,))
        self.assertEqual(sum(q["buy"] for q in r),0)
        self.assertEqual(counts["plans"],1)
        self.assertEqual(e[-1]["state"],"end_unknown")
        self.assertEqual(r[-1]["free"],300.)

    def test_fixed_oversell_rejected(self):
        c=fixture([1.5,-.95,0.])
        r,e,_,counts=run(c,replace(FULL,info="I",clock="daily"))
        self.assertEqual(counts["rejected"],1)
        self.assertTrue(all(row["value"]>=0 for row in r))
        self.assertTrue(any(e["error"] for e in e if e["state"]=="rejected"))

    def test_pre_post_flow_and_internal_ratio(self):
        c=fixture([0.,0.])
        r,*_=run(c,W0,{1:100.})
        self.assertAlmostEqual(r[1]["l1_before_flow"],0)
        self.assertGreater(r[1]["l1_after_flow"],0)
        self.assertAlmostEqual(r[1]["internal_l1"],0)
        self.assertAlmostEqual(r[1]["equity"],500/1100)
        self.assertIsNone(internal_l1(Book((0.,0.,0.),100.,0.,0.,0.,0.),tuple(Q(q) for q in PROXY)))

    def test_twr_cash_guard_scale_and_episodes(self):
        c=fixture([.1,-.05,0.])
        a,*_=run(c,W0,{1:70.})
        b,*_=run(replace(c,initial=10000),W0,{1:700.})
        for x,y in zip(a,b,strict=True):
            self.assertAlmostEqual(x["nav"],y["nav"],13)
            self.assertAlmostEqual(x["l1"],y["l1"],13)
            self.assertLess(abs(x["residual"]),1e-7)
        stat,_=summarize(a,c)
        self.assertAlmostEqual(stat["twr"],a[-1]["nav"]-1.)
        found=episodes(a,"equity_gap",.001)
        self.assertGreater(len(found),0)
        self.assertIn(found[0]["direction"],("above","below"))


if __name__=="__main__":
    unittest.main()
