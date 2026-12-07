"""B3 fixtures and integration assertions on verified local outputs."""
from dataclasses import replace
import json
import os
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from . import protocol as p
from .paths import make_path, require_pair, endpoint_digest
from .statistics import concentration, drawdowns, rolling_positions, sample, signed_risk
from .scenarios import shock, duration_loss
from .presentation import tables
from .run import compare


class RobustnessTests(unittest.TestCase):
    def setUp(self):
        self.dates=pd.to_datetime(["2024-01-01","2024-01-02","2024-01-04","2024-01-05"])
        self.calendar=pd.date_range("2024-01-01","2024-01-05")
        nav=np.array([100000.,80000,105000,120000])
        part=np.diff(np.r_[100000.,nav])
        f=pd.DataFrame(dict(date=self.dates,interval_start=pd.Series(self.dates).shift(),
                            nav=nav,value_D=nav,pnl_D=part))
        self.path=make_path("trial",f,"daily","domestic","M1",self.calendar)

    def test_means_vs_ending_concentration(self):
        values=pd.DataFrame({"D":[50,80],"C":[50,20]})
        stat=concentration(values,np.full(2,100.),[.5,.5],np.array([1.1,-.1]))
        self.assertAlmostEqual(stat["initial_hhi"],.5)
        self.assertAlmostEqual(stat["end_hhi"],.68)
        self.assertAlmostEqual(stat["mean_hhi"],.59)
        self.assertAlmostEqual(stat["mean_effective"],(1/.5+1/.68)/2)
        self.assertNotAlmostEqual(stat["mean_effective"],1/stat["mean_hhi"])
        self.assertAlmostEqual(stat["risk_hhi"],(1.1/1.2)**2+(.1/1.2)**2)

    def test_deepest_vs_longest_and_censor(self):
        dates=pd.date_range("2020-01-01",periods=8)
        nav=[100,70,100,99,98,97,96,100]
        stat,eps=drawdowns(nav,dates,dates)
        self.assertEqual(len(eps),2)
        self.assertAlmostEqual(stat["mdd"],-.30)
        self.assertEqual(stat["deep_peak_to_trough_days"],1)
        self.assertEqual(stat["deep_days"],2)
        self.assertEqual(stat["longest_underwater_sessions"],5)
        self.assertEqual(stat["deep_recovered"],dates[2])
        st,_=drawdowns(nav[:-1],dates[:-1],dates)
        self.assertTrue(st["any_right_censored"])
        self.assertTrue(st["longest_censored"])
        self.assertAlmostEqual(st["ending_dd"],-.04)

    def test_same_outer_summary_does_not_validate_internal_endpoints(self):
        alt=replace(self.path,starts=pd.DatetimeIndex([pd.NaT,"2024-01-01","2024-01-03","2024-01-04"]))
        with self.assertRaisesRegex(ValueError,"endpoints"):
            require_pair(self.path,alt)
        self.assertNotEqual(endpoint_digest(self.path),endpoint_digest(alt))

    def test_mask_mismatch_rejected_separately(self):
        alt=replace(self.path,risk=np.ones(4,dtype=bool))
        with self.assertRaisesRegex(ValueError,"masks"):
            require_pair(self.path,alt)

    def test_clock_capital_and_layer_rejected(self):
        for case in (replace(self.path,initial=1),replace(self.path,signature=("L4","daily","CNY","M1",(3,2))),
                     replace(self.path,signature=("domestic","daily","CNY","M2",(0,0)))):
            with self.assertRaisesRegex(ValueError,"different capital"):
                require_pair(self.path,case)

    def test_rolling_stride_and_skip_without_changing_anchor_grid(self):
        mask=np.ones(15,dtype=bool)
        mask[3]=False
        self.assertEqual(list(rolling_positions(mask,4,step=4)),[(5,8),(9,12)])
        self.assertEqual(list(rolling_positions(self.path.risk,2,step=1)),[])

    def test_carry_traces_true_anchor_and_excludes_bridge_from_daily_risk(self):
        s=sample(self.path,np.array([2,3]))
        self.assertEqual(s["start"],self.dates[1])
        self.assertEqual(s["risk_intervals"],1)
        self.assertAlmostEqual(s["cumulative"],.50)

    def test_shock_with_zero_cash_and_bond_duration_units(self):
        self.assertAlmostEqual(shock({"D":.5,"C":.5},-.30,-.08,0),-.15)
        self.assertAlmostEqual(shock({"D":.5,"B":.5},-.30,-.08,0),-.19)
        self.assertAlmostEqual(duration_loss(5,100),-.05)
        self.assertAlmostEqual(duration_loss(2,-50),.01)

    def test_signed_risk_requires_actual_partition(self):
        ret=np.array([-.02,.00,.02])
        components=np.column_stack((ret*1.2,ret*-.2))
        np.testing.assert_allclose(signed_risk(ret,components),[1.2,-.2])
        with self.assertRaises(ValueError):
            signed_risk(ret,components*.5)

    def test_pair_difference_orientation(self):
        a=dict(cumulative=.10,cagr=.02,vol=.12,mdd=-.08,risk_hhi=.2)
        b=dict(cumulative=.12,cagr=.023,vol=.15,mdd=-.09,risk_hhi=.6)
        c=compare(a,b)
        self.assertAlmostEqual(c["delta_cagr"],-.003)
        self.assertAlmostEqual(c["delta_vol"],-.03)
        self.assertAlmostEqual(c["delta_mdd"],.01)

    def test_closed_candidate_vocabulary_retains_optional_research(self):
        functions,structure=tables()
        self.assertEqual(len(functions),10)
        self.assertEqual(set(structure.structure),{f"K{i}" for i in range(1,8)})
        self.assertIn("暂缓",structure.set_index("structure").loc["K5","C_discussion_status"])


@unittest.skipUnless(os.getenv("B3_TEST_SUMMARY"),"use freshly built B3 summary")
class FinalChecks(unittest.TestCase):
    def setUp(self):
        self.root=Path(os.environ["B3_TEST_SUMMARY"])
        self.manifest=json.loads((self.root/"manifest.json").read_bytes())

    def read(self,name):
        return pd.read_csv(self.root/(name+".csv"))

    def test_pair_proofs_and_b1_b2_freeze(self):
        d=self.read("pair_audit")
        self.assertEqual(set(d.status),{"accepted"})
        self.assertEqual(len(d),len(p.comparisons()))
        self.assertTrue(d.exact_endpoint_mask_sha.eq(d.baseline_endpoint_mask_sha).all())
        self.assertEqual(self.manifest["frozen_count"],27)

    def test_b2_independent_count_corrected_and_indicators_match(self):
        d=self.read("b2_independent_count_correction").iloc[0]
        self.assertEqual(d.published_csv_rows,18)
        self.assertEqual(d.archived_reuse,5)
        a=self.read("corrected_indicators")
        np.testing.assert_allclose(a.b2_hhi,a.mean_hhi,rtol=0,atol=1e-11)
        self.assertTrue((a.deep_days<=a.longest_underwater_days).all())

    def test_period_restarts_are_limited_to_static_historical_assets(self):
        x=self.read("reinitialized_periods")
        self.assertEqual(set(x.method),{"reinitialized_once"})
        self.assertEqual(len(x),len(p.REINIT)*2)
        self.assertFalse(x.id.str.startswith("R").any())

    def test_attribution_deletion_is_not_a_path(self):
        r=self.read("rotation_phases")
        np.testing.assert_allclose(r.full_log_relative-r.log_relative_contribution,r.omitting_phase_log_relative)
        self.assertTrue(r.interpretation.str.contains("nontradable").all())
        g=self.read("gold_concentration")
        self.assertTrue(g.omission_scope.str.contains("no stitched").all())

    def test_prior_evidence_preserves_prices_and_scope(self):
        tools=self.read("tool_constraints")
        row=tools.loc[tools.code.eq(511010)].iloc[0]
        self.assertEqual(row.quote_asof,"2026-12-04")
        self.assertAlmostEqual(row.illustrative_one_lot_gross,row.price*100)
        self.assertIn("no permanent",self.read("capital_feasibility").iloc[0].basis)
        for name in ["execution_reuse","signal_error_reuse"]:
            self.assertTrue(self.read(name).applicability.str.contains("no .*scaling",regex=True).all())

    def test_overseas_no_new_formal_paths(self):
        self.assertTrue(self.read("overseas_reuse").known_synchronized.eq(0).all())
        self.assertTrue(self.read("paused_branches").branch.eq("overseas_formal_performance").any())
        self.assertFalse(self.read("pair_audit").kind.str.contains("overseas").any())


if __name__=="__main__":
    unittest.main()
