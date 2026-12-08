"""Operation requests and confirmed receipts use separate paths."""
from copy import deepcopy
from fractions import Fraction

from ..ledger_foundation.ledger import nonnegative
from .policy import instant


AUTH_TYPES = {"allocation", "rebalance", "risk_reduction", "fee_exception"}
SCOPE_KEYS = ("subject", "need", "asset", "side", "purpose")
DEFAULT_RULES = ({"version": "V1", "from": "2026-01-01T00:00:00Z"},)


def rule_at(rules, at):
    eligible = [(instant(rule["from"]), rule["version"]) for rule in rules
                if instant(rule["from"]) <= instant(at)]
    if not eligible:
        return None
    latest = max(point for point, _ in eligible)
    versions = [version for point, version in eligible if point == latest]
    return versions[0] if len(versions) == 1 else None


def precheck(request, opening, authorizations, rules):
    """An allowed output only moves a request to a later check."""
    def outcome(state, reason=None):
        return {"state": state, "reason": reason, "executed": False, "operation_authorized": False}

    if request.get("order_state") == "unknown":
        return outcome("blocked", "unknown_order")
    if request.get("order_state") != "clear":
        return outcome("evidence_insufficient", "order_evidence")
    if request.get("risk_review") == "pending":
        return outcome("blocked", "risk_review")
    if request.get("safeguards") == "pause":
        return outcome("blocked", "safeguard_gap")
    if request.get("safeguards") != "safeguards_met" or not request.get("funds_ref"):
        return outcome("evidence_insufficient", "safeguard_or_funds_evidence")
    if request.get("cooling") not in {None, "exempt", "time_satisfied"}:
        return outcome("blocked", "cooling")
    version = rule_at(rules, request["at"])
    if version is None or request.get("rule") != version:
        return outcome("evidence_insufficient", "rule_version")
    gross, fee = nonnegative(request["amount"]), nonnegative(request["fee"])
    if not gross:
        return outcome("blocked", "empty_request")
    if request["side"] == "buy" and gross + fee > nonnegative(opening["free"]):
        return outcome("blocked", "cash_shortfall")
    if request["side"] == "sell" and (
            request.get("units") is None or nonnegative(request["units"]) > nonnegative(opening["units"])):
        return outcome("evidence_insufficient", "sale_quantity")
    if request.get("kind") not in AUTH_TYPES - {"fee_exception"}:
        return outcome("evidence_insufficient", "operation_kind")
    if fee/gross > Fraction(1, 100):
        return outcome("blocked", "ordinary_fee_cap")
    # This reference handles ordinary maintenance only. A distinct, authenticated
    # special risk contract would have a separate precheck entry.
    def in_scope(auth, kind):
        return (auth.get("kind") == kind and auth.get("rule") == version
                and all(auth.get(k) == request.get(k) and bool(request.get(k)) for k in SCOPE_KEYS))

    def active(auth):
        return (auth.get("proof", {}).get("verified") is True and bool(auth["proof"].get("ref"))
                and instant(auth["from"]) <= instant(request["at"]) < instant(auth["until"])
                and (not auth.get("cancelled_at") or instant(request["at"]) < instant(auth["cancelled_at"])))

    matches = [auth for auth in authorizations if in_scope(auth, request["kind"])]
    if not authorizations:
        return outcome("user_decision", "authorization_missing")
    if not matches:
        return outcome("blocked", "authorization_scope")
    valid = [auth for auth in matches if active(auth)]
    if not valid:
        return outcome("blocked", "expired_or_inactive")
    approved = [auth for auth in valid
                if gross + nonnegative(auth.get("used_before", "0")) <= nonnegative(auth["limit"])
                and fee <= nonnegative(auth["fee_limit"])]
    if len(approved) != 1:
        return outcome("blocked" if not approved else "user_decision",
                       "authorization_amount_or_fee" if not approved else "ambiguous_authorization")
    if fee/gross > Fraction(1, 200):
        exceptions = [auth for auth in authorizations
                      if in_scope(auth, "fee_exception") and active(auth)
                      and gross <= nonnegative(auth["limit"]) and fee <= nonnegative(auth["fee_limit"])]
        if len(exceptions) != 1 or not request.get("improvement_evidence"):
            return outcome("user_decision", "fee_exception_needed")
    return outcome("eligible_for_next_check")


def record_receipts(raw, cutoff=None):
    """Keep confirmed evidence as received and derive a separate corrected view."""
    registered, active, sources, pending, conflicts = {}, {}, {}, [], []
    duplicates = 0
    for receipt in sorted(raw, key=lambda row: instant(row["known_at"])):
        row = deepcopy(receipt)
        if cutoff is not None and instant(row["known_at"]) > instant(cutoff):
            continue
        key, source = row["id"], row.get("source")
        if row.get("confirmed") is not True or not source:
            pending.append(key)
            continue
        if key in registered or source in sources:
            original = registered[key] if key in registered else registered[sources[source]]
            original_content = {k:v for k,v in original.items() if k not in {"id","known_at"}}
            received_content = {k:v for k,v in row.items() if k not in {"id","known_at"}}
            if original_content == received_content:
                duplicates += 1
            else:
                conflicts.append(key)
            continue
        registered[key] = row
        sources[source] = key
        if row["kind"] == "correct":
            previous = active.get(row.get("target"))
            patch = row.get("patch", {})
            if (previous is None or not row.get("reason") or not patch
                    or set(patch) - {"amount", "units", "pocket", "settlement_ref"}):
                conflicts.append(key)
            else:
                active[previous["id"]] = {**previous, **patch, "corrected_by": key,
                                          "correction_ref": row["source"]}
        else:
            active[key] = row

    ordered = sorted(active.values(), key=lambda row: instant(row["at"]))
    return {"recorded": list(registered), "pending": sorted(set(pending)-set(registered)),
            "raw_records": list(registered.values()), "effective_records": ordered,
            "conflicts": conflicts, "duplicates": duplicates}


def apply_receipts(opening, registry):
    """Project only known, supportable accounting. Storage is already complete."""
    money = {key: nonnegative(opening[key]) for key in ("free", "restricted")}
    units = nonnegative(opening["units"])
    unsettled, settled, proceeds = set(), set(), {}
    isolation = list(registry["conflicts"])
    for row in registry["effective_records"]:
        key, kind = row["id"], row["kind"]
        if kind == "settle":
            trade = row.get("trade_id")
            if trade not in unsettled or not row.get("settlement_ref"):
                isolation.append(key)
            else:
                unsettled.remove(trade)
                settled.add(trade)
                if trade in proceeds:
                    pocket, amount = proceeds.pop(trade)
                    money[pocket] += amount
            continue
        try:
            amount = nonnegative(row["amount"])
            pocket = row["pocket"]
            if pocket not in money or not amount:
                raise ValueError("unknown or unsupported amount")
            if kind == "trade" and row["side"] in {"buy", "sell"}:
                quantity = nonnegative(row["units"])
                if not quantity:
                    raise ValueError("invalid quantity")
                if row["side"] == "buy":
                    money[pocket] -= amount
                    units += quantity
                else:
                    units -= quantity
                    proceeds[key] = (pocket, amount)
                unsettled.add(key)
            elif kind in {"fee","withdraw","deposit"}:
                money[pocket] += amount if kind == "deposit" else -amount
            else:
                raise ValueError("unsupported receipt")
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            isolation.append(key)
            continue
        if money[pocket] < 0 or units < 0:
            isolation.append(key)
    if isolation:
        projected = {"free": None, "restricted": None, "units": None}
    else:
        projected = {**money, "units": units}
    pending = bool(registry["pending"])
    return {**registry, **projected, "isolation": sorted(set(isolation)),
            "operable_free": None if isolation or pending else money["free"],
            "unsettled": sorted(unsettled), "settled": sorted(settled), "withdrawable": None,
            "balance_status": ("isolated" if isolation else
                               "last_confirmed_pending" if pending else "reconstructed")}
