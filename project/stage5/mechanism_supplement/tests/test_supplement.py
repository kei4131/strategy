from hashlib import sha256
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.mechanism_supplement.events import anchors, from_open, future_log, state_series
from stage5.mechanism_supplement.prediction import forecast, groups
from stage5.mechanism_supplement.robustness import interactions


class SupplementTests(unittest.TestCase):
    def dates(self, n):
        return pd.bdate_range("2020-01-02",periods=n)

    def test_state_classification_does_not_use_warmup(self):
        d = self.dates(5)
        s = pd.DataFrame(dict(candidate=["none","none","growth","dividend","none"],
                              percentile_5y=[np.nan,.34,.1,.92,.24]),index=d)
        values = state_series(s,d)
        self.assertTrue(pd.isna(values.iloc[0]))
        self.assertEqual(values.iloc[1:].tolist(),["normal","growth","dividend","normal"])

    def test_four_anchors_and_short_interval(self):
        dates = self.dates(10)
        state = pd.Series(["growth"]*5+["normal"]*2+["dividend"]*3,index=dates)
        schedule = pd.DataFrame(dict(date=[dates[4]],signal=["growth"],planned_execution_date=[dates[5]]))
        trades = pd.DataFrame(dict(date=[dates[5]],signal_date=[dates[4]],reason=["growth"]))
        result = anchors(state,schedule,trades)
        self.assertEqual(result.date.tolist(),[dates[0],dates[4],dates[7],dates[4],dates[5]])
        self.assertEqual(result.anchor.tolist(),["candidate","confirmation","candidate","target","fill"])
        with self.assertRaises(ValueError):
            anchors(state,schedule,trades.assign(date=dates[6]))

    def test_post_fill_uses_only_fill_open_and_future_close(self):
        day = self.dates(4)
        o = pd.Series(np.log([1,5,6,7]),index=day)
        c = pd.Series(np.log([2,6,10,12]),index=day)
        self.assertAlmostEqual(from_open(o,c,1).loc[day[1]],np.log(10/5))
        self.assertAlmostEqual(future_log(c,1).loc[day[1]],np.log(10/6))
        self.assertTrue(pd.isna(from_open(o,c,2).iloc[-1]))
        self.assertTrue(pd.isna(from_open(o,c.mask(c.eq(c.iloc[1])),2).iloc[0]))

    def test_future_calendar_gap_and_tail(self):
        x = pd.Series([0,.15,np.nan,.35,.8,.9],index=self.dates(6))
        y = future_log(x,2)
        self.assertTrue(y.iloc[:3].isna().all())
        self.assertAlmostEqual(y.iloc[3],.55)
        self.assertTrue(y.iloc[-2:].isna().all())

    def test_bin_edges_and_missing(self):
        x = groups(pd.Series([0,.1,.2,.4,.6,.8,.9,1.,np.nan,-.1,1.1]))
        self.assertEqual(x.iloc[:8].tolist(),[0,1,2,3,4,5,6,6])
        self.assertTrue(x.iloc[-3:].isna().all())

    def test_empty_forecast_with_too_few_training_labels(self):
        day = self.dates(23)
        x = pd.DataFrame(dict(full=.5,recent=.5),index=day)
        self.assertTrue(forecast(x,pd.Series(1.,index=day),20,min_train=15).empty)

    def test_training_labels_are_mature_and_purged(self):
        day = self.dates(140)
        x = pd.DataFrame(dict(full=np.linspace(0,1,len(day)),recent=.5),index=day)
        level = pd.Series(np.arange(len(day))*.02,index=day)
        predictions=forecast(x,future_log(level,12),12,min_train=30,refit=9)
        self.assertTrue((predictions.last_train_end < predictions.boundary).all())
        self.assertTrue((predictions.boundary<=predictions.date).all())
        self.assertTrue((predictions.n_train>=30).all())
        self.assertEqual(predictions.date.iloc[0],day[42])

    def test_future_perturbation_preserves_earlier_predictions(self):
        day = self.dates(180)
        rng=np.random.default_rng(20261205)
        x=pd.DataFrame(rng.random((len(day),2)),index=day,columns=["full","recent"])
        y=pd.Series(rng.normal(size=len(day)).cumsum(),index=day)
        changed=y.copy()
        changed.iloc[100:] += 800
        x_change=x.copy()
        x_change.iloc[100:] = -5
        a,b=[forecast(xx,future_log(yy,17),17,min_train=40) for xx,yy in ((x,y),(x_change,changed))]
        columns=["date","last_train_end","M0","M1","M2","M3"]
        pd.testing.assert_frame_equal(a[a.date<day[100]][columns],b[b.date<day[100]][columns])

    def test_constructed_state_interactions_recover_separate_slopes(self):
        rng=np.random.default_rng(20261205)
        day=self.dates(1600)
        state=pd.Series(np.resize(["growth","normal","dividend"],len(day)),index=day)
        level=pd.Series(rng.normal(size=len(day)),index=day)
        x=interactions(level,state).dropna()
        y=.3*x.distance+.6*x.growth_x-.5*x.dividend_x
        recovered=np.linalg.lstsq(x,y,rcond=None)[0]
        np.testing.assert_allclose(recovered,[.3,0,0,.6,-.5],atol=1e-10)

    def test_frozen_projects_and_original_mechanism_unchanged(self):
        scope = Path(__file__).resolve().parents[1]/"protected_prior_sha256.json"
        raw = json.loads(scope.read_text("utf-8"))
        self.assertGreater(len(raw["files"]),240)
        for name,wanted in raw["files"].items():
            with self.subTest(file=name):
                self.assertEqual(sha256((ROOT.parent/name).read_bytes()).hexdigest(),wanted)


if __name__ == "__main__":
    unittest.main()
