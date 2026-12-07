import math
from pathlib import Path
import tempfile
import unittest

from acquire import CODES
import fees as f
from fees import D
import nav as n
import run


class FeeChecks(unittest.TestCase):
    def test_exact_d7_lines(self):
        self.assertEqual(f.band(D(".005")), "ordinary_cost_pass")
        self.assertEqual(f.band(D(".0050001")), "independent_exception_required")
        self.assertEqual(f.band(D(".010")), "independent_exception_required")
        self.assertEqual(f.band(D(".0100001")), "ordinary_cost_block")
        self.assertEqual(f.band(None), "unknown")

    def test_minimum_and_lot_boundaries(self):
        expected=D("129.5249")
        self.assertEqual(f.etf_entry(expected-D(".0001"),D("1.245"),D(5))[0],0)
        self.assertEqual(f.etf_entry(expected,D("1.245"),D(5)),(100,D("124.5"),D(5),D(".0249"),0))
        self.assertEqual(f.etf_entry(D(250),D("1.245"),D(5))[-1],D("120.4751"))

    def test_compare_exact_lots_with_independent_enumeration(self):
        for price in map(D, ("1.245","2.37","141.595")):
            for minimum in map(D, (0,1,5)):
                for budget in map(D,(0,50,100,250,500,1000,3000,15000,30000)):
                    feasible=0
                    for lots in range(1,244):
                        nominal=lots*price*100
                        if nominal+max(minimum,nominal*D(".0003"))+nominal*D(".0002") > budget:
                            break
                        feasible=lots
                    qty, val, commission, slippage, idle=f.etf_entry(budget,price,minimum)
                    self.assertEqual(qty,100*feasible)
                    self.assertEqual(budget,val+commission+slippage+idle)

    def test_fee_threshold_is_lowest_lot_budget(self):
        for p in (D("1.245"),D("2.37"),D("141.595")):
            for m in (D(0),D(1),D(5)):
                for limit in (f.SOFT,f.HARD):
                    minimum=f.etf_threshold(p,m,limit)
                    self.assertAlmostEqual(float(f.etf_entry(minimum,p,m)[-1]),0,places=10)
                    for b, branch in ((minimum,True),(minimum-D(".000001"),False)):
                        shares,val,c,s,_=f.etf_entry(b,p,m)
                        self.assertEqual(bool(shares and (c+s)/val<=limit),branch)

    def test_external_subscription_fee_is_divided_out(self):
        net,fee,idle=f.fund_entry("007364",D(1000),D(1),D(".004"),D(1))
        self.assertEqual(net,D(1000)/D("1.004"))
        self.assertEqual(net+fee+idle,1000)
        self.assertAlmostEqual(float(fee/net),.004,places=12)

    def test_share_identity_and_fee_tiers(self):
        self.assertEqual(f.front_rate("007364",D(1_000_000),D(".004")),(D(".002"),0))
        self.assertEqual(f.front_rate("007364",D(5_000_000),D(".004")),(0,D(1000)))
        self.assertEqual(f.front_rate("110026",D(5_000_000),D(".012")),(D(".001"),0))
        self.assertEqual(f.front_rate("110026",D(10_000_000),D(".012")),(0,D(1000)))

    def test_unconfirmed_input_conditions_remain_unknown(self):
        self.assertIsNone(f.fund_entry("007365",D(100),None,D(0),D(1)))
        self.assertEqual(f.permissions(False,True,True),(False,False))
        self.assertEqual(f.permissions(True,None,None),(False,False))
        self.assertEqual(f.permissions(True,True,False),(True,False))
        self.assertEqual(f.permissions(True,False,True),(False,True))

    def test_fund_minimum_first_and_after(self):
        self.assertEqual(f.fund_entry("007365",D(".99"),D(1),D(0),D(1)),(0,0,D(".99")))
        self.assertEqual(f.fund_entry("007365",D(1),D(1),D(0),D(1)),(1,0,0))

    def test_redemption_day_threshold_and_lots(self):
        line=[[0,150],[7,10],[30,0]]
        self.assertEqual([f.redemption_rate(i,line) for i in (6,7,29,30)],
                         [D(".015"),D(".001"),D(".001"),0])
        split=sum(D(v)*f.redemption_rate(t,line) for v,t in ((500,365),(300,30),(200,6)))
        self.assertEqual(split,D(3))
        self.assertNotEqual(split,1000*f.redemption_rate(30,line))

    def test_net_nav_avoids_reapplying_holding_fees(self):
        t={"entry_bp":0,"management_bp":15,"custody_bp":5,"service_bp":10,"redemption_steps":[[0,150],[7,0]]}
        self.assertEqual(f.cycle("007365",D(1000),t,365,D(1))[-1],D(3))
        self.assertEqual(f.cycle("007365",D(1000),t,365,D(1),net_nav=True)[-1],0)

    def test_conservative_cumulative_fees_independent_of_ticket(self):
        self.assertEqual(f.cumulative_gate([D(5),D(6)],D(1000),D(2000)),D(".011"))
        self.assertIsNone(f.cumulative_gate([D(5)],D(1000),0))


class NavChecks(unittest.TestCase):
    def test_reinvestment_cancels_pure_ex_dividend_drop(self):
        initial="2019-12-03"
        ex="2019-12-06"
        out=n.return_level({initial:(D(1),D(1)),ex:(D(".99"),D(1))},{ex:D(".01")})
        self.assertEqual(out[ex],1)
        with self.assertRaises(ValueError):
            n.return_level({initial:(D(1),D(1))},{ex:D(".01")})

    def test_wrong_share_rejected(self):
        with self.assertRaises(ValueError):
            n.official_series("007364",'mk_007365_all="0_1_2_3_4;20191206_0.00_1.0_1.0_0.00;";',"all")
        with self.assertRaises(ValueError):
            n.distributor_series("007364",'var fS_code = "007365";')

    def test_no_fake_nav_observations(self):
        points={n.START:D(1)}
        with self.assertRaises(ValueError):
            n.push_unique(points,n.START,D(1))
        n.push_unique(points,"2026-12-05",2)
        self.assertEqual(len(points),1)
        for invalid in ("NaN","0","-1","Infinity"):
            with self.assertRaises(ValueError):
                n.amt(invalid)

    def test_both_sources_and_independent_return_product(self):
        final=[]
        for code in CODES:
            left,right,et,_,amounts,_,_=n.input_facts()[code]
            merged=left|right
            self.assertEqual(len(et),1692)
            self.assertEqual(len(merged),1691)
            self.assertEqual(list(et.keys()-merged.keys()),[n.START])
            self.assertTrue(all(et[d]==v[:2] for d,v in merged.items()))
            dates=sorted(et)
            applied=math.prod((float(et[q][0])+float(amounts[q][0] if q in amounts else 0))/float(et[p][0])
                              for p,q in zip(dates,dates[1:]))
            rebuilt=n.return_level(et,{day:a[0] for day,a in amounts.items()})
            self.assertAlmostEqual(float(rebuilt[n.CUTOFF]),applied,places=12)
            final.append(applied-1)
        self.assertAlmostEqual(final[0],0.20923052800611,places=12)
        self.assertAlmostEqual(final[1],0.20234283042513,places=12)

    def test_open_nav_dates_covered(self):
        reference={r["date"] for r in n.read_csv(n.CALENDAR) if n.OPEN <= r["date"] <= n.CUTOFF}
        for old,recent,et,_,amounts,publisher_actions,annual in n.input_facts().values():
            self.assertTrue(reference <= (old | recent).keys() & et.keys())
            self.assertEqual(len(publisher_actions),10)
            self.assertEqual(len(amounts),24)
            self.assertTrue(all(amounts[d][0] == publisher_actions[d][0] for d in publisher_actions))
            self.assertEqual(len(annual),6)

    def test_all_frozen_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(run.freeze(Path(directory)),27)


if __name__ == "__main__":
    unittest.main()
