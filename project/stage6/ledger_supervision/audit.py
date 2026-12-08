"""Reconstruct synthetic evidence without importing supervision or posting decisions."""
from collections import defaultdict
from datetime import datetime, timezone
from fractions import Fraction


def moment(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("timezone absent")
    return dt.astimezone(timezone.utc)


def reconstruct(raw, cutoff=None):
    """Independently rebuild a current-as-known view from source and correction events."""
    facts, sources, changes = {}, set(), defaultdict(list)
    for row in sorted(raw, key=lambda entry: moment(entry["known_at"])):
        if cutoff and moment(row["known_at"]) > moment(cutoff):
            continue
        if row.get("confirmed") is not True or not row.get("source"):
            continue
        if row["id"] in facts or row["source"] in sources:
            continue
        facts[row["id"]] = row
        sources.add(row["source"])
        if row["kind"] == "correct" and row.get("reason") and row.get("patch"):
            target = row.get("target")
            patch = row["patch"]
            if (target in facts and facts[target]["kind"] != "correct"
                    and set(patch).issubset({"amount","units","pocket","settlement_ref"})):
                changes[target].append(patch)
    economic = []
    for key, record in facts.items():
        if record["kind"] == "correct":
            continue
        item = dict(record)
        for patch in changes[key]:
            item.update(patch)
        economic.append(item)
    return sorted(economic, key=lambda record: moment(record["at"]))


def audit_operation(opening, raw, authorizations, rules, request, reported=None, cutoff=None):
    rows = reconstruct(raw, cutoff)
    auth_entries = {auth["id"]: auth for auth in authorizations}
    booked = defaultdict(Fraction)
    commission = defaultdict(Fraction)
    by_id, trades, pending_credit = {}, {}, {}
    cash = {k: Fraction(opening[k]) for k in ("free","restricted")}
    units = Fraction(opening["units"])

    for row in rows:
        key, kind = row["id"], row["kind"]
        found = []
        by_id[key] = found
        point = moment(row["at"])
        if kind == "settle":
            anchor = row.get("trade_id")
            if anchor not in trades or not row.get("settlement_ref") or trades[anchor].get("settled"):
                found.append("settlement_evidence")
            else:
                trades[anchor]["settled"] = True
                if anchor in pending_credit:
                    pocket, value = pending_credit.pop(anchor)
                    cash[pocket] += value
            continue
        pocket = row.get("pocket")
        try:
            gross = Fraction(row["amount"])
            if gross <= 0 or pocket not in cash:
                raise ValueError("invalid cash evidence")
            if kind in {"trade","fee","withdraw"} and pocket == "restricted":
                found.append("restricted_use")
            if kind == "trade":
                quantity = Fraction(row["units"])
                if quantity <= 0 or row.get("side") not in {"buy","sell"}:
                    raise ValueError("invalid quantity evidence")
                if row["side"] == "buy":
                    cash[pocket] -= gross
                    units += quantity
                else:
                    pending_credit[key] = (pocket,gross)
                    units -= quantity
                trades[key] = {"fact": row, "gross": gross, "settled": False}
                auth = auth_entries.get(row.get("auth_id"))
                if auth is None:
                    found.append("authorization_missing")
                else:
                    bound = {"subject","need","asset","side","purpose"}
                    candidates = [(moment(item["from"]),item["version"]) for item in rules
                                  if moment(item["from"]) <= point]
                    latest = max((dt for dt,_ in candidates), default=None)
                    versions = [version for dt,version in candidates if dt == latest]
                    expected_kind = row.get("operation_kind", "allocation")
                    if (len(versions) != 1 or auth.get("rule") != versions[0]
                            or auth.get("kind") != expected_kind
                            or any(not row.get(k) or auth.get(k) != row[k] for k in bound)):
                        found.append("authorization_scope")
                    proof = auth.get("proof", {})
                    if proof.get("verified") is not True or not proof.get("ref"):
                        found.append("authorization_evidence")
                    if (not moment(auth["from"]) <= point < moment(auth["until"])
                            or (auth.get("cancelled_at") and moment(auth["cancelled_at"]) <= point)):
                        found.append("authorization_time")
                    auth_id = auth["id"]
                    booked[auth_id] += gross
                    if booked[auth_id]+Fraction(auth.get("used_before","0")) > Fraction(auth["limit"]):
                        found.append("authorization_amount")
                if row.get("need") == request.get("need") and gross != Fraction(request["amount"]):
                    found.append("plan_amount_mismatch")
            elif kind == "fee":
                cash[pocket] -= gross
                linked = trades.get(row.get("trade_id"))
                if linked is None:
                    found.append("fee_link_missing")
                else:
                    trade_id = row["trade_id"]
                    commission[trade_id] += gross
                    ceiling = auth_entries.get(linked["fact"].get("auth_id"), {}).get("fee_limit")
                    if ceiling is not None and commission[trade_id] > Fraction(ceiling):
                        found.append("authorization_fee_limit")
                    if commission[trade_id]*100 > linked["gross"]:
                        found.append("ordinary_fee_cap")
                    elif commission[trade_id]*200 > linked["gross"]:
                        trade = linked["fact"]
                        exceptions = [
                            e for e in authorizations if e.get("kind") == "fee_exception"
                            and e.get("proof", {}).get("verified") is True and e["proof"].get("ref")
                            and e.get("rule") == auth_entries.get(trade.get("auth_id"), {}).get("rule")
                            and all(trade.get(k) and trade[k] == e.get(k)
                                    for k in ("subject","need","asset","side","purpose"))
                            and moment(e["from"]) <= moment(trade["at"]) < moment(e["until"])
                            and (not e.get("cancelled_at") or moment(trade["at"]) < moment(e["cancelled_at"]))
                            and linked["gross"] <= Fraction(e["limit"])
                            and commission[trade_id] <= Fraction(e["fee_limit"])
                        ]
                        if len(exceptions) != 1 or not trade.get("improvement_evidence"):
                            found.append("fee_exception_evidence")
            elif kind == "withdraw":
                cash[pocket] -= gross
            elif kind == "deposit":
                cash[pocket] += gross
            else:
                found.append("unsupported_receipt")
            if cash[pocket]<0 or units<0:
                found.append("cash_shortfall" if cash[pocket]<0 else "position_shortfall")
        except (ValueError, KeyError, TypeError, ZeroDivisionError):
            found.append("accounting_evidence")

    findings = {key: sorted(set(values)) for key, values in by_id.items()}
    def reconstructable(values):
        return not {"cash_shortfall","position_shortfall","accounting_evidence",
                    "unsupported_receipt","settlement_evidence"}.intersection(values)
    reliable = all(reconstructable(values) for values in findings.values())
    compliance = "noncompliant" if any(findings.values()) else "compliant" if rows else "evidence_insufficient"
    return {"by_id": findings, "compliance": compliance, "funds": cash if reliable else None,
            "units": units if reliable else None, "disagrees": reported is not None and reported != compliance}


def audit_budget(cash, receipts, reservation_records):
    """Independent sum of payment proofs and reservations by funding pocket."""
    balances = {key: Fraction(value) for key, value in cash.items()}
    ids = set()
    for payment in receipts:
        if payment["id"] in ids:
            raise ValueError("duplicate audited payment")
        ids.add(payment["id"])
        balances[payment["account"]] -= Fraction(payment["amount"])
    commitments = defaultdict(Fraction)
    seen = set()
    for entry in reservation_records:
        key = (entry["budget"],entry["account"])
        if key in seen:
            raise ValueError("duplicate audited reservation")
        seen.add(key)
        if not entry.get("closed"):
            commitments[entry["account"]] += Fraction(entry["held"])-Fraction(entry["used"])
    constraints = all(0<=held<=balances[key] for key, held in commitments.items())
    return {"cash": sum(balances.values()), "reserved": sum(commitments.values()),
            "supported": constraints}
