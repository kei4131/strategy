"""Direct financial identities, clock isolation and linked historical data checks."""
from dataclasses import replace
from datetime import date
from math import isclose
import unittest

from .equivalence import checks
from .ledger import Book, execute, path
from .market import Market, audited_markets, synthetic
from .metrics import summarize, xirr
from .protocol import METHODS, PROXY, Case, plan_flows, registered


def fixture(moves, *, opening_weights=("1","0"), weights=("1","0"), initial=1000, blocked=()):
    market = synthetic("test", [(x,) for x in moves], blocked=blocked, assets=("dividend",))
    return Case("test","test",market,weights,initial,"none",opening_weights)


def metrics(case, method, due):
    calendar = case.market.calendar
    rows,ev,issues=path(case,method,scheduled={calendar[i]:x for i,x in due.items()})
    return rows,ev,issues,summarize(rows,case)[0]


class Lifecycle(unittest.TestCase):
    def test_no_flows_twr_is_plain_value_return(self):
        rows,_,_,stat=metrics(fixture((.1,-.1,.2)), "L0", {})
        expected=1.1*.9*1.2-1
        self.assertAlmostEqual(stat["twr"],expected,12)
        self.assertAlmostEqual(stat["twr"],rows[-1]["value"]/1000-1,12)

    def test_flat_market_deposit_is_not_return(self):
        for method in METHODS:
            rows,_,_,stat=metrics(fixture((0,0,.0)),method,{1:100,2:200})
            self.assertTrue(all(isclose(q["nav"],1,rel_tol=1e-12) for q in rows))
            self.assertAlmostEqual(stat["investment_gain"],0)
            self.assertAlmostEqual(stat["mwr"],0,10)
            self.assertEqual(stat["net_contributed"],1300)

    def test_twr_links_at_before_flow_price(self):
        rows,_,_,stat=metrics(fixture((.1,.2)), "L0", {1:110})
        self.assertAlmostEqual(rows[1]["nav"],1.1)
        self.assertEqual(rows[1]["pooling_units"],1100)
        self.assertAlmostEqual(rows[2]["pre_flow_value"],1430)
        self.assertAlmostEqual(stat["twr"],1.1*(1+220/1210)-1)
        self.assertAlmostEqual(stat["twr"],.3)

    def test_close_decision_next_observable_execution(self):
        rows,_,_,stat=metrics(fixture((.1,.2,.3)), "L1", {1:100})
        self.assertTrue(rows[1]["queued"])
        self.assertEqual(rows[1]["dividend_value"],1100)
        self.assertEqual(rows[2]["buy"],100)
        self.assertAlmostEqual(rows[2]["dividend_value"],1420)
        self.assertEqual(rows[2]["execution_wait_sessions"],1)
        self.assertEqual(stat["maintenance_count"],1)

    def test_xirr_yearly_and_monthly_root(self):
        a,b,c=date(2021,1,1),date(2022,1,1),date(2023,1,1)
        rate,status=xirr(((a,-100),(b,-20),(c,143)))
        self.assertEqual(status,"unique")
        self.assertAlmostEqual(rate,.1,12)
        self.assertAlmostEqual(xirr(((a,-100),(b,107)))[0],.07,12)

    def test_xirr_undefined_multiple_and_same_date(self):
        a,b,c = date(2021,1,1),date(2022,1,1),date(2023,1,1)
        self.assertEqual(xirr(((a,-100),(b,-20))),(None,"no_sign_change"))
        self.assertEqual(xirr(((a,-100),(b,230),(c,-132))),(None,"potential_multiple_roots_unresolved"))
        self.assertEqual(xirr(((a,-100),(a,123))),(None,"no_distinct_nonzero_dates"))

    def test_drawdown_uses_nav_and_measures_observed_time(self):
        rows,_,_,s=metrics(fixture((.2,-.25,.5)), "L0", {2:1000})
        self.assertGreater(rows[2]["value"],rows[1]["value"])
        self.assertAlmostEqual(s["mdd"],-.25)
        self.assertEqual(s["mdd_peak"],rows[1]["date"])
        self.assertEqual(s["mdd_trough"],rows[2]["date"])
        self.assertIsNone(s["mdd_recovery"])
        self.assertEqual(s["longest_underwater_days"],2)
        self.assertEqual(s["longest_underwater_sessions"],2)

    def test_withdrawal_gates_and_historic_high(self):
        c=replace(fixture((0,0,0,0)),history_net=950,historic_high=990)
        rows,flows,flags,s=metrics(c,"L0",{1:100,2:-40,3:-100})
        self.assertEqual([x["status"] for x in flows],["confirmed","confirmed","exit_unfunded"])
        self.assertEqual(s["net_contributed"],1010)
        self.assertEqual(s["highest_net_contributed"],1050)
        self.assertAlmostEqual(s["twr"],0)
        self.assertEqual(flags[-1]["reason"],"exit_unfunded")
        self.assertTrue(all(r["residual"]==0 for r in rows))

    def test_strategic_restricted_pending_cash_semantics(self):
        c=replace(fixture((0,0,0),weights=(".5",".5"),opening_weights=(".5",".5")),
                  locked=50,receivable=25,pending=100)
        rows,_,_,s=metrics(c,"L1",{1:100})
        self.assertEqual(rows[0]["value"],1000)
        self.assertEqual(rows[-1]["free"],0)
        self.assertEqual(rows[-1]["strategic"],512.5)
        self.assertEqual(rows[-1]["locked"],50)
        self.assertEqual(rows[-1]["receivable"],25)
        self.assertEqual(rows[-1]["unconfirmed"],100)
        self.assertEqual(s["min_extra_defined"],0)

    def test_initial_is_consistent_and_flows_are_paired(self):
        c=fixture((.1,.2,.1))
        ends=[]
        for method in METHODS:
            rows,flows,_,_=metrics(c,method,{1:200})
            self.assertEqual(rows[0]["dividend_weight"],1)
            self.assertEqual(rows[0]["value"],1000)
            self.assertEqual(rows[0]["nav"],1)
            ends.append([(x["observed"],x["amount"]) for x in flows])
        self.assertTrue(all(x==ends[0] for x in ends))

    def test_buy_only_stops_sales_and_cannot_spend_unapproved_cash(self):
        with self.assertRaises(ValueError):
            execute(Book((900,),100,0,0,0,0),(-200,0),maximum=0)
        with self.assertRaises(ValueError):
            execute(Book((900,),100,0,0,0,0),(100,0),maximum=50)
        with self.assertRaises(ValueError):
            execute(Book((900,),0,0,100,100,0),(10,0),maximum=100)

    def test_minimum_cash_and_exact_recovery_versus_insufficient_flow(self):
        m=synthetic("threshold",[(0,0,0)]*4)
        c=Case("threshold","threshold",m,PROXY,1000,"none",(".7","0",".3","0"))
        limited,_,_,_=metrics(c,"L2",{1:200})
        full,_,_,_=metrics(c,"L2",{1:400})
        self.assertAlmostEqual(limited[0]["minimum_extra_cash"],400)
        self.assertGreater(limited[2]["l1"],0)
        self.assertEqual(limited[2]["sell"],0)
        self.assertAlmostEqual(full[2]["l1_after_trade"],0)
        sale,_,_,_=metrics(c,"L5",{1:200})
        self.assertEqual(sale[2]["sell"],100)
        self.assertAlmostEqual(sale[2]["l1_after_trade"],0)

    def test_l3_and_l4_l1_identical_with_reused_tie_rule(self):
        market=synthetic("opt",[(.2,.11,-.05),(.07,.3,0),(0,-.1,.02)])
        c=Case("opt","opt",market,(".4",".1",".5","0"),1000,"none")
        a,_,_,_=metrics(c,"L3",{1:50,2:100})
        b,_,_,_=metrics(c,"L4_L1",{1:50,2:100})
        self.assertEqual(a,b)

    def test_scale_equivalence_using_same_fractional_schedule(self):
        c=fixture((.1,-.1,.2),weights=(".6",".4"),opening_weights=(".6",".4"))
        for method in METHODS:
            a,*_=metrics(c,method,{1:50})
            b,*_=metrics(replace(c,initial=10000),method,{1:500})
            for x,y in zip(a,b,strict=True):
                self.assertAlmostEqual(x["nav"],y["nav"],12)
                self.assertAlmostEqual(x["l1"],y["l1"],12)
                self.assertAlmostEqual(10*x["value"],y["value"],9)

    def test_future_returns_do_not_change_past_decision_or_cash_dates(self):
        a,*_=metrics(fixture((.1,.2,.3)), "L2",{1:100})
        b,*_=metrics(fixture((.1,-.4,-.4)), "L2",{1:100})
        self.assertEqual(a[:2],b[:2])
        self.assertEqual(a[2]["buy"],b[2]["buy"])
        self.assertNotEqual(a[2]["value"],b[2]["value"])

    def test_blocked_endpoint_defers_execution_and_caps_last_unfinished(self):
        c=fixture((0,0,0),blocked=(2,))
        rows,_,flags,_=metrics(c,"L1",{1:100,3:70})
        self.assertEqual(rows[2]["buy"],0)
        self.assertEqual(rows[3]["buy"],100)
        self.assertEqual(rows[3]["execution_wait_sessions"],2)
        self.assertEqual(rows[3]["waiting_cash_budget"],70)
        self.assertEqual({e["reason"] for e in flags},
                         {"intent_waits_unexecutable","intent_right_censored"})

    def test_missing_endpoint_bridged_and_funding_clock_separate(self):
        c=fixture((.1,.2,0))
        old=c.market
        bridge=replace(old.points[2],returns=(.32,))
        c=replace(c,market=Market(old.label,(old.points[0],bridge,old.points[3]),old.calendar,old.assets))
        rows,flow,_,stat=metrics(c,"L1",{1:100})
        self.assertEqual(rows[1]["value"],1420)
        self.assertEqual(rows[1]["buy"],0)
        self.assertEqual(rows[2]["buy"],100)
        self.assertEqual(flow[0]["wait_sessions"],1)
        self.assertEqual(stat["daily_risk_intervals"],1)
        self.assertAlmostEqual(stat["twr"],.32)

    def test_invalid_missing_source_return_is_not_filled(self):
        c=fixture((0,0))
        bad=replace(c.market.points[1],returns=None)
        c=replace(c,market=replace(c.market,points=(c.market.points[0],bad,c.market.points[2])))
        with self.assertRaisesRegex(ValueError,"invalid return"):
            path(c,"L0")

    def test_b2_normal_execution_independent_comparison(self):
        entries=checks()
        self.assertEqual(len(entries),2)
        self.assertTrue(all(abs(row["max_abs_residual"]) < 1e-10 for row in entries))
        self.assertEqual([r["net_contributed"] for r in entries],[300,305])
        self.assertEqual([r["economic"] for r in entries],[300,300])


class PublishedData(unittest.TestCase):
    def test_verified_bridges_one_manually_known_split(self):
        markets,summary,bridges=audited_markets()
        self.assertEqual(len(markets["etf_main"].points),1908)
        self.assertEqual(len(markets["theory_main"].points),2757)
        self.assertTrue(all(r["reconstructed_max_abs"] < 1e-12 for r in summary))
        row=next(r for r in bridges if r["explicit_split_check"])
        self.assertEqual(str(row["end"]),"2021-10-25")
        self.assertAlmostEqual(row["dividend"],-.02257474069554599,13)
        self.assertFalse(row["interior_execution"])

    def test_price_independent_schedule_and_registered_scales(self):
        markets,_,_=audited_markets()
        values=tuple(registered(markets))
        case=next(c for c in values if c.id=="H-main-irregular")
        changed=replace(case.market,points=tuple(replace(q,returns=(0,0,0)) if i else q
                        for i,q in enumerate(case.market.points)))
        self.assertEqual(plan_flows(case),plan_flows(replace(case,market=changed)))
        original={c.initial for c in values if c.flow=="monthly100" and c.market is case.market}
        self.assertEqual(original,{500,1000,1500,3000,7500,20000,50000,100000})


if __name__ == "__main__":
    unittest.main()
