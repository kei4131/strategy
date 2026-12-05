from datetime import date, datetime, time
from decimal import Decimal
import json
import os
from pathlib import Path
import unittest

from portfolio_contract.calendar import (
    AssetOpen, ExecutionMode, Fact, MarkInput, SessionStatus, known_facts, next_open,
    observed_return_spans, value_sessions,
)
from portfolio_contract.demo import archived_boundaries, balance_examples, bank_extra_dates
from portfolio_contract.ledger import (
    Account, Dividend, RotationState, SHANGHAI, TARGETS, accrue_open_interest,
    capture_interest_base, look_through, transfer,
)
from portfolio_contract.schema import engine_input, validate

D=Decimal
day1=date(2026,1,5)
day2=date(2026,1,6)
day3=date(2026,1,7)
day4=date(2026,1,8)


def at(day,hour=9,minute=30):
    return datetime.combine(day,time(hour,minute),SHANGHAI)


def opened(asset,day,status=SessionStatus.OBSERVED,status_at=None):
    return AssetOpen(asset,day,at(day),True,status,D(2) if status==SessionStatus.OBSERVED else None,status_at)


def maybe_fill(rows,decision=None,end=None,mode=ExecutionMode.OBSERVED,assets=("159915","512890")):
    return next_open(rows,required_assets=assets,decision_at=decision or at(day1,16),valuation_date=day1,
                     replay_through=end or at(day4,16),mode=mode)


class LedgerTest(unittest.TestCase):
    def test_all_nominal_rows_keep_bond_half_and_total_one(self):
        self.assertEqual([TARGETS[x]["rotation"] for x in "ABCDE"],list(map(D,["0",".125",".25",".375",".5"])))
        for x in TARGETS.values():
            self.assertEqual(x["bond"],D(".5"))
            self.assertEqual(sum(x.values()),D(1))

    def test_external_funding_and_cost_do_not_reset_rotation(self):
        state=RotationState("growth", "dividend", "2025-12")
        origin=Account("unallocated",available_cash=100)
        target=Account("rotation",rotation_state=state)
        other=Account("bond",{"511010":100})
        books=[origin,target,other]
        prices={"511010":20}
        old=look_through(books,prices,TARGETS["C"])
        transfer(origin,target,40)
        self.assertEqual(look_through(books,prices,TARGETS["C"])["nav"],old["nav"])
        transfer(origin,target,10,fee=2)
        self.assertEqual(look_through(books,prices,TARGETS["C"])["nav"],old["nav"]-2)
        self.assertIs(target.rotation_state,state)
        self.assertEqual(origin.available_cash,D(48))

    def test_internal_trade_does_not_modify_other_cash_or_nominal(self):
        rotation=Account("rotation",available_cash=250)
        other=Account("dividend",available_cash=100)
        rotation.buy("159915",100,"2",2)
        self.assertEqual(rotation.available_cash,D(48))
        self.assertEqual(other.available_cash,D(100))
        self.assertEqual(TARGETS["C"]["dividend"],D(".25"))

    def test_waiting_cash_counts_as_nav_but_is_not_spendable(self):
        a=Account("rotation",waiting_cash=250)
        self.assertEqual(a.cash_total(),D(250))
        with self.assertRaises(ValueError):
            a.buy("159915",100,2)
        a.unreserve_waiting(200)
        a.buy("159915",100,2)
        self.assertEqual(a.waiting_cash,D(50))

    def test_dividend_receivable_payment_lock_and_release_no_free_pnl(self):
        a=Account("bond",{"511010":100})
        ev=Dividend("d1","511010",day1,day1,day2,day3,D("1.2"))
        right=a.snapshot_entitlement(ev,at(day1,15))
        values=lambda p:look_through([a],{"511010":p},TARGETS["C"])
        baseline=values("125")["nav"]
        a.accrue_dividend(ev,right,at(day2))
        self.assertEqual(values("123.8")["nav"],baseline)
        self.assertEqual(a.receivable["d1"],120)
        self.assertEqual(a.available_cash,0)
        with self.assertRaises(ValueError):
            a.buy("511010",1,100)
        with self.assertRaises(ValueError):
            a.settle_dividend(ev,at(day2,17),[])
        with self.assertRaises(ValueError):
            a.settle_dividend(ev,at(day3,17),[],confirmed_available_at=at(day3,10))
        a.settle_dividend(ev,at(day3,17),[at(day3),at(day4)])
        self.assertEqual(values("123.8")["nav"],baseline)
        self.assertEqual(a.cash_total(),120)
        a.release_spendable(at(day3,18))
        self.assertEqual(a.available_cash,0)
        a.release_spendable(at(day4))
        self.assertEqual(a.available_cash,120)
        self.assertEqual(values("123.8")["nav"],baseline)
        with self.assertRaises(ValueError):
            a.settle_dividend(ev,at(day4),[])

    def test_dividend_uses_record_date_position_and_prevents_rebooking(self):
        a=Account("bond",{"511010":100},available_cash=200)
        ev=Dividend("d1","511010",day1,day1,day2,day3,D(".5"))
        with self.assertRaises(ValueError):
            a.snapshot_entitlement(ev,at(day1,14))
        snapshot=a.snapshot_entitlement(ev,at(day1,15))
        a.buy("511010",1,100)
        a.accrue_dividend(ev,snapshot,at(day2))
        self.assertEqual(a.receivable["d1"],D(50))
        with self.assertRaises(ValueError):
            a.accrue_dividend(ev,snapshot,at(day2))

    def test_no_cash_rate_double_count_across_a_morning_transfer(self):
        a=Account("rotation",available_cash=100,waiting_cash=50)
        b=Account("bond",available_cash=0)
        close=capture_interest_base([a,b])
        transfer(a,b,100)
        accrue_open_interest([a,b],close,day2,".01")
        self.assertEqual(a.cash_total()+b.cash_total(),D("151.5"))
        self.assertEqual(b.available_cash,D(100))
        with self.assertRaises(ValueError):
            accrue_open_interest([a,b],close,day2,".01")

    def test_split_applied_once_with_audited_effective_time(self):
        a=Account("dividend",{"512890":101})
        with self.assertRaises(ValueError):
            a.apply_split("s","512890",2,effective_at=at(day2),as_of=at(day1))
        a.apply_split("s","512890",2,effective_at=at(day2),as_of=at(day2))
        self.assertEqual(a.positions["512890"],D(202))
        with self.assertRaises(ValueError):
            a.apply_split("s","512890",2,effective_at=at(day2),as_of=at(day3))
        with self.assertRaises(ValueError):
            a.apply_split("u","512890",D(".33"),effective_at=at(day2),as_of=at(day2))

    def test_exposures_aggregate_identical_symbol_and_liabilities(self):
        a=Account("rotation",{"159915":50,"512890":10},available_cash=5)
        b=Account("dividend",{"512890":20},accrued_fee=2)
        c=Account("bond",{"511520":100})
        x=look_through([a,b,c],{"159915":2,"512890":1,"511520":3},TARGETS["C"])
        self.assertEqual(x["nav"],433)
        self.assertEqual(x["securities"]["512890"],30)
        self.assertLess(abs(sum(x["weights"].values())-1),D("1e-26"))
        self.assertEqual(x["weights"]["liabilities"],D(-2)/433)

    def test_examples_include_drift_waiting_round_lots_and_cash_settlement(self):
        values,module,positions=balance_examples()
        self.assertEqual(len(values),10)
        self.assertNotEqual(module.query("example == 'natural_drift' and account == 'rotation'").actual.iloc[0],D(".25"))
        self.assertEqual(positions.query("example == 'round_lot_execution' and asset == '512890'").value.iloc[0],D(6784))
        nav=values.set_index("example").nav
        self.assertEqual(nav["pre_ex"],nav["spendable_cash"])


class CalendarContractTest(unittest.TestCase):
    def test_halt_remains_a_valuation_day_but_cannot_execute(self):
        rows=[opened("159915",day2,SessionStatus.HALTED),opened("512890",day2),
              opened("159915",day3),opened("512890",day3)]
        self.assertEqual(maybe_fill(rows),at(day3))
        p=list(value_sessions([MarkInput(day1,SessionStatus.OBSERVED,D(2)),MarkInput(day2,SessionStatus.HALTED,None)]))
        self.assertEqual(p[1].price,D(2))
        self.assertTrue(p[1].stale_price)
        with self.assertRaises(ValueError):
            AssetOpen("159915",day2,at(day2),True,SessionStatus.HALTED,D(2))

    def test_missing_quote_stays_missing_and_blocks_return(self):
        rows=[MarkInput(day1,SessionStatus.OBSERVED,D(10)),MarkInput(day2,SessionStatus.MISSING,None),
              MarkInput(day3,SessionStatus.HALTED,None),MarkInput(day4,SessionStatus.OBSERVED,D(11))]
        marks=list(value_sessions(rows))
        self.assertIsNone(marks[2].price)
        self.assertFalse(marks[2].stale_price)
        self.assertIsNone(list(observed_return_spans(rows,{}))[-1]["interval_holding_return"])

    def test_halt_and_split_at_resume_have_interval_return_only(self):
        r=[MarkInput(day1,SessionStatus.OBSERVED,D(10)),MarkInput(day2,SessionStatus.HALTED,None),
           MarkInput(day3,SessionStatus.OBSERVED,D("5.05"),D(2))]
        result=list(observed_return_spans(r,{}))[-1]
        self.assertEqual(result["observed_session_span"],2)
        self.assertIsNone(result["daily_return"])
        self.assertEqual(result["interval_holding_return"],D(".01"))

    def test_unpublished_nav_and_unknown_clock_cannot_power_decision(self):
        facts=[Fact("published_later",day1,D(3),at(day2,10,0)),Fact("unknown",day1,D(4),None,at(day3,15,0))]
        self.assertEqual(known_facts(facts,at(day2)),{})
        self.assertEqual(set(known_facts(facts,at(day2,10,1))),{"published_later"})
        self.assertNotIn("unknown",known_facts(facts,at(day4)))
        self.assertIn("unknown",known_facts(facts,at(day4),accept_seen_bound=True))

    def test_historical_status_and_true_point_in_time_are_separate(self):
        rows=[opened("159915",day2),opened("512890",day2),opened("159915",day3,status_at=at(day3,9)),
             opened("512890",day3,status_at=at(day3,9))]
        self.assertEqual(maybe_fill(rows),at(day2))
        self.assertEqual(maybe_fill(rows,mode=ExecutionMode.KNOWN),at(day3))

    def test_late_decision_cannot_use_elapsed_open(self):
        r=[opened("159915",day2,status_at=at(day2,9)),opened("159915",day3,status_at=at(day3,9))]
        self.assertEqual(maybe_fill(r,assets=("159915",),decision=at(day2,10),mode=ExecutionMode.KNOWN),at(day3))
        self.assertEqual(maybe_fill(r,assets=("159915",),decision=at(day2),mode=ExecutionMode.KNOWN),at(day3))

    def test_future_facts_and_future_openings_leave_past_unchanged(self):
        first=Fact("a",day1,D(1),at(day1,17))
        future=Fact("a",day2,D(2),at(day3,17))
        self.assertEqual(known_facts([first,future],at(day2)),known_facts([first],at(day2)))
        r=[opened("159915",day2),opened("512890",day2)]
        extra=[opened("159915",day4),opened("512890",day4)]
        self.assertEqual(maybe_fill(r+extra,end=at(day3,16)),maybe_fill(r,end=at(day3,16)))

    def test_two_archived_halts_and_bank_extra_observations(self):
        history,_=archived_boundaries()
        h=history[history.stale_price]
        self.assertEqual(h.asset.tolist(),["159915","512890"])
        self.assertTrue(h.raw_open.isna().all())
        self.assertEqual(len(history),18)
        rel=history[(history.asset=="512890") & (history.split_for_archived_valuation==2)].iloc[0]
        self.assertEqual(rel.observed_session_span,2)
        self.assertTrue(bank_extra_dates().exchange_tradable.eq(False).all())
        self.assertEqual(len(bank_extra_dates()),188)

    def test_schema_rejects_double_counted_cost_and_dividends(self):
        for layer,basis in (("index","index_total"),("etf_module","adjusted_total"),("etf_module","frozen_strategy")):
            with self.assertRaises(ValueError):
                engine_input(layer,basis,add_cash_distribution=True)
        with self.assertRaises(ValueError):
            engine_input("etf_module","frozen_strategy",subtract_internal_fee=True)
        with self.assertRaises(ValueError):
            engine_input("share_ledger","raw_plus_events",subtract_fund_fee=True)
        self.assertTrue(engine_input("share_ledger","raw_plus_events").consumes_corporate_actions)

    def test_examples_validate_and_null_reason_is_required(self):
        project=Path(__file__).resolve().parents[3]
        path=Path(os.environ.get("PORTFOLIO_CONTRACT_EXAMPLES",
             str(project/"results_stage5/portfolio_contract/contract_examples.json")))
        d=json.loads(path.read_text("utf-8"))
        for name in ("asset","strategy","events"):
            key="event" if name=="events" else name
            self.assertTrue(d[name])
            for sample in d[name]:
                validate(key,sample)
        sample=dict(d["asset"][0],null_reasons={})
        with self.assertRaises(ValueError):
            validate("asset",sample)
