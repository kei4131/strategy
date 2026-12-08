"""Evidence, cooling period, observations, and non-authorizing supervisory outputs."""
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction

from ..ledger_foundation.ledger import nonnegative


REQUIRED = ("life", "emergency", "special")


def instant(value):
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("explicit timezone required")
    return moment.astimezone(timezone.utc)


def confirmed(proof):
    return (isinstance(proof, dict) and bool(proof.get("id"))
            and proof.get("evidence") == "confirmed"
            and proof.get("freshness") == "current"
            and proof.get("reconciliation") in {"clear", "resolved"})


def coverage(items, scope=None):
    missing = [key for key in REQUIRED if key not in items]
    checks, ratios, needed = {}, {}, {}
    for key in REQUIRED:
        item = items.get(key, {})
        target = item.get("target")
        eligible = item.get("eligible")
        state, ratio = "unknown", None
        needed[key] = []
        if target is None or not confirmed(item.get("target_proof")):
            needed[key].append("target")
        elif nonnegative(target) == 0:
            if confirmed(item.get("no_need_proof")):
                state = "no_need"
            else:
                needed[key].append("no_need")
        else:
            if eligible is None or not confirmed(item.get("balance_proof")):
                needed[key].append("balance")
            if not confirmed(item.get("purpose_proof")):
                needed[key].append("purpose_and_funding_state")
            if not needed[key]:
                ratio = nonnegative(eligible) / nonnegative(target)
                state = "satisfied" if ratio >= 1 else "insufficient"
        checks[key], ratios[key] = state, ratio

    scope_ok = confirmed(scope)
    if "insufficient" in checks.values():
        decision = "pause"
    elif scope_ok and all(x in {"satisfied", "no_need"} for x in checks.values()):
        decision = "safeguards_met"
    else:
        decision = "undetermined"
    return {"decision": decision, "checks": checks, "ratios": ratios, "missing": missing,
            "scope_confirmed": scope_ok, "needed": needed, "operation_authorized": False}


def cooling(kind, events, at, evidence_ref=None):
    now = instant(at)
    start, cancelled, review = None, False, False
    last = None
    if kind in {"urgent", "ordinary", "existing_plan"} and evidence_ref:
        return {"state": "exempt", "elapsed_hours": None, "operation_authorized": False}
    for event in events:
        when = instant(event["at"])
        if last is not None and when < last:
            raise ValueError("unordered intent history")
        last = when
        if when > now:
            continue
        action = event["kind"]
        if action == "register" and event.get("ref"):
            start, cancelled, review = when, False, False
        elif action == "cancel" and event.get("ref"):
            cancelled = True
        elif action == "change" and not cancelled:
            material = event.get("material")
            if material is True and event.get("ref") and start is not None:
                start, review = when, False
            elif material is not False or not event.get("ref"):
                review = True

    elapsed = None
    if cancelled:
        state = "cancelled"
    elif review:
        state = "review_change"
    elif start is None or kind not in {"unplanned", "major_change"}:
        state = "evidence_missing"
    else:
        delta = now - start
        duration = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
        elapsed = Fraction(duration, 3_600_000_000)
        state = "time_satisfied" if elapsed >= 24 else "waiting"
    return {"state": state, "elapsed_hours": elapsed, "operation_authorized": False}


def days(start, end):
    return [(start + timedelta(days=i)).isoformat() for i in range((end-start).days+1)]


def observation(kind, start, end, unit, scope, rule, observations, restart=None,
                cutoff=None, claim_days=None):
    result = {"operation_authorized": False, "elapsed": None, "gaps": []}
    if kind not in {"upgrade", "downgrade"}:
        return {**result, "state": "separate_clock_required"}
    if unit != "calendar_day":
        return {**result, "state": "unit_mismatch"}
    begin, finish = date.fromisoformat(start), date.fromisoformat(end)
    if restart is not None:
        restart_day = date.fromisoformat(restart["at"])
        if not restart.get("ref") or not begin <= restart_day <= finish:
            return {**result, "state": "evidence_missing"}
        begin = restart_day
    if begin > finish:
        raise ValueError("observation end precedes start")
    expected = days(begin, finish)
    by_date = {}
    for item in observations:
        key = item["date"]
        by_date.setdefault(key, []).append(item)
    cutoff = instant(cutoff) if cutoff else datetime.combine(
        finish + timedelta(days=1), datetime.min.time(), timezone.utc) - timedelta(microseconds=1)

    def usable(item, day):
        return (item.get("scope") == scope and item.get("rule") == rule
                and item.get("basis") in {"snapshot", "verified_chain"}
                and confirmed(item.get("proof")) and item.get("observed_on") == day
                and item.get("known_at") and instant(item["known_at"]) <= cutoff
                and item.get("condition_met") is True)

    gaps = [day for day in expected if len(by_date.get(day, [])) != 1
            or not usable(by_date[day][0], day)]
    elapsed = (finish-begin).days
    state = "evidence_missing" if gaps else "time_satisfied" if elapsed >= 30 else "waiting"
    return {**result, "state": state, "elapsed": elapsed, "gaps": gaps,
            "effective_start": begin.isoformat(), "expected_count": len(expected)}


def alerts(updates):
    previous, active, emitted, history = {}, {}, [], []
    for row in updates:
        scope = row["scope"]
        key = (row["version"], row["severity"])
        emitted.append(row["severity"] != "normal" and previous.get(scope) != key)
        previous[scope] = key
        active[scope] = row["measure"]
        history.append(row["measure"])
    return {"emitted": emitted, "current": active, "history": history}
