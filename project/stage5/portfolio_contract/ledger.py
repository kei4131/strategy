"""Point examples for securities, cash and receivables in RMB."""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
ZERO = Decimal("0")
ONE = Decimal("1")
ASSET_GROUP = {"159915":"equity","512890":"equity","511010":"bond","511520":"bond"}
SLEEVES = ("rotation","dividend","bond")
TARGETS = {key:dict(zip(SLEEVES,(Decimal(weight),Decimal(".5")-Decimal(weight),Decimal(".5"))))
           for key,weight in zip("ABCDE",("0",".125",".25",".375",".5"))}


def amount(value):
    result = Decimal(str(value))
    if not result.is_finite() or result<ZERO:
        raise ValueError("Expected a finite nonnegative amount")
    return result


def shanghai(instant):
    if not isinstance(instant,datetime) or instant.utcoffset() is None:
        raise ValueError("A timezone-aware timestamp is required")
    return instant.astimezone(SHANGHAI)


@dataclass(frozen=True)
class Dividend:
    event_id: str
    asset: str
    announced_on: date
    record_date: date
    ex_date: date
    pay_date: date
    per_old_share: Decimal

    def __post_init__(self):
        if not self.announced_on<=self.record_date<=self.ex_date<=self.pay_date:
            raise ValueError("Inconsistent distribution dates")
        if amount(self.per_old_share)<=ZERO:
            raise ValueError("Distribution amount must be positive")


@dataclass(frozen=True)
class Entitlement:
    event_id: str
    old_shares: Decimal
    recorded_at: datetime


@dataclass(frozen=True)
class LockedCash:
    value: Decimal
    released_at: datetime | None


@dataclass(frozen=True)
class RotationState:
    signal_key: str
    pending_target: str | None
    last_executed_month: str | None


@dataclass
class Account:
    name: str
    positions: dict[str,Decimal] = field(default_factory=dict)
    available_cash: Decimal = ZERO
    waiting_cash: Decimal = ZERO
    accrued_fee: Decimal = ZERO
    receivable: dict[str,Decimal] = field(default_factory=dict)
    locked: dict[str,LockedCash] = field(default_factory=dict)
    recognized: set[str] = field(default_factory=set)
    settled: set[str] = field(default_factory=set)
    interest_days: set[date] = field(default_factory=set)
    split_events: set[str] = field(default_factory=set)
    rotation_state: RotationState | None = None

    def __post_init__(self):
        self.positions = {asset:amount(shares) for asset,shares in self.positions.items()}
        self.available_cash = amount(self.available_cash)
        self.waiting_cash = amount(self.waiting_cash)
        self.accrued_fee = amount(self.accrued_fee)

    def cash_total(self):
        return self.available_cash+self.waiting_cash+sum((item.value for item in self.locked.values()),ZERO)

    def unreserve_waiting(self,value):
        value=amount(value)
        if value>self.waiting_cash:
            raise ValueError("Waiting reserve is smaller than the release")
        self.waiting_cash -= value
        self.available_cash += value

    def snapshot_entitlement(self,event,as_of):
        when=shanghai(as_of)
        if when.date()!=event.record_date or when.time()<time(15):
            raise ValueError("Entitlement requires the holdings at record-date close")
        return Entitlement(event.event_id,self.positions.get(event.asset,ZERO),when)

    def accrue_dividend(self,event,entitlement,as_of):
        when=shanghai(as_of)
        recorded=shanghai(entitlement.recorded_at)
        if (event.event_id!=entitlement.event_id or event.event_id in self.recognized or
                when.date()!=event.ex_date or recorded.date()!=event.record_date or recorded.time()<time(15) or recorded>when):
            raise ValueError("Only eligible record-date holdings accrue once on the ex date")
        self.receivable[event.event_id]=amount(entitlement.old_shares)*amount(event.per_old_share)
        self.recognized.add(event.event_id)

    def settle_dividend(self,event,credited_at,sessions,confirmed_available_at=None):
        credited=shanghai(credited_at)
        if credited.date()<event.pay_date or event.event_id not in self.receivable or event.event_id in self.settled:
            raise ValueError("No eligible outstanding dividend can be settled")
        if confirmed_available_at is not None:
            release=shanghai(confirmed_available_at)
            if release<credited:
                raise ValueError("Funds cannot be available before cash settlement")
        else:
            release=conservative_cash_open(credited,sessions)
        self.locked[event.event_id]=LockedCash(self.receivable.pop(event.event_id),release)
        self.settled.add(event.event_id)

    def release_spendable(self,as_of):
        when=shanghai(as_of)
        releasing=[key for key,item in self.locked.items() if item.released_at and item.released_at<=when]
        for key in releasing:
            self.available_cash += self.locked.pop(key).value

    def buy(self,asset,shares,raw_price,fee=ZERO):
        shares,price,fee=map(amount,(shares,raw_price,fee))
        cost=shares*price+fee
        if asset not in ASSET_GROUP or shares<=ZERO or price<=ZERO or cost>self.available_cash:
            raise ValueError("Buy requires positive raw-price shares and sufficient available cash")
        self.available_cash -= cost
        self.positions[asset]=self.positions.get(asset,ZERO)+shares

    def apply_split(self,event_id,asset,ratio,*,effective_at,as_of):
        ratio=amount(ratio)
        if shanghai(as_of)<shanghai(effective_at) or event_id in self.split_events or ratio<=ZERO:
            raise ValueError("Split is not yet effective or was already applied")
        after=self.positions.get(asset,ZERO)*ratio
        if after!=after.to_integral_value():
            raise ValueError("A known cash-in-lieu term is required for fractional entitlements")
        self.positions[asset]=after
        self.split_events.add(event_id)

    def accrue_interest(self,day,previous_close_eligible_cash,daily_rate):
        if self.interest_days and day<=max(self.interest_days):
            raise ValueError("Interest dates must be posted once and in order")
        self.available_cash += amount(previous_close_eligible_cash)*amount(daily_rate)
        self.interest_days.add(day)


def conservative_cash_open(credited_at,sessions):
    day=shanghai(credited_at).date()
    next_sessions=[shanghai(t) for t in sessions if shanghai(t).date()>day]
    return min(next_sessions,default=None)


def transfer(source,destination,value,*,fee=ZERO):
    """An internal cash allocation. Strategy signal state remains external to this operation."""
    value,fee=map(amount,(value,fee))
    if source is destination or value<=ZERO or source.available_cash<value+fee:
        raise ValueError("Transfer requires distinct accounts and sufficient settled cash")
    source.available_cash -= value+fee
    destination.available_cash += value


def capture_interest_base(accounts):
    if len({book.name for book in accounts})!=len(accounts):
        raise ValueError("Duplicate account cash")
    return {book.name:book.available_cash+book.waiting_cash for book in accounts}


def accrue_open_interest(accounts,previous_close_by_account,day,daily_rate):
    if set(previous_close_by_account)!={book.name for book in accounts} or len(accounts)!=len(previous_close_by_account):
        raise ValueError("Use a single previous-close cash snapshot with unique accounts")
    if any(book.interest_days and day<=max(book.interest_days) for book in accounts):
        raise ValueError("The interest was already posted or is out of sequence")
    rate=amount(daily_rate)
    balances={name:amount(balance) for name,balance in previous_close_by_account.items()}
    for book in accounts:
        book.accrue_interest(day,balances[book.name],rate)


def look_through(accounts,quotes,nominal):
    """Use bottom-up market values. Strategy NAV is never added to its holdings."""
    if len({book.name for book in accounts})!=len(accounts):
        raise ValueError("Duplicate component account")
    if set(nominal)!=set(SLEEVES) or sum(map(amount,nominal.values()),ZERO)!=ONE:
        raise ValueError("Nominal sleeve weights must sum to one")
    value_by_asset ={asset:ZERO for asset in ASSET_GROUP}
    detail=[]
    for book in accounts:
        if not set(book.positions).issubset(ASSET_GROUP):
            raise ValueError("Unknown bottom-level asset")
        marks={asset:amount(quotes[asset]) for asset,shares in book.positions.items() if shares}
        if any(price<=ZERO for price in marks.values()):
            raise ValueError("Missing positive asset valuation")
        held={asset:book.positions[asset]*price for asset,price in marks.items()}
        for asset,value in held.items():
            value_by_asset[asset] += value
        securities=sum(held.values(),ZERO)
        cash=book.cash_total()
        receivable=sum(book.receivable.values(),ZERO)
        detail.append(dict(account=book.name,nominal=nominal.get(book.name,ZERO),securities=securities,
           waiting_cash=book.waiting_cash,tradable_cash=book.available_cash,
           locked_cash=cash-book.waiting_cash-book.available_cash,cash=cash,
           receivable=receivable,liabilities=book.accrued_fee,nav=securities+cash+receivable-book.accrued_fee))
    nav=sum((row["nav"] for row in detail),ZERO)
    if nav<=ZERO:
        raise ValueError("Nonpositive portfolio NAV")
    for row in detail:
        row["actual"]=row["nav"]/nav
    equity=sum((v for k,v in value_by_asset.items() if ASSET_GROUP[k]=="equity"),ZERO)
    bond=sum((v for k,v in value_by_asset.items() if ASSET_GROUP[k]=="bond"),ZERO)
    totals=dict(equity=equity,bond=bond,cash=sum((x["cash"] for x in detail),ZERO),
                receivable=sum((x["receivable"] for x in detail),ZERO),
                liabilities=-sum((x["liabilities"] for x in detail),ZERO))
    assert sum(totals.values(),ZERO)==nav
    return dict(nav=nav,modules=detail,securities=value_by_asset,
                security_weights={asset:value/nav for asset,value in value_by_asset.items()},
                weights={key:value/nav for key,value in totals.items()})
