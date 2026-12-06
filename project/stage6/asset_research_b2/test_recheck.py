import unittest
import pandas as pd
import numpy as np
from recheck import aggregate_to_dates, continuous, stats, fund_series
from costs import fund, etf

class Tests(unittest.TestCase):
 def test_compounds_missing_day(self):
  d=pd.to_datetime(["2020-01-02","2020-01-03","2020-01-06"]); r=pd.Series([.1,.2,-.1],index=d)
  x=aggregate_to_dates(r,pd.to_datetime(["2020-01-01","2020-01-03","2020-01-06"]))
  self.assertAlmostEqual(x.iloc[0],.32); self.assertAlmostEqual(x.iloc[1],-.1)
  self.assertAlmostEqual((1+x).prod(),(1+r).prod())
 def test_missing_return_refused(self):
  r=pd.Series([.1,np.nan],index=pd.to_datetime(["2020-01-02","2020-01-03"]))
  with self.assertRaises(ValueError): continuous(r,"2020-01-01","2020-01-03")
 def test_weekend_not_filled(self):
  r=pd.Series([.1,.2],index=pd.to_datetime(["2020-01-03","2020-01-06"]))
  x=aggregate_to_dates(r,pd.to_datetime(["2020-01-02","2020-01-06"]))
  self.assertAlmostEqual(x.iloc[0],.32)
 def test_mdd_includes_initial_capital(self):
  c,m=stats(pd.Series([-.1,.1])); self.assertAlmostEqual(m,-.1)
 def test_fees_boundary_and_conservation(self):
  a=fund(1000,6); b=fund(1000,7)
  self.assertGreater(a["sell_cost"],0); self.assertEqual(b["sell_cost"],0)
  self.assertAlmostEqual(a["net_investment"]+a["buy_cost"],1000)
  z=etf(1000,140); self.assertEqual(z["notional"],0); self.assertEqual(z["idle_cash"],1000)
  z=etf(30000,140); self.assertAlmostEqual(z["net_investment"]+z["buy_cost"]+z["idle_cash"],30000)
 def test_fund_cash_accounting(self):
  for code in ["007364","270048"]:
   r,error,n=fund_series(code); self.assertGreater(n,0); self.assertLess(abs(error),.0002); self.assertGreater(len(r),100)
if __name__=="__main__": unittest.main()
