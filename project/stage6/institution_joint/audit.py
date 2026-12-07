"""Evidence registers and a local UX probe, independent of scenario expectations."""
from fractions import Fraction


def cool(kind, minutes, authorized, ai_review=None):
    if kind in {"unplanned", "major"} and (minutes is None or minutes < 0):
        status = "pending_policy_clock"
    elif kind in {"unplanned", "major"} and minutes < 1440:
        status = "blocked_cooling"
    elif authorized is not True:
        status = "pending_authorization"
    else:
        status = "other_checks"
    return {"status": status, "review_possible": True, "wait_ai": False, "executed": False}


def drawdown(opening, steps):
    previous = opening
    nav = peak = Fraction(1)
    levels, losses, returns = [], [], []
    for closing, external_flow in steps:
        if previous <= 0 or closing - external_flow < 0:
            return {"status": "indeterminate_nav", "trade": False}
        # Each fixture closes its P&L interval before the reported external flow.
        growth = Fraction(closing - external_flow, previous)
        nav *= growth
        if nav > peak:
            peak = nav
        loss = 1 - nav / peak
        levels.append(
            "major" if loss >= Fraction(3, 10)
            else "review" if loss >= Fraction(2, 10)
            else "attention" if loss >= Fraction(1, 10)
            else "none"
        )
        losses.append(float(10000 * loss))
        returns.append(float(10000 * (growth - 1)))
        previous = closing
    return {"levels": levels, "loss_bp": losses, "last_return_bp": returns[-1], "trade": False}


def version(versions, query):
    chosen = []
    for time in query:
        active = [(effective, name) for name, effective in versions if effective <= time]
        chosen.append(max(active)[1] if active else None)
    return {"versions": chosen, "history_changed": False}


SUGGESTIONS = {
    "risk": "review_current_risk",
    "blocked": "resolve_precheck_blocker",
    "pending": "seek_independent_confirmation",
    "unknown": "verify_missing_evidence",
}


def notify(events):
    state = {}
    notices = []
    dedup = 0
    final_risk = None
    for subject, category, reason, clause in events:
        previous = state.get(subject)
        state[subject] = (category, reason, clause)
        if category == "risk":
            final_risk = reason
        if category == "normal":
            continue
        if state[subject] == previous:
            dedup += 1
            continue
        notices.append({
            "subject": subject, "category": category, "reason": reason,
            "state": reason, "clause": clause, "version": "637b-formal-2026-12-07",
            "suggestion": SUGGESTIONS[category],
        })
    return {
        "emitted": [n["category"] for n in notices], "final_risk": final_risk,
        "dedup_count": dedup, "reason_and_refs": all(
            n["reason"] and n["clause"] and n["version"] and n["suggestion"] for n in notices
        ),
        "notices": notices, "real_trade": False,
    }


def audit_confirmed(facts):
    """Reconcile recorded synthetic facts with separately supplied limits and authority evidence."""
    findings = []
    paused = set()
    for fact in facts:
        kind = fact["kind"]
        reason = None
        if kind == "late_fee" and fact["amount"] > fact["cap"]:
            reason = "excess_confirmed_fee"
        if kind == "fill":
            if fact["authorized"] is False:
                reason = "unauthorized_confirmed_fill"
            elif fact["authorized"] is None:
                reason = "indeterminate_authority"
        if reason:
            findings.append(reason)
            paused.add(fact["demand"])
    return findings, sorted(paused)


def fact_audit(events):
    ids = [event["id"] for event in events]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate synthetic economic fact")
    facts = tuple(dict(event) for event in events)
    findings, paused = audit_confirmed(facts)
    return {
        "fact_ids": ids, "fee": sum(f["amount"] for f in facts if f["kind"] == "late_fee"),
        "findings": findings, "paused": paused, "facts": list(facts),
    }
