"""Guarded public boundary for appraisal and event replay; no external side effects."""
from copy import deepcopy
from dataclasses import dataclass, field
import json

from .contract import (Book, Instrument, Invalid, LOCAL, Position, Q, Waiting, ZERO,
                       key, money, tick, value)
from .orders import STATE_HANDLERS
from .settlement import Change, LEDGER_HANDLERS

HANDLERS = STATE_HANDLERS | LEDGER_HANDLERS
BLOCKED = {"plan", "authorize", "reserve", "submit", "retry_check"}
EXTERNAL = (set(HANDLERS) - LOCAL) | {"unsent"}
TRUSTED = {"synthetic_confirmed", "reviewed"}


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    event: object
    before: dict | None = None
    after: dict | None = None
    expected_delta: Q | None = None
    residual: Q | None = None
    unit_residuals: dict = field(default_factory=dict)


@dataclass
class Machine:
    _book: Book | None = None
    _receipts: dict = field(default_factory=dict)
    _used_reference: dict = field(default_factory=dict)
    _pending: dict = field(default_factory=dict)
    _alerts: dict = field(default_factory=dict)
    _history: list = field(default_factory=list)
    _last_receipt: int = 0
    initialization: Outcome | None = None

    @property
    def history(self):
        return deepcopy(tuple(self._history))

    @property
    def pending(self):
        return deepcopy(self._pending)

    @property
    def alerts(self):
        return self._alerts.copy()

    def snapshot(self):
        return deepcopy(self._book)

    @classmethod
    def start(cls, raw, *, fault=None):
        m = cls()
        saved = None
        try:
            saved = deepcopy(raw)
            if fault:
                fault("initialize")
            if type(saved) is not dict or type(saved["positions"]) is not dict:
                raise Invalid("malformed opening state")
            instruments = {}
            for item in saved["instruments"]:
                if type(item) is not Instrument:
                    raise Invalid("invalid instrument")
                item.validate()
                if item.code in instruments:
                    raise Invalid("duplicate instrument")
                instruments[item.code] = item
            if set(saved["positions"]) - set(instruments):
                raise Invalid("position without instrument definition")
            positions = {}
            for code, rule in instruments.items():
                attrs = saved["positions"].get(code, {})
                mark = attrs.get("mark")
                tradable = attrs.get("tradable", "open")
                if tradable not in ("open", "halted", "unknown"):
                    raise Invalid("invalid opening market status")
                positions[code] = Position(value(attrs.get("settled", 0), step=rule.share_step),
                                           value(attrs.get("sellable", 0), step=rule.share_step),
                                           value(mark, positive=True) if mark is not None else None,
                                           tradable)
            book = Book(instruments, positions, {"base": money(saved["cash"])},
                        money(saved.get("cash_locked", 0)))
            book.validate()
            m._book = book
            m.initialization = Outcome("applied", "", saved, after=book.totals())
        except (Invalid, KeyError, TypeError, AttributeError) as exc:
            m.initialization = Outcome("rejected", str(exc), saved)
        except Exception as exc:
            m.initialization = Outcome("fault", f"{type(exc).__name__}: {exc}", saved)
        return m

    def apply(self, raw, *, fault=None):
        saved, e = None, None
        event_id, trusted = None, False
        try:
            saved = deepcopy(raw)
            if fault:
                fault("parse")
            e = parse(saved)
            event_id = e["id"]
            trusted = e["kind"] in EXTERNAL and e["evidence"] in TRUSTED
            if event_id in self._receipts:
                old = self._receipts[event_id]
                if notice(old) == notice(e):
                    self._last_receipt = max(self._last_receipt, e["received"])
                    return self._log("duplicate", "identical notification", saved)
                self._alerts[event_id] = "same notification ID with conflicting content"
                return self._log("conflict", self._alerts[event_id], saved)
            if e["received"] < self._last_receipt:
                raise Invalid("receipt clock went backwards; use original ingest order")
            self._last_receipt = e["received"]
            self._receipts[event_id] = e
            if trusted:
                reference = (e["kind"], key(e["ref"]))
                previous = self._used_reference.get(reference)
                if previous is not None:
                    if business(self._receipts[previous]) == business(e):
                        return self._log("duplicate", "same external economic evidence", saved)
                    self._alerts[event_id] = "conflicting evidence for existing external reference"
                    return self._log("conflict", self._alerts[event_id], saved)
                self._used_reference[reference] = event_id
            return self._execute(e, fault=fault)
        except (Invalid, KeyError, TypeError) as exc:
            if trusted:
                self._alerts[event_id] = str(exc)
            return self._log("rejected", str(exc), saved)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            if event_id:
                self._alerts[event_id] = message
            else:
                self._alerts[f"input-fault-{len(self._history) + 1}"] = message
            if trusted and event_id:
                self._pending[event_id] = e
            return self._log("fault", message, saved)

    def _execute(self, action, *, fault=None):
        if self._book is None:
            raise Invalid("opening state unavailable")
        mode = action["kind"]
        e = action
        original_id = None
        if mode == "review":
            original_id = key(action["target"])
            if action["evidence"] != "reviewed" or original_id not in self._pending:
                raise Invalid("review requires a pending event and reviewed evidence")
            e = self._pending[original_id]
        else:
            if mode in BLOCKED and (self._alerts or self._pending):
                raise Invalid("manual reconciliation or missing evidence blocks new commitments")
        kind = e["kind"]
        if kind in EXTERNAL and e["evidence"] not in TRUSTED:
            raise Invalid("insufficient execution evidence")
        working = deepcopy(self._book)
        if fault:
            fault("validate")
        working.validate()
        before = self._book.totals()
        before_units = {code: self._book.holdings(code) for code in working.positions}
        try:
            if fault:
                fault("permission")
            change = HANDLERS[kind](working, e) or Change()
        except Waiting as exc:
            self._pending[e["id"]] = e
            return self._log("deferred", str(exc), action, before, before)
        if fault:
            fault("mutated")
        working.validate()
        after = working.totals()
        after_units = {code: working.holdings(code) for code in working.positions}
        unit_residuals = {code: after_units[code] - before_units[code] - change.units.get(code, ZERO)
                          for code in before_units}
        if any(unit_residuals.values()):
            raise ArithmeticError("unexplained quantity difference")
        residual = None
        if all(x is not None for x in (before["economic_value"], after["economic_value"],
                                       change.economy)):
            residual = after["economic_value"] - before["economic_value"] - change.economy
            if residual:
                raise ArithmeticError("unexplained same-point economic difference")
        if fault:
            fault("verified")
        outcome = self._log("applied_with_alert" if change.alerts else "applied",
                            " | ".join(change.alerts), action, before, after,
                            change.economy, residual, unit_residuals)
        self._book = working
        if original_id is not None:
            self._pending.pop(original_id, None)
            self._alerts.pop(original_id, None)
        if change.alerts:
            self._alerts[e["id"]] = outcome.reason
        return outcome

    def _log(self, status, reason, event, before=None, after=None, expected=None,
             residual=None, units=None):
        record = Outcome(status, reason, deepcopy(event), deepcopy(before), deepcopy(after),
                         expected, residual, units or {})
        self._history.append(record)
        return deepcopy(record)


def exact_encoding(item):
    if type(item) is not Q:
        raise Invalid("nonserializable event field")
    return {"rational": str(item)}


def stable(e):
    return json.dumps(e, sort_keys=True, separators=(",", ":"),
                      default=exact_encoding, allow_nan=False)


def notice(e):
    return stable({k:v for k,v in e.items() if k != "received"})


def business(e):
    return stable({k:v for k,v in e.items() if k not in ("id", "received", "evidence")})


def parse(raw):
    if type(raw) is not dict:
        raise Invalid("expected event mapping")
    event = dict(raw)
    key(event["id"])
    kind = key(event["kind"])
    if kind not in HANDLERS and kind != "review":
        raise Invalid("unsupported event type")
    at, received = tick(event["at"]), tick(event["received"])
    if received < at or kind in LOCAL - EXTERNAL and received != at:
        raise Invalid("event clocks are inconsistent")
    if event.get("evidence") not in TRUSTED | {"unverified", "local"}:
        raise Invalid("missing evidence class")
    try:
        stable(event)
    except (TypeError, ValueError) as exc:
        raise Invalid("event has nonfinite or nonserializable fields") from exc
    return event
