"""D6 acceptance tests with known positions, money and point-in-time outcomes."""
from dataclasses import replace
import unittest

from ..c3a.funding import Wallet
from ..c3a.replay import sale_scope
from ..c3a.trading import Fee
from ..c3b.allocation import oracle,quote
from .ledger import D6Ledger,restrict
from .policy import Costs,Q,ZERO,assess,recovery_fraction,sufficient,ticket_allowed,wait_action
from .scenarios import DEFAULT,PLAIN,synthetic,tape


def risk(percent):
    return assess({"D":50+Q(percent),"B":50-Q(percent)},{"D":Q(".5"),"B":Q(".5")},Q(100))


def case(name):
    return next((c,p,a,f,x) for c,p,a,f,x in synthetic() if c.id=="S-"+name)


def run_case(name, **changes):
    c,p,a,f,x=case(name)
    ledger=D6Ledger(replace(c,**changes),p,{},[],a,f,x)
    rows,events,demands,counts=ledger.run()
    return ledger,rows,events,demands,counts


class D6Tests(unittest.TestCase):
    def test_risk_equalities_and_direction(self):
        self.assertEqual([risk(g).severity(DEFAULT) for g in (5,10,11,-10)],
                         ["normal","ordinary","severe","ordinary"])
        self.assertLess(risk(-10).equity,0)

    def test_zero_value_and_zero_targets(self):
        self.assertIsNone(assess({"D":Q(0)},{"D":Q(1)},Q(0)))
        p=assess({"D":ZERO,"G":ZERO,"B":Q(100)},{"D":Q(".5"),"G":ZERO,"B":Q(".5")},Q(100))
        self.assertIsNone(p.internal)
        self.assertNotIn("G",p.relative)
        self.assertEqual(p.missing,("D",))

    def test_cost_bands_and_exception(self):
        self.assertEqual(ticket_allowed(Q(1000),Q(5),risk(12),True,DEFAULT),"ordinary")
        self.assertEqual(ticket_allowed(Q(1000),Q(6),risk(12),True,DEFAULT),"accumulate")
        p=replace(DEFAULT,exception=True)
        self.assertEqual(ticket_allowed(Q(1000),Q(10),risk(12),True,p),"authorized_exception")
        self.assertEqual(ticket_allowed(Q(1000),Q(11),risk(12),True,p),"above_hard_limit")
        self.assertEqual(ticket_allowed(Q(1000),Q(6),risk(0),True,p),"accumulate")

    def test_cost_denominator_never_grows_past_anchor(self):
        c=Costs(Q(6),Q(400),Q(1000))
        self.assertTrue(c.allowed(Q(3),Q(500),Q(".01")))
        self.assertFalse(c.allowed(Q(4),Q(500),Q(".01")))
        self.assertFalse(c.allowed(Q(5),Q(5000),Q(".01")))
        self.assertEqual(c.record(Q(50),Q(900)).actual,56)

    def test_wait_expiry_and_severity(self):
        for limit in (0,5,10,21):
            p=replace(DEFAULT,days=limit)
            self.assertEqual(wait_action(p,risk(7),limit,True,True),"expired_review")
            self.assertEqual(wait_action(p,risk(11),0,True,True),"severe_review")
            if limit:
                self.assertEqual(wait_action(p,risk(7),0,True,True),"wait")
                self.assertEqual(wait_action(p,risk(7),0,False,False),"capacity_insufficient")

    def test_buffer_changes_planned_fraction(self):
        r=risk(20)
        self.assertEqual(recovery_fraction(r,replace(DEFAULT,recovery="full")),1)
        self.assertEqual(recovery_fraction(r,replace(DEFAULT,buffer=Q(".02"))),Q(".85"))
        self.assertEqual(recovery_fraction(r,replace(DEFAULT,buffer=ZERO)),Q(".75"))

    def test_improvement_requires_other_risk_protection(self):
        weights={"D":Q(".4"),"G":Q(".1"),"B":Q(".5")}
        before=assess({"D":Q(600),"G":Q(100),"B":Q(300)},weights,Q(1000))
        after=assess({"D":Q(425),"G":Q(175),"B":Q(400)},weights,Q(1000))
        self.assertTrue(sufficient(before,after,Q(".2"),Q(".4"),replace(DEFAULT,improvement="positive")))
        self.assertFalse(sufficient(before,after,Q(".2"),Q(".4"),DEFAULT))

    def test_scoped_wallet_excludes_other_demand_and_deposit(self):
        wallet=Wallet()
        for key in ("deposit","n1/B","n2/B"):
            wallet.add(key,Q(200),"synthetic",[("B","buy")])
        with restrict(wallet,lambda name:name.startswith("n1/")):
            self.assertEqual(wallet.total,600)
            self.assertEqual(wallet.budget(["B"],0),200)
            self.assertIsNone(wallet.reserve("B",0,201))
            self.assertEqual(wallet.reserve("B",0,199),{"n1/B":199})
        wallet.validate()
        self.assertEqual(wallet.budget(["B"],0),401)

    def test_zero_budget_vs_enum_counterexample(self):
        prices={"D":Q(1),"B":Q(1)}
        weights={a:Q(".5") for a in prices}
        wallet=Wallet()
        wallet.add("new",Q(100),"confirmed",[(a,"buy") for a in prices])
        lots={a:100 for a in prices}
        self.assertFalse(quote(dict.fromkeys(prices,ZERO),prices,weights,wallet,0,Fee(),lots,"R2")[0])
        self.assertEqual(oracle(prices,weights,lots,Q(100),Fee())[0][0],1)

    def test_sale_settle_and_buy_use_same_demand(self):
        book,rows,events,needs,_=run_case("equity-up")
        flow=[e for e in events if e["state"]=="filled" and e["need"]]
        self.assertEqual([(e["side"],e["gross"]) for e in flow],[("sell",Q(400)),("buy",Q(400))])
        self.assertEqual(flow[0]["need"],flow[1]["need"])
        self.assertIn(flow[0]["need"],flow[1]["funding_sources"])
        self.assertEqual(needs[0]["state"],"completed")
        self.assertTrue(any(r["receivable"]==400 for r in rows))
        self.assertEqual(rows[-1]["value"],3000)
        self.assertEqual(book.demand_costs[0]["actual_direct"],0)

    def test_expired_or_denied_proceeds_are_not_budget(self):
        _,rows,e,needs,_=run_case("settle-denied")
        self.assertEqual([x["side"] for x in e if x["state"]=="filled" and x["need"]],["sell"])
        self.assertTrue(any(n["state"]=="permission_expired" for n in needs))
        self.assertEqual(rows[-1]["free"],400.)
        self.assertEqual(rows[-1]["eligible"],0.)

    def test_denial_never_sells(self):
        _,_,e,needs,_=run_case("denied")
        self.assertTrue(any(x["state"]=="authorization_denied" for x in e))
        self.assertFalse(needs)
        self.assertFalse(any(x.get("side")=="sell" for x in e))

    def test_halt_delays_and_recovers_once(self):
        _,_,e,needs,_=run_case("halting")
        self.assertEqual(len(needs),1)
        self.assertEqual(sum(x["state"]=="filled" and x.get("side")=="sell" for x in e),1)
        dates=[x["date"] for x in e if x["state"]=="filled" and x["need"]]
        self.assertGreater((dates[1]-dates[0]).days,5)

    def test_unknown_quarantine_keeps_demand_right_censored(self):
        _,_,e,needs,_=run_case("unknown")
        self.assertEqual(sum(x["state"]=="unknown_quarantine" for x in e),1)
        self.assertEqual(needs[0]["state"],"right_censored_manual_review")
        self.assertFalse(any(x["state"]=="filled" and x["need"] for x in e))

    def test_sale_open_price_can_invalidate_plan(self):
        c,p,a,f,x=case("equity-up")
        p[5]=replace(p[5],opens={"D":Q("1.01"),"B":Q(1),"G":Q(1)})
        _,e,_,_=D6Ledger(c,p[:6],{},[],a,f,x).run()
        self.assertTrue(any(z["state"]=="paused_before_trade" for z in e))
        self.assertFalse(any(z["state"]=="filled" and z["need"] for z in e))

    def test_cost_after_sale_blocks_followup_and_retains_economic_fact(self):
        c,p,a,f,x=case("equity-up")
        c=replace(c,initial=5000,fee=Fee(floor=Q(3)),policy=replace(c.policy,complete_cost=Q(".004")))
        p[8]=replace(p[8],opens={"D":Q(2),"B":Q(".20"),"G":Q(1)})
        book=D6Ledger(c,p[:9],{},[],a,f,x)
        _,e,_,_=book.run()
        self.assertTrue(any(z["state"]=="filled" and z["need"] and z["side"]=="sell" for z in e))
        self.assertFalse(any(z["state"]=="filled" and z["need"] and z["side"]=="buy" for z in e))
        self.assertTrue(any(z["state"]=="paused_before_trade" and "whole_demand_cost" in z["reason"] for z in e))
        self.assertEqual(book.demand_costs[0]["actual_direct"],3)

    def test_future_unannounced_cash_is_not_budget(self):
        c,p,_,f,x=case("cancelled-flow")
        a=D6Ledger(c,p[:7],{},[],{8:Q(900)},f,x).run()
        b=D6Ledger(c,p[:7],{},[],{},f,x).run()
        self.assertEqual(a,b)
        self.assertTrue(any(e["state"]=="waiting" for e in a[1]))

    def test_independent_risk_reduction_keeps_proceeds_restricted(self):
        row,trace=sale_scope(False)
        self.assertEqual(row["economic"],395)
        self.assertEqual(trace[-1]["result"],"rejected")

    def test_cash_schedule_does_not_depend_on_future_tradability(self):
        c,p,*_=case("equity-up")
        c=replace(c,flows="100")
        start=next(i for i,point in enumerate(p) if point.day.month==2)
        changed=p.copy()
        changed[start]=replace(p[start],common=False,opens={})
        a=D6Ledger(c,p,{},[])
        b=D6Ledger(c,changed,{},[])
        self.assertEqual(a.actual,b.actual)
        self.assertEqual(a.forecast,b.forecast)
        self.assertEqual(b.actual[start],100)
