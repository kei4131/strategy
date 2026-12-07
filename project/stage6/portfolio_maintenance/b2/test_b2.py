"""Direct checks of booked numbers, failures, immutability and B1 adaptation."""
from copy import deepcopy
from dataclasses import replace
import unittest

from ..b1.scenarios import registered as b1_registered
from .adapter import proposed_intents
from .contract import Invalid, Q
from .engine import Machine
from .precision import commissions, rounded
from .scenarios import Scenario, fail_at, opening, pressure, registered, summarize


class LifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = {s.id: s for s in registered()}

    def sample(self, code):
        return self.fixtures[code].run()

    def test_registered_matrix_and_event_conservation(self):
        self.assertEqual(len(self.fixtures), 26)
        for name, case in self.fixtures.items():
            with self.subTest(case=name):
                _, states = case.run()
                for output, book, _, _ in states:
                    if output.status.startswith("applied"):
                        self.assertEqual(output.residual, 0)
                        self.assertFalse(any(output.unit_residuals.values()))
                        book.validate()

    def test_plan_and_submission_do_not_create_positions(self):
        _, states = self.sample("N01")
        reserved = states[2][1]
        submitted = states[3][1]
        accepted = states[4][1]
        self.assertEqual(reserved.totals()["committed"], 218)
        self.assertEqual(submitted.totals()["order_locked"], 218)
        self.assertEqual(submitted.orders["o"].status, "submitted")
        self.assertEqual(accepted.orders["o"].status, "accepted")
        self.assertEqual(accepted.holdings("ETF"), 0)
        self.assertEqual(accepted.totals()["economic_value"], 1000)

    def test_pending_buy_units_not_yet_settled_or_sellable(self):
        _, states = self.sample("N01")
        after_fill = states[5][1]
        after_pay = states[6][1]
        self.assertEqual((after_fill.holdings("ETF"), after_fill.positions["ETF"].settled), (100,0))
        self.assertEqual(after_fill.totals()["payable"], 205)
        self.assertEqual(after_pay.totals()["payable"], 0)
        self.assertEqual(after_pay.positions["ETF"].sellable, 0)
        self.assertEqual(states[7][1].positions["ETF"].sellable, 100)

    def test_authorization_application_and_repeat(self):
        _, states = self.sample("N02")
        failed, book, _, _ = states[8]
        self.assertEqual(failed.status, "rejected")
        self.assertEqual(book.grant_totals("g"), (0,436))
        self.assertEqual(book.available(False), 564)

    def test_partial_cancel_release_only_after_ack(self):
        _, states = self.sample("E03")
        self.assertEqual(states[5][1].totals()["order_locked"], 218)
        self.assertEqual(states[6][1].orders["o"].status, "partial")
        self.assertEqual(states[6][1].totals()["order_locked"], 218)
        self.assertEqual(states[7][1].totals()["order_locked"], 85)
        self.assertEqual(states[7][1].orders["o"].status, "canceled")

    def test_unknown_outstanding_grant_expiration(self):
        _, states = self.sample("E04")
        self.assertTrue(states[4][1].orders["o"].uncertain)
        self.assertEqual(states[5][0].status, "rejected")
        self.assertEqual(states[6][1].grants["g"].state, "expired")
        self.assertFalse(states[-1][1].orders["o"].uncertain)
        self.assertEqual(states[-1][1].orders["o"].status, "accepted")

    def test_sell_cash_permission_and_withdrawal_are_separate(self):
        _, states = self.sample("N04")
        self.assertEqual(states[5][1].totals()["receivable"], 195)
        self.assertEqual(states[7][1].totals()["held_settlement_cash"], 100)
        self.assertEqual(states[9][1].totals()["free_for_trade"], 195)
        self.assertEqual(states[9][1].totals()["withdrawable"], 0)
        self.assertEqual(states[10][1].totals()["withdrawable"], 95)

    def test_positive_explicit_reuse_of_sale_proceeds(self):
        case = Scenario("extra", "sale proceeds explicitly reusable", opening(cash=0, etf=100))
        case.authority(sale_cash=True)
        case.order(side="sell")
        case.execution(side="sell")
        case.settle(receive=195)
        case.add("cash_available", source="fill", amount=195, availability="trade")
        case.order("reuse", size=100, price=1, fee=5)
        m, _ = case.run()
        b = m.snapshot()
        self.assertEqual(b.orders["reuse"].reserve, {"trade:fill": 105})
        self.assertEqual((b.totals()["withdrawable"], b.available(True)), (0,90))

    def test_fund_pending_right_and_no_invented_fund_units(self):
        _, states = self.sample("N05")
        book = states[5][1]
        self.assertEqual(book.totals()["free_base"], 900)
        self.assertEqual(book.totals()["transition_right"], 100)
        self.assertEqual(book.holdings("FUND"), 0)
        self.assertEqual(states[-1][1].holdings("FUND"), Q("49.50"))

    def test_full_and_partial_settlement_status(self):
        _, states = self.sample("E07")
        self.assertEqual(states[5][1].fills["fill"].settlement(states[5][1].orders["o"]), "pending")
        self.assertEqual(states[6][1].fills["fill"].settlement(states[6][1].orders["o"]), "partial")

    def test_independent_fee_alternatives_and_cents(self):
        self.assertEqual(commissions((80,120), ".0003", 5, 5), (5,10,5))
        self.assertEqual(commissions((), ".0003", 5, 0), (0,0,0))
        self.assertEqual(rounded("200.005"), Q("200.01"))
        self.assertEqual(rounded("200.005", mode="down"), 200)
        self.assertEqual(rounded("47.375", step=Q(".01")), Q("47.38"))
        self.assertEqual(self.sample("P02")[0].snapshot().fills["fill"].received_cash, 5)

    def test_late_fact_booked_with_shortfall_and_resolved_payment(self):
        _, states = self.sample("E05")
        self.assertEqual(states[7][0].status, "applied_with_alert")
        self.assertEqual(states[7][1].totals()["payable"], 85)
        self.assertEqual(states[7][1].totals()["free_base"], 1000)
        self.assertEqual(states[-1][1].totals()["payable"], 0)
        self.assertTrue(states[-1][3])

    def test_duplicate_reconciliation_and_raw_conflict_preservation(self):
        _, states = self.sample("D01")
        self.assertEqual(sum(o.status == "duplicate" for o, *_ in states), 6)
        m, _ = self.sample("D02")
        self.assertEqual([item.event["amount"] for item in m.history[:3]], [100,200,500])
        self.assertEqual(m.snapshot().cash["base"], 1100)

    def test_early_notice_and_partial_order_chronology(self):
        m, records = self.sample("E08")
        self.assertFalse(m.pending)
        self.assertTrue(records[5][2])
        self.assertEqual(records[5][0].status, "deferred")
        _, records = self.sample("D04")
        self.assertEqual(records[7][1].orders["o"].status, "filled")
        self.assertEqual(records[8][1].orders["o"].status, "filled")

    def test_atomic_mutation_and_replay(self):
        m, records = self.sample("D05")
        self.assertEqual(records[4][1], records[5][1])
        self.assertEqual(records[5][0].event["gross"], "200")
        self.assertEqual(next(iter(records[5][2].values()))["ref"], "fill")
        self.assertEqual(m.snapshot().holdings("ETF"), 100)

    def test_stage_faults_keep_opening_book(self):
        for where in ("parse", "validate", "permission", "mutated", "verified"):
            with self.subTest(where=where):
                m = Machine.start(opening())
                snapshot = m.snapshot()
                event = dict(id="i", kind="deposit", amount=50, at=1, received=1,
                             ref="transfer1", evidence="synthetic_confirmed")
                self.assertEqual(m.apply(event, fault=fail_at(where)).status, "fault")
                self.assertEqual(snapshot, m.snapshot())
                self.assertEqual(m.history[0].event, event)

    def test_initialization_failure_and_input_isolation(self):
        raw = opening()
        before = deepcopy(raw)
        broken = Machine.start(raw, fault=fail_at("initialize"))
        self.assertEqual(broken.initialization.status, "fault")
        self.assertIsNone(broken.snapshot())
        self.assertEqual(raw, before)
        raw["cash"] = -1
        rejected = Machine.start(raw)
        self.assertEqual(rejected.initialization.status, "rejected")
        self.assertEqual(rejected.initialization.event["cash"], -1)
        self.assertEqual(Machine.start({}).initialization.status, "rejected")
        self.assertIsNone(rejected.snapshot())

    def test_missing_mark_does_not_turn_into_zero(self):
        raw = opening(etf=100)
        raw["positions"]["ETF"]["mark"] = None
        m = Machine.start(raw)
        self.assertIsNone(m.snapshot().totals()["economic_value"])
        self.assertEqual(m.snapshot().holdings("ETF"), 100)

    def test_bad_refund_rejected_and_paid_claim_retained(self):
        s = Scenario("balance", "misstated refund")
        s.authority()
        s.order(code="FUND")
        s.add("fund_pay", order="o", amount=100)
        s.add("fund_confirm", order="o", code="FUND", side="buy", units=49, nav=2,
              net=98, fee=1, refund=0, result="rejected")
        m, _ = s.run()
        self.assertEqual(m.snapshot().totals()["transition_right"], 100)
        self.assertEqual(m.snapshot().holdings("FUND"), 0)
        self.assertEqual(len(m.alerts), 1)

    def test_notification_retransmission_keeps_received_metadata_without_duplicate_cash(self):
        m = Machine.start(opening())
        e = dict(id="first", kind="deposit", amount=50, ref="cash",
                 evidence="synthetic_confirmed", at=1, received=1)
        self.assertEqual(m.apply(e).status, "applied")
        self.assertEqual(m.apply(dict(e, received=3)).status, "duplicate")
        self.assertEqual(m.history[-1].event["received"], 3)
        self.assertEqual(m.snapshot().totals()["free_base"], 1050)

    def test_halt_and_same_session_sale_blocked(self):
        s = Scenario("halt", "stop and share availability")
        s.authority()
        s.add("market", code="ETF", tradable="halted")
        s.add("reserve", order="bad", grant="g", code="ETF", side="buy", size=100,
              price_cap=2, amount=205, fee_buffer=5, result="rejected")
        s.add("market", code="ETF", tradable="open")
        s.order()
        s.execution(session=5)
        s.settle(units=100, pay=205, session=5)
        s.add("shares_available", fill="fill", units=100, session=5, result="rejected")
        s.add("shares_available", fill="fill", units=100, session=6)
        m, _ = s.run()
        self.assertEqual(m.snapshot().positions["ETF"].sellable, 100)
        self.assertEqual(len(m.alerts), 1)

    def test_sell_odd_lot_and_whole_share_rule(self):
        s = Scenario("odd", "complete odd-lot exit", opening(etf=99))
        s.authority()
        s.add("reserve", order="bad", grant="g", code="ETF", side="sell", size=90, result="rejected")
        s.order(side="sell", size=99)
        s.execution(side="sell", units=99)
        m, _ = s.run()
        self.assertEqual(m.snapshot().holdings("ETF"), 0)

    def test_unfunded_actual_fee_over_reserve_kept(self):
        s = Scenario("fee-top-up", "confirmed fee beyond reserve")
        s.authority(cap=218)
        s.order()
        s.execution(final=False)
        s.add("fee", fill="fill", previous_fee=5, fee=20, fee_final=True, result="applied_with_alert")
        s.settle(pay=220, result="deferred")
        m, _ = s.run()
        self.assertEqual(m.snapshot().totals()["payable"], 220)
        self.assertEqual(m.snapshot().totals()["order_locked"], 218)
        self.assertEqual(m.snapshot().fills["fill"].paid, 0)

    def test_underfunded_confirmed_settlement_replayed_after_topup(self):
        s = Scenario("topup", "settlement evidence waits for explicit free cash reservation")
        s.authority(cap=218)
        s.order()
        s.execution(fee=20, price="2.09", result="applied_with_alert")
        transfer = s.settle(pay=229, units=100, result="deferred")
        s.add("fund_due", order="o", amount=11)
        s.add("review", evidence="reviewed", target=transfer["id"])
        m, _ = s.run()
        book = m.snapshot()
        self.assertEqual((book.totals()["payable"], book.totals()["free_base"]), (0,771))
        self.assertEqual((book.holdings("ETF"), book.fills["fill"].paid), (100,229))
        self.assertFalse(m.pending)
        self.assertTrue(m.alerts)

    def test_old_market_observation_cannot_override_current_price(self):
        s = Scenario("market-clock", "old market observation after a later mark", opening(etf=100))
        s.add("deposit", amount=1)
        s.add("market", code="ETF", mark=3, tradable="halted")
        s.add("market", code="ETF", mark=2, tradable="open", at=1, result="rejected")
        m, _ = s.run()
        self.assertEqual(m.snapshot().positions["ETF"].mark, 3)
        self.assertEqual(m.snapshot().positions["ETF"].tradable, "halted")

    def test_zero_unconfirmed_opening_and_invalid_event_numbers(self):
        raw = opening()
        raw["cash"] = float("inf")
        self.assertEqual(Machine.start(raw).initialization.status, "rejected")
        m = Machine.start(opening())
        event = dict(id="invalid", kind="deposit", amount=float("nan"), ref="cash",
                     evidence="synthetic_confirmed", at=1, received=1)
        self.assertEqual(m.apply(event).status, "rejected")
        self.assertEqual(m.snapshot().totals()["economic_value"], 1000)

    def test_same_request_never_silently_reused(self):
        s = Scenario("request", "reuse original request")
        s.authority()
        s.order(accept=False)
        s.add("unsent", order="o", evidence="synthetic_confirmed")
        s.add("retry_check", order="o")
        s.add("reserve", order="o2", grant="g", code="ETF", side="buy", size=100,
              price_cap=2, amount=205, fee_buffer=5)
        s.add("submit", order="o2", request="request/o", result="rejected")
        m, _ = s.run()
        self.assertEqual(m.snapshot().orders["o2"].status, "ready")

    def test_stable_independent_pressure_truth_and_replay(self):
        for case in pressure():
            first, _ = case.run()
            second, _ = case.run()
            self.assertEqual(first.snapshot(), second.snapshot())
            self.assertEqual(first.history, second.history)
            self.assertEqual(summarize(first)["economic_value"], case.expected["economic_value"])

    def test_b1_adapter_requires_authorized_simulation_boundary(self):
        case = next(x for x in b1_registered() if x.id == "G-exact")
        from ..b1.run import injected
        plan = injected(case, "R5")
        ticket = plan.projection.tickets[0]
        with self.assertRaises(Invalid):
            proposed_intents(plan, etf_limits={})
        intents = proposed_intents(plan, etf_limits={ticket.code: ("1.25", 131, 6)})
        self.assertEqual(intents, (dict(code=ticket.code, side="buy", size="100",
                                        price_cap="1.25", amount=131, fee_buffer=6),))
        with self.assertRaises(Invalid):
            proposed_intents(replace(plan, status="internal_error"), etf_limits={})


if __name__ == "__main__":
    unittest.main()
