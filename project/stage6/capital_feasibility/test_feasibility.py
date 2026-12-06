import unittest
from decimal import Decimal
import sys
from pathlib import Path
from run import etf_order,first_lot,economic_threshold,fund_scenario,PRODUCTS
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"asset_research_b2"))
from costs import etf as old_etf
from costs_b23 import fund_cycle

class FeasibilityTests(unittest.TestCase):
 def test_one_lot_boundary(self):
  c=first_lot(2.37);self.assertEqual(etf_order(c-.001,2.37)["shares"],0);self.assertEqual(etf_order(c,2.37)["shares"],100)
 def test_insufficient_free(self):
  v=etf_order(100,2.37);self.assertEqual((v['shares'],v['cycle_cost'],v['idle']),(0,0,100))
 def test_lot_rounding(self):self.assertEqual(etf_order(500,2.37)["shares"],200)
 def test_balance(self):
  v=etf_order(1000,2.37);self.assertAlmostEqual(v['notional']+v['commission']+v['slippage']+v['idle'],1000)
 def test_fee_floor_switch(self):
  self.assertEqual(etf_order(1000,2,3,5,0)['commission'],5);self.assertEqual(etf_order(30000,2,3,5,0)['commission'],8.94)
 def test_weight_threshold(self):
  c=first_lot(141.595); self.assertEqual(etf_order(c-.001,141.595)['shares'],0);self.assertEqual(etf_order(c/0.1*0.1,141.595)['shares'],100)
 def test_fee_boundaries(self):
  f=PRODUCTS['000217']['red'];self.assertEqual([f(d) for d in (6,7,29,30)],[.015,.001,.001,0])
 def test_growth_link_fee_boundaries(self):
  a=PRODUCTS['110026']['red'];c=PRODUCTS['004744']['red']
  self.assertEqual([a(d) for d in (6,7,29,30,179,180)],[.015,.005,.005,.001,.001,0])
  self.assertEqual([c(d) for d in (6,7)],[.015,0]);self.assertEqual(PRODUCTS['004744']['service'],.0025)
 def test_no_double_fee(self):self.assertEqual(fund_cycle(1000,365,0,0,.0035,nav_includes_fees=True)['hold_service'],0)
 def test_unknown_not_zero(self):
  x=fund_scenario(1000,30,PRODUCTS['007364']);self.assertEqual(x['state'],'unknown_minimum_or_channel');self.assertIsNone(x['cost'])
 def test_unknown_fee_not_zero(self):
  x=fund_scenario(1000,30,{'buy':None,'red':lambda d:0,'service':0},1);self.assertEqual(x['state'],'unknown_fee');self.assertIsNone(x['cost'])
 def test_invalid(self):
  for args in [(-1,1),(1,0),(float('nan'),1)]:
   with self.assertRaises(ValueError):etf_order(*args)
  self.assertEqual(fund_scenario(0,30,PRODUCTS['007364'])['state'],'no_budget')
 def test_existing_b23_agrees(self):
  a=etf_order(30000,141.595);b=old_etf(30000,141.595,commission_bp=3,slippage_bp=2,floor=5)
  for k,old in [('notional','notional'),('idle','idle_cash'),('cycle_cost','total')]:self.assertAlmostEqual(a[k],b[old],places=7)
 def test_state_not_approval(self):self.assertEqual(fund_scenario(1000,30,PRODUCTS['007364'],1)['state'],'conditional_assumptions_not_admission')
 def test_economic_equality(self):
  v=economic_threshold(2,3,5,2,.001);self.assertEqual(v,16800)
  self.assertIsNone(economic_threshold(2,3,5,2,.0009))
if __name__=='__main__':unittest.main()
