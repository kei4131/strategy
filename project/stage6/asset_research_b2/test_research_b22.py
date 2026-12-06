import unittest
import numpy as np
import pandas as pd
from research_b22 import calc,complete_period_returns

class ResearchTests(unittest.TestCase):
 def sample(self,values):
  d=pd.date_range("2025-01-01",periods=len(values)+1);return pd.DataFrame({"start":d[:-1],"end":d[1:],"v":values})
 def test_recovery_peak_and_trough(self):
  f=self.sample([.1,-.2,.1,.2]);r=calc(f)
  self.assertEqual(str(r["peak_date"]),"2025-01-02");self.assertEqual(str(r["trough_date"]),"2025-01-03");self.assertEqual(str(r["recovery_date"]),"2025-01-05");self.assertEqual(r["peak_to_end_obs"],3);self.assertEqual(r["trough_to_end_obs"],2)
 def test_right_censor(self):
  r=calc(self.sample([.1,-.2,.01]));self.assertEqual(r["recovery_status"],"right_censored");self.assertEqual(r["recovery_date"],"")
 def test_full_year_not_discarded(self):
  f=pd.DataFrame({"start":pd.to_datetime(["2024-12-31","2025-06-30"]),"end":pd.to_datetime(["2025-06-30","2025-12-31"]),"v":[.1,.1]});self.assertAlmostEqual(complete_period_returns(f,"Y")[0],.21)
 def test_missing_and_discontinuous(self):
  f=self.sample([.1,np.nan,.1]);
  with self.assertRaises(ValueError):calc(f)
  f=self.sample([.1,.1,.1]);f.loc[1,"start"]=pd.Timestamp("2025-01-01")
  with self.assertRaises(ValueError):calc(f)
if __name__=="__main__":unittest.main()
