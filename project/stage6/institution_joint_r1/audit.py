"""Distinguish missing judgment evidence from true observed values."""
def audit(events):
    facts = [dict(event) for event in events]
    ids = [fact["id"] for fact in facts]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate confirmed economic fact")
    findings, paused = [], set()
    fee = 0
    for fact in facts:
        finding = None
        if fact["kind"] == "fill":
            supported = fact.get("authorized")
            if supported is False:
                finding = "unauthorized_confirmed_fill"
            elif supported is not True:
                finding = "indeterminate_authority"
        elif fact["kind"] == "late_fee":
            amount = fact.get("amount")
            fee = None if fee is None or amount is None else fee + amount
            if amount is None or fact.get("cap") is None:
                finding = "indeterminate_fee_limit"
            elif amount > fact["cap"]:
                finding = "excess_confirmed_fee"
        if finding:
            findings.append(finding)
            paused.add(fact.get("demand") or "unattributed_pending_reconciliation")
    return {"fact_ids": ids, "facts": facts, "fee": fee, "findings": findings, "paused": sorted(paused)}
