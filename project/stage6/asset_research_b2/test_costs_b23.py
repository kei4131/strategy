import unittest
from costs_b23 import fund_cycle,PRODUCTS
from costs import etf
class Costs(unittest.TestCase):
 def test_fund_balance(self):
  x=fund_cycle(1000,30,.006,.001,.0035);self.assertAlmostEqual(x["invested"]+x["buy_cost"],1000);self.assertAlmostEqual(x["all_model_cost"],x["buy_cost"]+x["hold_service"]+x["sell_cost"])
 def test_no_double_service(self):
  x=fund_cycle(1000,365,0,0,.0035,nav_includes_fees=True);self.assertEqual(x["hold_service"],0)
 def test_boundaries(self):
  g=PRODUCTS["000217"]["red"];self.assertEqual([g(i) for i in [6,7,29,30]],[.015,.001,.001,0]);a=PRODUCTS["050025"]["red"];self.assertEqual([a(i) for i in [729,730,1095]],[.005,.0025,0])
 def test_lot_and_balance(self):
  x=etf(1000,140);self.assertEqual(x['net_investment'],0);self.assertEqual(x['idle_cash'],1000)
  x=etf(30000,140);self.assertAlmostEqual(x['net_investment']+x['buy_cost']+x['idle_cash'],30000)
if __name__=="__main__":unittest.main()
