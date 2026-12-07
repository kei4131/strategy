import json
import unittest
from decimal import Decimal as D
from pathlib import Path

import numpy as np
import pandas as pd

from . import costs, portfolio, run


RESULTS = run.ROOT / "project/results_stage6/tool_selection"


class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = {t["code"]:t for t in run.json_input("tools.json")}

    def test_product_codes_and_same_exposure(self):
        run.validate_catalog(run.json_input("sources.json"), list(self.tools.values()))
        for etf, a, c in (("512890","007466","007467"),("159915","110026","004744"),
                          ("510300","460300","006131"),("518880","000216","000217"),
                          ("513500","050025","006075")):
            self.assertEqual({self.tools[i]["exposure"] for i in (etf,a,c)}, {self.tools[etf]["exposure"]})
            self.assertEqual([self.tools[i]["share"] for i in (etf,a,c)], ["ETF","A","C"])
        self.assertNotEqual(self.tools["007365"]["exposure"],self.tools["511580"]["exposure"])
        self.assertNotEqual(self.tools["511520"]["exposure"],self.tools["511010"]["exposure"])

    def test_fee_units_and_net_basis(self):
        self.assertEqual(costs.holding_charge(D(250), 85, 365, "zero_gross"), D("2.125"))
        self.assertEqual(costs.holding_charge(D(250), 85, 365, "already_net"), D(0))
        c = costs.otc(D(250),365,self.tools["007467"],D(1))
        self.assertEqual(c["holding_fee"],D("2.125"))
        self.assertEqual(c["cost_total"],D("2.125"))
        a = costs.otc(D(250),365,self.tools["007466"],D(1))
        self.assertEqual(a["nominal"],D(250)/D("1.012"))
        self.assertLess(costs.otc(D(250),365,self.tools["007466"],D(".1"))["cost_total"],a["cost_total"])

    def test_exact_redemption_boundaries(self):
        code = "007467"
        for day, bp in ((6,150),(7,10),(29,10),(30,0)):
            x = costs.otc(D(1000),day,self.tools[code],D(1))
            self.assertEqual(x["exit_fee"], (x["nominal"]-x["holding_fee"]) * D(bp)/10000)
        for code in ("004744","006131","007365"):
            self.assertEqual(costs.otc(D(1000),7,self.tools[code],D(1))["exit_fee"],0)
        for day in (730,1095,1825):
            self.assertEqual(costs.otc(D(1000),day,self.tools["007466"],D(1))["exit_fee"],0)

    def test_lots_no_commission_on_zero_and_balance(self):
        self.assertEqual(run.order(D("14167.3318"),D("141.595"),D(5)),(0,0,0,0))
        self.assertEqual(run.order(D("14167.3319"),D("141.595"),D(5))[0],100)
        balance = costs.etf(D(250),365,self.tools["511010"],D("141.595"),D(5),run.order)
        self.assertEqual((balance["entry_fee"],balance["exit_fee"],balance["shares"],balance["exit_proceeds"]),(0,0,0,0))
        self.assertEqual(balance["unused"],250)
        low = costs.etf(D(250),365,self.tools["512890"],D("1.245"),D(0),run.order)
        base = costs.etf(D(250),365,self.tools["512890"],D("1.245"),D(5),run.order)
        self.assertEqual((base["shares"],low["shares"]),(100,200))
        self.assertLess(abs(base["unused"]+base["exit_proceeds"]+base["cost_total"]-250),D("1e-20"))

    def test_unavailable_cash_not_spent(self):
        tool = {**self.tools["007365"], "account_available":False}
        result = costs.otc(D(250),365,tool,D(1))
        self.assertEqual((result["payment"],result["unused"],result["status"]), (0,250,"unavailable"))

    def test_stage_targets_stay_frozen(self):
        base = run.reference()
        summary, details, _ = run.phase_tables(base,base.tool_data())
        self.assertEqual(base.CAPITALS,(500,1000,1500,3000,7500,20000,50000,100000))
        self.assertEqual(len(summary),64)
        self.assertTrue(all(t["real_channel_verified"] is None for t in summary))
        for (_, stage, mode), group in pd.DataFrame(details).groupby(["route","stage","mode"]):
            self.assertEqual(group.target_weight_pct.sum(),100)
            self.assertEqual(group.loc[group.asset.isin(["红利低波","创业板"]),"target_weight_pct"].sum(),50)

    def test_clock_pairs_and_carry_exclusion(self):
        dt = pd.date_range("2024-12-02",periods=4,freq="B")
        dates = dt[[0,1,3]]
        interval = pd.DataFrame({"start":dates[:-1],"end":dates[1:],
                                 "start_valuation_utc":dates[:-1].tz_localize("UTC")+pd.Timedelta(hours=7),
                                 "valuation_utc":dates[1:].tz_localize("UTC")+pd.Timedelta(hours=7)})
        levels = {"D":pd.Series([1,1.2,1.1],index=dates),"B":pd.Series([1,1.01,1.02],index=dates)}
        _, eligible = portfolio.paired_panel([interval.set_index(["start","end"])],levels,dt)
        self.assertEqual(eligible.tolist(),[False,True,False])
        interval.loc[0,"valuation_utc"] += pd.Timedelta(hours=5)
        with self.assertRaises(ValueError):
            portfolio.paired_panel([interval.set_index(["start","end"])],levels,dt)

    def test_rotation_cash_and_equity(self):
        for state,g,v,c in (("waiting",0,.25,.25),("G",.1875,.3125,0),("V",.0625,.4375,0)):
            record=portfolio.rotation_exposure(state)
            self.assertEqual((record["growth"],record["total_dividend"],record["cash"]),(g,v,c))
            self.assertEqual(g+v+c+record["bond"],1)

    def test_result_audits_and_frozen_hashes(self):
        manifest=json.loads((RESULTS/"manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["protected_count"],27)
        self.assertEqual(manifest["cutoff"],"2026-12-04")
        for name,expected in manifest["result_files"].items():
            self.assertEqual(run.digest(RESULTS/name),expected)
        frozen=json.loads((run.ROOT/"project/results_stage4/frozen_baseline.json").read_text(encoding="utf-8"))
        inputs=manifest["checked_input_hashes"]
        for name,sha in frozen["frozen_input_files"].items():
            self.assertEqual(inputs[f"project/runtime/snapshots/{frozen['snapshot_id']}/data/{name}"],sha)
        core=pd.read_csv(RESULTS/"core_bond_controls.csv")
        self.assertEqual(set(core.id),{"dividend_50_B","dividend_50_C"})
        self.assertTrue(core.terminal_replication_max_abs_error.lt(1e-12).all())
        self.assertEqual(int(core.non_strict_bridges.iloc[0]),1)
        risk=pd.read_csv(RESULTS/"core_risk_contributions.csv")
        self.assertTrue(np.allclose(risk.groupby("id").risk_share.sum(),1,atol=1e-10,rtol=0))
        bridge=pd.read_csv(RESULTS/"core_verified_bridges.csv").iloc[0]
        self.assertAlmostEqual(bridge.v,bridge.independent_economic_return,places=12)
        self.assertEqual(bridge.shares_per_old_share,2)
        self.assertFalse(bridge.strict_daily)
        annual=pd.read_csv(RESULTS/"short_annual_audit.csv")
        self.assertTrue((annual.difference.abs()<=annual.tolerance).all())
        x=pd.read_csv(RESULTS/"extension_cross_checks.csv")
        self.assertEqual(x.loc[x.year.notna(),"passed"].tolist(),[True,True,True])
        self.assertEqual(set(x.loc[x.year.isna(),"label"]), {"market-close_vs_NAV_same_date_label"})
        gates=pd.read_csv(RESULTS/"branch_admission.csv").set_index("branch")
        self.assertEqual(gates.loc["513500 and links","state"],"paused_execution")
        self.assertEqual(gates.loc["007364/007365 daily","state"],"annual_only")


if __name__=="__main__":
    unittest.main()
