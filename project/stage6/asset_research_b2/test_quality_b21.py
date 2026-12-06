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
  def row(start,end,market="CN"):
   return dict(start=pd.Timestamp(start),end=pd.Timestamp(end),v=.01,basis="return",market=market,valuation_time="close")
  a=pd.DataFrame([row("2020-01-01","2020-01-02"),row("2020-01-02","2020-01-03")]);b=pd.DataFrame([row("2020-01-01","2020-01-03")])
  self.assertTrue(pair_exact_intervals(a,b).empty)
 def test_filtered_returns_keep_actual_start(self):
  def row(start,end):return dict(start=pd.Timestamp(start),end=pd.Timestamp(end),v=.01,basis="return",market="CN",valuation_time="close")
  a=pd.DataFrame([row("2020-01-01","2020-01-02"),row("2020-01-03","2020-01-04")]);b=pd.DataFrame([row("2020-01-02","2020-01-04")])
  self.assertTrue(pair_exact_intervals(a,b).empty)
  with self.assertRaises(ValueError):pair_exact_intervals(a.drop(columns="start"),b)
 def test_incompatible_basis_rejected(self):
  a=pd.DataFrame([dict(start=pd.Timestamp("2020-01-01"),end=pd.Timestamp("2020-01-02"),v=.01,basis="price_level",market="CN",valuation_time="close")])
  with self.assertRaises(ValueError):pair_exact_intervals(a,a)
 def test_invalid_values_and_order(self):
  for values in [[1,np.inf],[1,0],[1,np.nan]]:
   with self.assertRaises(ValueError):nav_returns(self.seq(values),self.empty(),self.empty())
  with self.assertRaises(ValueError):nav_returns(self.seq([1,2]).iloc[::-1],self.empty(),self.empty())
 def test_duplicate_action_rejected(self):
  n=self.seq([1,1]);d=pd.Series([.1,.2],index=[n.index[1],n.index[1]])
  with self.assertRaises(ValueError):nav_returns(n,d,self.empty())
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
