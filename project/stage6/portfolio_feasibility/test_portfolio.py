from itertools import product
import unittest

from allocation import (Fees, Plan, budget_units, buy_fee, cost, greedy, independent,
                        optimize, validate)
from inputs import ASSETS, TARGETS, Tool, economic_threshold, etf_order, mapping, threshold_for_b, tools_catalog
from maintenance import add_cash
from metrics import risk_evidence, summarize
from historical_risk import common_observations, RISK_SOURCE
from inputs import ROOT

FEES = Fees()
STOCK = Tool("S", "s", "etf", "E1", "", (), 1.)
BOND = Tool("B", "b", "etf", "E1", "", (), 2.)
FUND = Tool("110026", "s", "fund", "E3", "", ("channel_unknown",))
TOOLS = {"s": STOCK, "b": BOND}
W = {"s": .5, "b": .5}


class PortfolioTests(unittest.TestCase):
    def test_targets(self):
        for weights in TARGETS.values():
            validate(dict(zip(ASSETS, weights)))
        for weights in ({"s": .99}, {"s": 1.1, "b": -.1}, {"s": float("nan")}):
            with self.assertRaises(ValueError):
                validate(weights)

    def test_budget_and_lot(self):
        self.assertEqual(budget_units(STOCK, 105.0199, FEES), 0)
        self.assertEqual(budget_units(STOCK, 105.02, FEES), 1)
        self.assertAlmostEqual(buy_fee(STOCK, 1, FEES), 5.02)
        self.assertAlmostEqual(buy_fee(STOCK, 170, FEES), 8.5)

    def test_funds_use_net_value_and_separate_future_fees(self):
        plan = independent({"s": 1}, {"s": FUND}, 300, Fees(days=6))
        metrics, _ = summarize({"s": 1}, {"s": FUND}, Fees(days=6), 300, 300, plan)
        self.assertAlmostEqual(metrics["invested"], 300 / 1.012)
        self.assertAlmostEqual(metrics["invested"] + metrics["buy_fee"] + metrics["cash"], 300)
        self.assertGreater(metrics["modeled_cycle_cost"], metrics["buy_fee"])
        self.assertAlmostEqual(metrics["net_value"], metrics["invested"])

    def test_zero_cash_and_no_fill(self):
        for budget in (0, 100):
            plan = independent({"s": 1}, TOOLS, budget, FEES)
            stats, _ = summarize({"s": 1}, TOOLS, FEES, budget, budget, plan)
            self.assertEqual((stats["orders"], stats["buy_fee"], stats["cash"]), (0, 0, budget))
            self.assertIsNone(stats["hhi_excluding_cash"])

    def test_a_exact_single_tool(self):
        for t in tools_catalog().values():
            if t.evidence != "E1":
                continue
            for cash in (500, 1500, 10000, 50000):
                plan = independent({t.asset: 1}, {t.asset: t}, cash, FEES)
                stats, _ = summarize({t.asset: 1}, {t.asset: t}, FEES, cash, cash, plan)
                prior = etf_order(cash, t.price)
                self.assertAlmostEqual(stats["invested"], prior["notional"])
                self.assertAlmostEqual(stats["cash"], prior["idle"])

    def test_no_budget_overrun_all_algorithms(self):
        base = independent(W, TOOLS, 500, FEES)
        for plan in (base, greedy(W, TOOLS, 500, FEES, {}, 500, start=base.buys),
                     optimize(W, TOOLS, 500, FEES, {}, 500)):
            stats, _ = summarize(W, TOOLS, FEES, 500, 500, plan)
            self.assertGreaterEqual(stats["cash"], 0)
            self.assertAlmostEqual(stats["invested"]+stats["cash"]+stats["buy_fee"], 500)

    def test_greedy_reuses_order_fee_within_same_batch(self):
        plan = greedy({"s": 1}, TOOLS, 206, FEES, {}, 206, start={"s": 1})
        self.assertEqual(plan.buys["s"], 2)
        self.assertAlmostEqual(cost(TOOLS, plan.buys, FEES), 205.04)

    def test_greedy_stops_when_extra_lot_worsens(self):
        plan = greedy({"s": .15, "b": .85}, TOOLS, 250, FEES, {}, 250)
        self.assertEqual(plan.buys, {"b": 1})

    def test_missing_and_unfilled_are_different(self):
        plan = independent(W, {"s": STOCK}, 150, FEES)
        result, rows = summarize(W, {"s": STOCK}, FEES, 150, 150, plan)
        self.assertEqual((result["missing_tools"], result["unfilled_assets"]), ("b", "s"))
        self.assertEqual({d["asset_status"] for d in rows}, {"missing_tool", "unfunded_under_constraints"})

    def test_asset_mapping_separates_tools_and_exposures(self):
        t = tools_catalog()
        self.assertEqual(t["110026"].asset, t["004744"].asset)
        self.assertEqual(t["110026"].asset, t["159915"].asset)
        self.assertNotIn("bond_mid_gov", mapping(t, "fund"))
        self.assertNotIn("bond_short_policy", mapping(t, "etf"))
        self.assertEqual(len(mapping(t, "mixed")), 6)

    def test_hhi_and_errors(self):
        result, _ = summarize(W, TOOLS, Fees(etf="low"), 500, 500, Plan({"s": 1, "b": 1}, "fixture"))
        self.assertAlmostEqual(result["hhi_excluding_cash"], 5/9)
        self.assertAlmostEqual(result["effective_assets"], 1.8)
        self.assertAlmostEqual(result["l1_error"], .4)
        self.assertAlmostEqual(result["squared_error"], .10)
        self.assertEqual(result["effective_5pct"], 2)

    def test_no_correlation_imputation(self):
        self.assertEqual(risk_evidence(), "unavailable_common_synchronized_covariance")
        with self.assertRaises(ValueError):
            risk_evidence([[1, None], [None, 1]])

    def test_historical_sample_is_three_way_strict(self):
        dates = common_observations(ROOT / RISK_SOURCE)
        self.assertEqual(len(dates), 1905)
        self.assertEqual(str(dates.date.min().date()), "2019-01-21")
        self.assertEqual(str(dates.date.max().date()), "2026-12-04")

    def test_milp_matches_independent_enumeration(self):
        for cap, old in product((250, 407, 507, 666, 900), (0, 100)):
            available = cap-old
            options = []
            for n, m in product(range(10), range(6)):
                x, y = 100*n, 200*m
                paid = x+y + sum(max(5, .0003*u)+.0002*u for u in (x, y) if u)
                if paid <= available:
                    options.append(abs(cap/2-x-old) + abs(cap/2-y))
            plan = optimize(W, TOOLS, available, FEES, {"s": old}, cap)
            result = abs(cap/2-100*plan.buys.get("s", 0)-old) + abs(cap/2-200*plan.buys.get("b", 0))
            self.assertEqual(plan.status, "optimal_solver_tolerance")
            self.assertAlmostEqual(result, min(options))

    def test_min_cost_and_min_cash_within_provided_error_cap(self):
        for objective in ("fee", "cash"):
            plan = optimize(W, TOOLS, 500, FEES, {}, 500, objective=objective, error_cap=.25)
            stats, _ = summarize(W, TOOLS, FEES, 500, 500, plan)
            self.assertLessEqual(stats["l1_error"], .25)
        self.assertEqual(optimize(W, {"s": STOCK}, 500, FEES, {}, 500,
                                  objective="fee", error_cap=.05).status, "infeasible")

    def test_buy_only_cannot_spend_existing_holding(self):
        plan, holdings, cash, _, _ = add_cash(W, TOOLS, {"s": 5}, 10, 30, FEES, "buy_only_milp")
        self.assertEqual((plan.buys, holdings, cash), ({}, {"s": 5}, 40))

    def test_buy_only_preserves_existing_quantities_and_cash(self):
        plan, holdings, cash, stats, _ = add_cash(W, TOOLS, {"s": 5}, 10, 200, FEES, "fill_gaps")
        self.assertEqual(holdings, {"s": 5, "b": 1})
        self.assertTrue(all(u >= 0 for u in plan.buys.values()))
        self.assertAlmostEqual(stats["invested"] + cash + stats["buy_fee"], 710)

    def test_channel_unverified_and_no_admission(self):
        plan = independent({"s": 1}, {"s": FUND}, 1000, FEES)
        stats, lines = summarize({"s": 1}, {"s": FUND}, FEES, 1000, 1000, plan)
        self.assertEqual(lines[0]["availability"], "unknown_channel_conditional")
        self.assertEqual(stats["evidence_grades"], "E3")

    def test_prior_threshold_positive_equal_to_slip(self):
        self.assertEqual(economic_threshold(2, 0, 0, 2, .0004), 200)
        self.assertIsNone(economic_threshold(2, 0, 5, 2, .0004))
        self.assertEqual(economic_threshold(2, 0, 5, 0, .01), 1000)
        self.assertEqual(economic_threshold(2, 3, 0, 2, .001), 200)

    def test_zero_threshold_extension_is_local(self):
        with self.assertRaises(ValueError):
            economic_threshold(2, 0, 0, 0, 0)
        self.assertEqual(threshold_for_b(2, 0, 0, 0, 0), 200)
        self.assertIsNone(threshold_for_b(2, 0, 5, 0, 0))

    def test_separate_batches_pay_separate_fees(self):
        for alg, expected_fees in (("new_cash_budget", 10.04), ("fill_gaps", 10.04)):
            _, held, cash, first, _ = add_cash({"s": 1}, TOOLS, {}, 0, 106, FEES, alg)
            _, _, _, second, _ = add_cash({"s": 1}, TOOLS, held, cash, 106, FEES, alg)
            self.assertAlmostEqual(first["buy_fee"] + second["buy_fee"], expected_fees)
        _, _, _, single, _ = add_cash({"s": 1}, TOOLS, {}, 0, 212, FEES, "fill_gaps")
        self.assertAlmostEqual(single["buy_fee"], 5.04)


if __name__ == "__main__":
    unittest.main()
