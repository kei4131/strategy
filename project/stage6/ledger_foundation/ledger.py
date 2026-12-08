"""Signed cash journal and evidence-aware household summaries."""
from collections import defaultdict
from copy import deepcopy
from fractions import Fraction


def number(value):
    """Use exact base-ten source amounts without accepting binary floats."""
    if isinstance(value, bool) or not isinstance(value, (int, str, Fraction)):
        raise ValueError("amount must be an integer or exact string")
    return Fraction(value)


def nonnegative(value):
    value = number(value)
    if value < 0:
        raise ValueError("negative balance amount")
    return value


def reconcile(opening, closing, movements, review):
    ids = [m["id"] for m in movements]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate confirmed movement")
    known_end = nonnegative(opening) + sum(number(m["delta"]) for m in movements)
    residual = known_end - nonnegative(closing)
    confirmed = review == "confirmed" and residual >= 0
    return {
        "known_end": known_end, "residual": residual,
        "ordinary": residual if confirmed else None,
        "unexplained": 0 if confirmed else residual,
        "status": "reconciled" if confirmed else "pending",
    }


def cycle(old, next, margin, income):
    if income not in {"early", "on_time", "delayed", "interrupted", "irregular"}:
        raise ValueError("unknown income timing")
    obligations = {}
    for line in [*old, *next]:
        value = nonnegative(line["remaining"]), line["paid"]
        key = line["id"]
        if key in obligations and obligations[key] != value:
            return {"target": None, "unpaid": None, "status": "pending"}
        obligations[key] = value
    unpaid = {key: amount for key, (amount, paid) in obligations.items() if not paid}
    return {
        "target": None if margin is None else sum(unpaid.values()) + nonnegative(margin),
        "unpaid": sorted(unpaid), "status": "unknown" if margin is None else "confirmed",
    }


def coverage(items):
    checks = {}
    amounts = {}
    for name, item in items.items():
        target = item.get("target")
        eligible = item.get("eligible")
        status, ratio = "unknown", None
        if (target is not None and item.get("target_evidence", "confirmed") == "confirmed"
                and item.get("target_freshness", "current") == "current"
                and item.get("target_reconciliation", "clear") == "clear"):
            target = nonnegative(target)
            if target == 0 and item.get("no_need") is True:
                status = "no_need"
                amounts[name] = (0, 0)
            elif (target > 0 and eligible is not None
                  and item.get("evidence", "confirmed") == "confirmed"
                  and item.get("freshness", "current") == "current"
                  and item.get("reconciliation", "clear") == "clear"):
                eligible_amount = nonnegative(eligible)
                ratio = eligible_amount / target
                amounts[name] = (target, eligible_amount)
                status = "satisfied" if ratio >= 1 else "insufficient"
        checks[name] = {"status": status, "ratio": ratio}
    states = {check["status"] for check in checks.values()}
    if "insufficient" in states:
        joint = "pause"
    elif not states or "unknown" in states:
        joint = "undetermined"
    else:
        joint = "safeguards_met"
    result = {"items": checks, "joint": joint}
    if {"emergency", "special"} <= checks.keys():
        result["necessary_reserve"] = necessary_reserve(checks, amounts)
    return result


def necessary_reserve(checks, amounts):
    names = ("emergency", "special")
    states = {checks[key]["status"] for key in names}
    status = "insufficient" if "insufficient" in states else "unknown"
    if any(key not in amounts for key in names):
        return {"target": None, "matched_funds": None, "ratio": None, "status": status}
    target = sum(amounts[key][0] for key in names)
    # Each supplied amount refers to a disjoint qualifying pocket.
    # Excess tied to one purpose cannot be used to fill a different purpose.
    matched = sum((Fraction(min(amounts[key])) for key in names), Fraction(0))
    status = "no_need" if target == 0 else "satisfied" if matched == target else "insufficient"
    return {"target": target, "matched_funds": matched,
            "ratio": matched / target if target else None, "status": status}


POOLS = {"life", "reserve", "invest", "unassigned"}
SAVING_OFFSETS = {"income", "consumption", "household_expense", "consumption_refund"}


class CashJournal:
    """Record confirmed cash events independently of later compliance judgments."""

    def __init__(self):
        self.balances = defaultdict(Fraction)
        self.events = {}
        self.sources = {}
        self.reversed = set()
        self.replaced = set()
        self.saving = Fraction(0)
        self.violations = []
        self.cash_history = [Fraction(0)]

    @staticmethod
    def _content(event):
        return {key: value for key, value in event.items() if key not in {"id", "source_key"}}

    def post(self, event):
        event_id = event["id"]
        source_key = event.get("source_key")
        if event_id in self.events:
            original = self.events[event_id][0]
            return "already_posted" if event == original else "id_conflict"
        if source_key and source_key in self.sources:
            original = self.events[self.sources[source_key]][0]
            return "already_posted" if self._content(event) == self._content(original) else "source_conflict"

        reversal = event.get("reverses")
        correction = event.get("corrects")
        legs = event["legs"]
        if reversal:
            if correction or legs or reversal not in self.events or reversal in self.reversed:
                return "invalid_reversal"
            original, original_legs = self.events[reversal]
            if original.get("reverses"):
                return "invalid_reversal"
            legs = [{**leg, "amount": -number(leg["amount"])} for leg in original_legs]
        if correction and (correction not in self.reversed or correction in self.replaced):
            return "invalid_correction"
        if len(legs) < 2 or sum(number(leg["amount"]) for leg in legs) != 0:
            return "unbalanced"

        updates = defaultdict(Fraction)
        saving_change = Fraction(0)
        controlled = event.get("kind") == "controlled_move"
        for leg in legs:
            amount = number(leg["amount"])
            if "outside" in leg:
                if controlled or "account" in leg or "pool" in leg:
                    return "invalid_leg"
                if leg["outside"] in SAVING_OFFSETS:
                    saving_change -= amount
                continue
            if not leg.get("account") or leg.get("pool") not in POOLS:
                return "invalid_leg"
            updates[leg["account"], leg["pool"], leg.get("purpose", "default")] += amount
        if not updates:
            return "invalid_leg"
        if controlled and any(self.balances.get(key, 0) + delta < 0 for key, delta in updates.items()):
            return "insufficient_source"
        for key, delta in updates.items():
            self.balances[key] += delta
        self.saving += saving_change
        self.events[event_id] = (deepcopy(event), deepcopy(legs))
        if source_key:
            self.sources[source_key] = event_id
        if reversal:
            self.reversed.add(reversal)
        if correction:
            self.replaced.add(correction)
        if event.get("compliance") == "violation":
            self.violations.append(event_id)
        self.cash_history.append(sum(self.balances.values()))
        return "posted"

    def summary(self):
        accounts, pools = defaultdict(Fraction), defaultdict(Fraction)
        for (account, pool, _purpose), balance in self.balances.items():
            accounts[account] += balance
            pools[pool] += balance
        unassigned = pools.pop("unassigned", Fraction(0))
        cash = sum(accounts.values())
        if cash != sum(pools.values()) + unassigned:
            raise AssertionError("cash attribution does not reconcile")
        return {
            "cash": cash,
            "accounts": {key: v for key, v in sorted(accounts.items()) if v},
            "pools": {key: v for key, v in sorted(pools.items()) if v},
            "unassigned": unassigned,
            "record_count": len(self.events),
            "household_saving": self.saving,
            "violations": list(self.violations),
        }


def journal(events, at=()):
    book = CashJournal()
    outcomes = [book.post(event) for event in events]
    return {
        **book.summary(), "outcomes": outcomes,
        "views": [book.cash_history[point] for point in at],
    }
