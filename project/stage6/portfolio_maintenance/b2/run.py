"""Generate the preregistered B2 artifacts from synthetic events."""
import argparse
import csv
from dataclasses import asdict, is_dataclass
from decimal import Decimal
import json
from pathlib import Path
import platform
import sys

import numpy
import scipy

from ..run_a import ROOT, digest, freeze_check
from .contract import Q
from .precision import commissions, rounded
from .scenarios import N_RANDOM, SEED, pressure, registered, summarize


def printable(item):
    if type(item) is Q:
        check = item.denominator
        for divisor in (2, 5):
            while not check % divisor:
                check //= divisor
        return format(Decimal(item.numerator) / Decimal(item.denominator), "f") if check == 1 else str(item)
    if is_dataclass(item):
        return asdict(item)
    raise TypeError(type(item).__name__)


def pack(item):
    return json.dumps(item, default=printable, ensure_ascii=False, sort_keys=True)


def show(value):
    if type(value) is Q:
        return printable(value)
    if isinstance(value, (dict, tuple, list)):
        return pack(value)
    return value


def csv_write(path, rows):
    rows = list(rows)
    columns = tuple(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows({k: show(v) for k,v in row.items()} for row in rows)


def collect(case):
    machine, states = case.run()
    repeated, _ = case.run()
    assert machine.snapshot() == repeated.snapshot() and machine.history == repeated.history
    return states, summarize(machine)


def state_row(case, sequence, state):
    outcome, book, pending, alarms = state
    event = outcome.event
    order = book.orders.get(event.get("order"))
    fill = book.fills.get(event.get("fill", event.get("ref")))
    grants = {gid:book.grant_totals(gid) for gid in book.grants}
    return {
        "case": case, "sequence": sequence, "notice_id": event["id"], "kind": event["kind"],
        "occurred_at": event["at"], "received_at": event["received"], "status": outcome.status,
        "reason": outcome.reason, **book.totals(),
        "assets": {c: {"economic_units": book.holdings(c), "settled":p.settled,
                       "sellable":p.sellable, "unreserved_sellable":book.sell_remaining(c),
                       "mark":p.mark, "market_status":p.tradable} for c,p in book.positions.items()},
        "orders": {k: {"state":o.status, "request":o.request, "reserved_sources":o.reserve,
                       "filled_amount_or_shares":o.filled, "claim":o.claim, "refund_due":o.refund,
                       "cancel_requested":o.cancel_requested, "uncertain":o.uncertain}
                   for k,o in book.orders.items()},
        "order_state": order.status if order else None,
        "settlement_state": fill.settlement(book.orders[fill.order]) if fill else None,
        "fill_amount": fill.gross if fill else None, "fill_fee": fill.fee if fill else None,
        "fill_units": fill.units if fill else None,
        "grant_consumed_committed":grants, "confirmed_free_wallets":book.cash,
        "unresolved_event_ids":tuple(pending), "review_alerts":alarms,
    }


def main(output):
    output.mkdir(exist_ok=True, parents=True)
    if any(output.iterdir()):
        raise ValueError("B2 output directory must be empty")
    freeze = freeze_check()
    summary, paths, checks, external, stress = [], [], [], [], []
    all_counts = {}
    cases = tuple(registered())
    with (output/"registered_events.jsonl").open("w", encoding="utf-8", newline="\n") as events:
        for case in cases:
            states, stats = collect(case)
            events.write(pack(dict(case=case.id, opening=case.raw, expected=case.expected,
                                   events=[{"raw": e, "fault": fault, "expected_status": expected}
                                           for e,fault,expected in case.events])) + "\n")
            summary.append(dict(id=case.id, description=case.description, events=len(states),
                                initial_economic=states[0][0].before["economic_value"],
                                expected=case.expected, **stats, matched=True, replay_matches=True))
            for sequence, state in enumerate(states, 1):
                entry = state_row(case.id, sequence, state)
                paths.append(entry)
                outcome = state[0]
                status = outcome.status
                all_counts[status] = all_counts.get(status, 0) + 1
                if status.startswith("applied"):
                    checks.append(dict(case=case.id, sequence=sequence, notice=entry["notice_id"],
                                       kind=entry["kind"], before=outcome.before["economic_value"],
                                       after=outcome.after["economic_value"],
                                       expected_delta=outcome.expected_delta, residual=outcome.residual,
                                       unit_residuals=outcome.unit_residuals))
                if status != "applied":
                    external.append(dict(case=case.id, sequence=sequence, notice=entry["notice_id"],
                                         state=status, reason=outcome.reason, pending=entry["unresolved_event_ids"],
                                         alerts=entry["review_alerts"], raw=outcome.event))
    for case in pressure():
        states, stats = collect(case)
        applied = [o for o, *_ in states if o.status.startswith("applied")]
        assert all(o.residual == 0 and not any(o.unit_residuals.values()) for o in applied)
        stress.append(dict(case=case.id, events=len(states), checked=len(applied),
                           duplicate_count=sum(o.status == "duplicate" for o,*_ in states),
                           expected_end=case.expected["economic_value"], actual_end=stats["economic_value"],
                           expected_cash=case.expected["free_base"], actual_cash=stats["free_base"],
                           expected_units=100, actual_units=stats["etf"], seed=SEED,
                           replay_matches=True, max_money_residual=0))
    cost_rows = []
    for gross in ((), (80,120), (10000,12000)):
        for mode in ("half_up","down"):
            actual = 0 if not gross else 5 if len(gross) == 2 and gross[0] < 100 else Q("6.65")
            a, p, x = commissions(gross, ".0003", 5, actual, mode=mode)
            cost_rows.append(dict(gross=gross, mode=mode, aggregate=a, by_trade=p,
                                  externally_confirmed=x, booked_in_projection="external evidence only"))
    rounding = [dict(kind=name, initial=example, step=".01", half_up=rounded(example),
                     down=rounded(example, mode="down"))
                for name, example in (("rmb","200.005"), ("fund_units","47.375"), ("fee","5.005"))]
    for name, rows in {
        "scenario_matrix":summary, "event_ledger":paths, "conservation":checks, "exceptions":external,
        "pressure_replay":stress, "commissions":cost_rows, "rounding":rounding, "frozen_check":freeze,
    }.items():
        csv_write(output/f"{name}.csv", rows)
    if (len(stress) != N_RANDOM or
            any(row["residual"] != 0 or any(row["unit_residuals"].values()) for row in checks)):
        raise ArithmeticError("Unexpected unverified preregistered observation")
    log = [
        f"registered={len(cases)} events={len(paths)} checked={len(checks)} statuses={pack(all_counts)}",
        f"pressure={len(stress)} seed={SEED} events={sum(row['events'] for row in stress)} "
        f"checked={sum(row['checked'] for row in stress)} duplicates={sum(row['duplicate_count'] for row in stress)}",
        f"frozen={len(freeze)} matched={sum(row['match'] for row in freeze)}",
        f"Python={platform.python_version()} NumPy={numpy.__version__} SciPy={scipy.__version__}",
    ]
    (output/"run.log").write_text("\n".join(log)+"\n", encoding="utf-8")
    module = Path(__file__).resolve().parent
    file_list = [*module.glob("*.py"), *module.parent.glob("*.py"),
                 *(module.parent/"b1").glob("*.py"), ROOT/"project/results_stage4/frozen_baseline.json",
                 ROOT/"06-第六阶段/6.3.5-B2/实验预登记.md",
                 ROOT/"06-第六阶段/历史档案/6.3.5-B2原始任务.md",
                 ROOT/"project/stage5/portfolio_contract/README.md",
                 ROOT/"project/results_stage6/tool_selection/tool_candidates.csv"]
    manifest = dict(version="maintenance-b2-v1", seed=SEED, pressure_sequences=N_RANDOM,
                    preregister_commit="37158ab00ba1344a8c9cbca8b39b7deb4b8f1321",
                    previous_delivery="3e8ef8c4cbfea4e6e7a06a39bb052ed6e3df9d73",
                    calculation="exact Fraction; cent cash, conditional two-place fund shares",
                    fixtures="all synthetic, no market download",
                    python=platform.python_version(), numpy=numpy.__version__, scipy=scipy.__version__,
                    result_sha256={p.name:digest(p) for p in sorted(output.iterdir())},
                    inputs_sha256={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(file_list)})
    (output/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n",
                                        encoding="utf-8")
    print(*log, sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
