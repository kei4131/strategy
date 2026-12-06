import unittest
import numpy as np
import pandas as pd
from quality_b21 import nav_returns,pair_exact_intervals,fx_convert,segment_returns
from recheck import aggregate_to_dates

class QualityTests(unittest.TestCase):
 def seq(self,values): return pd.Series(values,index=pd.date_range("2020-01-01",periods=len(values)))
 def empty(self): return pd.Series(dtype=float,index=pd.DatetimeIndex([]))
 def test_cash_dividend(self):
  n=self.seq([10,9.2]);cash=pd.Series([1.],index=[n.index[1]]);self.assertAlmostEqual(nav_returns(n,cash,self.empty()).iloc[0],.02)
 def test_split(self):
  n=self.seq([10,5.5]);split=pd.Series([2.],index=[n.index[1]]);self.assertAlmostEqual(nav_returns(n,self.empty(),split).iloc[0],.1)
 def test_cash_and_split(self):
  n=self.seq([10,4.75]);split=pd.Series([2.],index=[n.index[1]]);cash=pd.Series([1.],index=[n.index[1]]);self.assertAlmostEqual(nav_returns(n,cash,split).iloc[0],.05)
 def test_missing_nonzero_compounds(self):
  a=self.seq([.1,.2,-.1]);o=aggregate_to_dates(a,pd.to_datetime(["2019-12-31","2020-01-02","2020-01-03"]));self.assertAlmostEqual(o.iloc[0],.32);self.assertAlmostEqual((1+o).prod(),(1+a).prod())
 def test_cross_market_holiday_pairing(self):
  a=pd.Series([1.,2.,3.],index=pd.to_datetime(["2020-01-01","2020-01-02","2020-01-03"]))
  b=pd.Series([4.,5.],index=pd.to_datetime(["2020-01-01","2020-01-03"]))
  self.assertTrue(pair_exact_intervals(a,b).empty)
 def test_fx(self):
  x=self.seq([100,110]);fx=self.seq([7,7.2]);z=fx_convert(x,fx);self.assertAlmostEqual(z.iloc[-1]/z.iloc[0]-1,792/700-1)
 def test_transition_excluded(self):
  r=self.seq([.1,.2,.3]); self.assertEqual(len(segment_returns(r,"2020-01-02","pre")),1);self.assertEqual(len(segment_returns(r,"2020-01-02","post")),1)
 def test_double_adjustment_refused(self):
  with self.assertRaises(ValueError):nav_returns(self.seq([1,1]),self.empty(),self.empty(),input_basis="adjusted")
 def test_unmatched_action_refused(self):
  with self.assertRaises(ValueError):nav_returns(self.seq([1,1]),pd.Series([1],index=pd.to_datetime(["2022-01-01"])),self.empty())
 def test_missing_nav_refused(self):
  with self.assertRaises(ValueError):nav_returns(self.seq([1,np.nan]),self.empty(),self.empty())
if __name__=="__main__":unittest.main()
