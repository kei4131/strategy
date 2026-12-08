"""Replay approved unit-value rules from explicit synthetic economic evidence."""
from copy import deepcopy
from fractions import Fraction

from ..ledger_foundation.ledger import nonnegative, number


CLOSE_FIELDS = ("assets", "receivables", "liabilities", "unsettled", "rights")


class UnitBook:
    def __init__(self):
        self.state = "empty"
        self.segment = None
        self.completed = []
        self.value = self.units = self.price = self.high = self.drawdown = None
        self.inflow = self.outflow = self.h = Fraction(0)
        self.period_in = self.period_out = Fraction(0)
        self.period_open = Fraction(0)
        self.current_rights = []
        self.risks = set()
        self.observed = False
        self.unpriced_flow = False
        self.trace = []

    def read_mark(self, value):
        self.value = value
        self.price = self.drawdown = None
        if value is None or not self.units or self.unpriced_flow:
            return
        self.price = value/self.units
        if self.high is None or self.price > self.high:
            self.high = self.price
        if self.high > 0:
            self.drawdown = 1-self.price/self.high
        if value == 0:
            self.state = "zero_nav_review"
            self.risks.add("zero_nav_critical")
        elif self.drawdown is not None and self.drawdown >= Fraction(1,10):
            self.risks.add("drawdown_review")

    def begin(self, segment, amount, observed=False):
        if (not segment or segment == self.segment
                or any(entry["segment"] == segment for entry in self.completed) or amount <= 0):
            raise ValueError("new funded interval requires a new ID and positive opening")
        self.segment = segment
        self.state = "active"
        self.observed = self.observed or observed
        self.period_open = amount if observed else Fraction(0)
        self.period_in = Fraction(0) if observed else amount
        self.period_out = Fraction(0)
        self.units = amount
        self.high = None
        self.unpriced_flow = False
        self.read_mark(amount)

    def add_flow(self, amount):
        if amount > 0:
            self.inflow += amount
            self.period_in += amount
        else:
            self.outflow -= amount
            self.period_out -= amount
        self.h = max(self.h, self.inflow-self.outflow)

    def flow(self, event, amount):
        before = None if event.get("pre_nav") is None else nonnegative(event["pre_nav"])
        if self.state == "closed" and amount > 0:
            # Cash evidence can be recognized even when the requested interval is invalid.
            segment = event.get("segment")
            if (segment and segment != self.segment
                    and segment not in {entry["segment"] for entry in self.completed} and before == 0):
                self.begin(segment, amount)
                self.inflow += amount
                self.h = max(self.h, self.inflow-self.outflow)
                return
            self.state = "restart_evidence_missing"
        self.add_flow(amount)
        if self.state in {"closure_unresolved","restart_evidence_missing"}:
            self.read_mark(None if before is None else before+amount)
            return
        if self.state == "zero_nav_review" and amount != 0:
            self.unpriced_flow = True
            self.read_mark(None if before is None else before+amount)
            return
        if self.units is None or not self.units or before is None or self.unpriced_flow:
            self.state = "flow_valuation_unknown"
            self.unpriced_flow = True
            self.read_mark(None if before is None else before+amount)
            return
        self.read_mark(before)
        if self.state == "zero_nav_review" and amount != 0:
            self.unpriced_flow = True
            self.read_mark(before+amount)
            return
        if amount == 0 or before == 0:
            return
        if before+amount < 0:
            self.state = "unsupported_negative_value"
            self.risks.add("unresolved_economics")
            self.unpriced_flow = True
            self.read_mark(None)
            return
        self.units += amount/(before/self.units)
        if self.units == 0:
            close = event.get("close", {})
            if close.get("ref") and all(field in close and nonnegative(close[field]) == 0 for field in CLOSE_FIELDS):
                self.completed.append({"segment":self.segment,"last_U":self.price,"high":self.high,
                                       "DD":self.drawdown,"state":"closed"})
                self.state = "closed"
            else:
                self.state = "closure_unresolved"
                self.risks.add("closure_review")
        self.read_mark(before+amount)

    def apply(self, event):
        kind = event["kind"]
        credible = event.get("evidence") == "confirmed" and bool(event.get("ref"))
        if not credible and kind == "mark":
            self.read_mark(None)
            if self.state == "active":
                self.state = "valuation_unknown"
        elif credible:
            if kind == "open" and self.state == "empty":
                amount = nonnegative(event["amount"])
                self.begin(event["segment"], amount)
                self.inflow = self.h = amount
            elif kind == "adopt" and self.state == "empty":
                self.begin(event["segment"], nonnegative(event["nav"]), observed=True)
                self.current_rights = list(event.get("current_rights", []))
            elif kind in {"deposit","withdraw"}:
                amount = nonnegative(event["amount"])
                self.flow(event, amount if kind == "deposit" else -amount)
            elif kind == "mark" and self.state not in {"empty","closed","closure_unresolved"}:
                if self.state == "valuation_unknown":
                    self.state = "active"
                self.read_mark(nonnegative(event["nav"]))
            elif kind in {"fee","dividend"} and self.value is not None:
                amount = nonnegative(event["amount"])
                value = self.value + (amount if kind == "dividend" else -amount)
                if value < 0:
                    self.risks.add("unresolved_economics")
                    self.state = "unsupported_negative_value"
                    self.read_mark(None)
                else:
                    self.read_mark(value)
            else:
                self.risks.add("unresolved_economics")
        else:
            self.risks.add("missing_fact_evidence")
        self.trace.append({"id":event["id"],"U":self.price,"DD":self.drawdown,"NAV":self.value,"Q":self.units})

    def snapshot(self):
        value = self.value
        return {
            "segment": self.segment, "state":self.state, "NAV":value, "Q":self.units,
            "U":self.price, "high":self.high, "DD":self.drawdown,
            "I": None if self.observed else self.inflow, "O": None if self.observed else self.outflow,
            "N": None if self.observed else self.inflow-self.outflow, "H": None if self.observed else self.h,
            "observed_I":self.inflow, "observed_O":self.outflow,
            "period_pnl": None if value is None else value-self.period_open-self.period_in+self.period_out,
            "period_return": None if self.price is None else self.price-1,
            "full_return": None if self.observed or self.completed or self.price is None else self.price-1,
            "completed":list(self.completed), "risk":sorted(self.risks),
            "review_pending":bool(self.risks), "normal_add_status":"paused" if self.risks else "other_checks_needed",
            "current_rights":list(self.current_rights), "operation_authorized":False,
            "trace":list(self.trace),
        }


def nav(events):
    book = UnitBook()
    seen = {}
    for event in events:
        if event["id"] in seen:
            if seen[event["id"]] != event:
                book.risks.add("conflicting_evidence")
            continue
        seen[event["id"]] = event
        book.apply(event)
    result = book.snapshot()
    result["recorded_events"] = deepcopy(list(seen.values()))
    return result


def rebuild(events, corrections, before, after):
    """Keep both point-in-time histories. Replacement is not a new cash flow."""
    def as_known(cutoff):
        visible = {row["id"]:deepcopy(row) for row in events if row["known"] <= cutoff}
        changes = []
        for correction in sorted(corrections,key=lambda row:row["known"]):
            key = correction["target"]
            patch = correction.get("patch",{})
            if (correction["known"] <= cutoff and key in visible
                    and correction.get("evidence") == "confirmed"
                    and correction.get("reason") and correction.get("ref") and patch
                    and set(patch).issubset({"pre_nav","nav","amount"})):
                visible[key].update(patch)
                changes.append(visible[key]["point"])
        selected = sorted(visible.values(),key=lambda row:row["point"])
        report = nav(selected)
        return report,changes

    old, _ = as_known(before)
    current, changes = as_known(after)
    return {"before":old, "after":current, "first_affected":min(changes) if changes else None,
            "old_preserved":True, "review_pending":bool(changes),
            "original":deepcopy(events), "corrections":deepcopy(corrections)}
