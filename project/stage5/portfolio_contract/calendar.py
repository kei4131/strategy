"""Separate market information time, observed date labels and execution."""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum

from .ledger import amount, shanghai, ZERO, ONE


class SessionStatus(str,Enum):
    OBSERVED = "observed_trade"
    HALTED = "known_halt"
    MISSING = "missing_data"
    CLOSED = "venue_closed"


class ExecutionMode(str,Enum):
    OBSERVED = "historical_observed"
    KNOWN = "point_in_time"


@dataclass(frozen=True)
class AssetOpen:
    asset_id: str
    execution_date: date
    open_at: datetime
    scheduled_session: bool
    status: SessionStatus
    raw_open: Decimal | None
    status_available_at: datetime | None = None

    def __post_init__(self):
        if shanghai(self.open_at).date()!=self.execution_date:
            raise ValueError("The session date must agree with its exchange opening")
        if self.status_available_at is not None:
            shanghai(self.status_available_at)
        if self.status==SessionStatus.OBSERVED:
            if not self.scheduled_session or self.raw_open is None or amount(self.raw_open)<=ZERO:
                raise ValueError("A tradable session requires an observed positive opening price")
        elif self.raw_open is not None:
            raise ValueError("A stale or absent price cannot become an execution price")


@dataclass(frozen=True)
class Fact:
    asset_id: str
    valuation_date: date
    value: Decimal
    available_at: datetime | None
    definitively_seen_at: datetime | None = None

    def __post_init__(self):
        if amount(self.value)<=ZERO:
            raise ValueError("A valid observed valuation must be positive")
        if self.available_at is not None and shanghai(self.available_at).date()<self.valuation_date:
            raise ValueError("A close cannot be available before its valuation date")
        if self.definitively_seen_at is not None:
            seen=shanghai(self.definitively_seen_at)
            if seen.date()<self.valuation_date or self.available_at and seen<shanghai(self.available_at):
                raise ValueError("An evidence timestamp cannot precede availability")

    def usable_time(self,accept_seen_bound):
        if self.available_at is not None:
            return shanghai(self.available_at)
        if accept_seen_bound and self.definitively_seen_at is not None:
            return shanghai(self.definitively_seen_at)
        return None


def known_facts(facts,at,*,accept_seen_bound=False):
    instant=shanghai(at)
    known={}
    for f in facts:
        known_at=f.usable_time(accept_seen_bound)
        if known_at is None or known_at>instant or f.valuation_date>instant.date():
            continue
        old=known.get(f.asset_id)
        rank=(f.valuation_date,known_at)
        if old is None or rank>(old.valuation_date,old.usable_time(accept_seen_bound)):
            known[f.asset_id]=f
        elif rank==(old.valuation_date,old.usable_time(accept_seen_bound)) and f.value!=old.value:
            raise ValueError("Conflicting known values need an explicit source decision")
    return known


def next_open(opens,*,required_assets,decision_at,valuation_date,replay_through,mode):
    """The trading status observed later is admissible only in explicit historical mode."""
    if not isinstance(mode,ExecutionMode):
        raise ValueError("Choose an explicit execution visibility mode")
    decision,end=shanghai(decision_at),shanghai(replay_through)
    needed=set(required_assets)
    if not needed or end<decision or decision.date()<valuation_date:
        raise ValueError("Invalid execution search bounds")
    mornings={}
    for item in opens:
        if item.asset_id not in needed:
            continue
        key=(item.execution_date,shanghai(item.open_at))
        by_asset=mornings.setdefault(key,{})
        if item.asset_id in by_asset:
            raise ValueError("Duplicate opening candidate")
        by_asset[item.asset_id]=item
    for (day,opening),items in sorted(mornings.items()):
        if not (day>valuation_date and decision<opening<=end) or set(items)!=needed:
            continue
        if not all(row.scheduled_session and row.status==SessionStatus.OBSERVED for row in items.values()):
            continue
        if mode==ExecutionMode.KNOWN and not all(row.status_available_at is not None and
                shanghai(row.status_available_at)<=opening for row in items.values()):
            continue
        return opening
    return None


@dataclass(frozen=True)
class MarkInput:
    date: date
    status: SessionStatus
    observed_value: Decimal | None
    shares_per_prior: Decimal = ONE


@dataclass(frozen=True)
class ValuationMark:
    date: date
    status: SessionStatus
    price: Decimal | None
    stale_price: bool


def value_sessions(records):
    """Only proven market closure or halt can carry a previous quote."""
    previous,previous_date=None,None
    for row in records:
        if previous_date is not None and row.date<=previous_date:
            raise ValueError("Daily valuation rows must uniquely increase")
        previous_date=row.date
        ratio=amount(row.shares_per_prior)
        if ratio<=ZERO:
            raise ValueError("Invalid split term")
        if row.status==SessionStatus.OBSERVED:
            if row.observed_value is None or amount(row.observed_value)<=ZERO:
                raise ValueError("An observed close needs a positive quote")
            previous=amount(row.observed_value)
            yield ValuationMark(row.date,row.status,previous,False)
        else:
            if row.observed_value is not None:
                raise ValueError("Non-observed status cannot introduce a raw close")
            if previous is not None:
                previous=previous/ratio
            if row.status==SessionStatus.MISSING:
                previous=None
            carry=previous is not None and row.status in (SessionStatus.HALTED,SessionStatus.CLOSED)
            yield ValuationMark(row.date,row.status,previous if carry else None,carry)


def observed_return_spans(records,distributions):
    """Cash economics from audited terms, with missing-gap returns left blank."""
    previous=None
    distance=0
    share_factor=ONE
    cash=ZERO
    blocked=False
    for row in records:
        ratio=amount(row.shares_per_prior)
        if ratio<=ZERO:
            raise ValueError("Invalid split term")
        distance += 1
        cash += share_factor*amount(distributions.get(row.date,ZERO))
        share_factor *= ratio
        if row.status==SessionStatus.MISSING:
            blocked=True
        if row.status!=SessionStatus.OBSERVED:
            continue
        close=amount(row.observed_value)
        if close<=ZERO:
            raise ValueError("An observed close needs a positive quote")
        change=(close*share_factor+cash)/previous-ONE if previous is not None and not blocked else None
        yield dict(date=row.date,observed_session_span=distance if previous is not None else None,
            daily_return=change if distance==1 else None,interval_holding_return=change)
        previous=close
        distance=0
        share_factor=ONE
        cash=ZERO
        blocked=False
