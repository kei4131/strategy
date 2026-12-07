"""Exact accounting and explicit authority for synthetic discrete trade plans."""
from dataclasses import dataclass, replace
from traceback import extract_tb

from ..state import Basis, InvalidInput, Q, State, deviations, number, read

ZERO = Q(0)
STRATEGIC = "@strategic"
OUTSIDE = "@outside_target"
TRANSFER_STEP = Q(".01")


class InvalidPlan(ValueError):
    """A proposed ticket list fails the exact financial contract."""


@dataclass(frozen=True)
class Tool:
    asset: str
    code: str
    channel: str
    step: Q
    minimum: Q = ZERO
    commission: Q = ZERO
    commission_floor: Q = ZERO
    buy_fee: Q = ZERO
    sell_fee: Q = ZERO
    price_deviation: Q = ZERO
    availability: str = "conditional"
    authorized: bool = True
    pricing: str = "clean_mark"

    def __post_init__(self):
        terms = ("step","minimum","commission","commission_floor","buy_fee","sell_fee","price_deviation")
        for name in terms:
            object.__setattr__(self,name,number(getattr(self,name),name))
        if (not isinstance(self.asset,str) or not self.asset or self.asset.startswith("@")
                or not isinstance(self.code,str) or not self.code or not self.step
                or self.channel not in ("ETF","fund") or self.availability not in ("conditional","verified","unknown","blocked")
                or type(self.authorized) is not bool or self.pricing not in ("clean_mark","execution_already_embedded")):
            raise InvalidInput("Invalid tool or channel contract")
        if (self.channel=="ETF" and (self.step.denominator!=1 or self.buy_fee or self.sell_fee)
                or self.channel=="fund" and (self.price_deviation or self.commission or self.commission_floor)
                or self.pricing!="clean_mark" and self.price_deviation
                or max(self.buy_fee,self.sell_fee,self.commission+self.price_deviation)>=1):
            raise InvalidInput("Unsupported or duplicated fee terms")

    def eligible(self, accept_conditional):
        return self.authorized and (self.availability=="verified" or
                                    self.availability=="conditional" and accept_conditional)


@dataclass(frozen=True)
class Authority:
    budget: object = None
    conditional_tools: bool = False
    sell: bool = False
    proceeds_immediate: bool = False


@dataclass(frozen=True)
class Context:
    basis: Basis
    tools: tuple[Tool | None, ...]
    authority: Authority


@dataclass(frozen=True)
class Ticket:
    asset: str
    code: str
    direction: str
    steps: int
    shares: Q
    gross: Q
    value: Q
    fee: Q
    price_loss: Q
    cash: Q

    @property
    def cost(self):
        return self.fee+self.price_loss


@dataclass(frozen=True)
class Projection:
    tickets: tuple[Ticket, ...]
    vector: tuple[int, ...]
    holdings: tuple[Q, ...]
    strategic: Q
    free: Q
    total: Q
    old_used: Q
    new_used: Q
    fees: Q
    price_loss: Q
    turnover: Q
    paid: Q
    proceeds: Q
    transfer: Q
    budget_used: Q
    residual: Q
    metrics: tuple | None
    proxy: Q | None


@dataclass(frozen=True)
class Plan:
    original: State
    method: str
    status: str
    reason: str
    context: Context | None = None
    projection: Projection | None = None
    audit: dict | None = None


def context(state,target,tools,authority):
    base = read(state,target,0)
    if not isinstance(authority,Authority) or any(type(x) is not bool for x in
            (authority.conditional_tools,authority.sell,authority.proceeds_immediate)):
        raise InvalidInput("Authority must be explicit")
    if not isinstance(tools,tuple) or any(not isinstance(t,Tool) for t in tools):
        raise InvalidInput("Expected immutable tools tuple")
    supplied = {t.asset:t for t in tools}
    if len(supplied)!=len(tools) or not set(supplied)<=set(base.assets):
        raise InvalidInput("Duplicate or unknown tool asset")
    if any(a in supplied and supplied[a].channel=="ETF" and u.denominator!=1 for a,u in zip(base.assets,base.units,strict=True)):
        raise InvalidInput("Existing ETF holdings must represent whole shares")
    active = tuple(supplied[a] if a in supplied and supplied[a].eligible(authority.conditional_tools)
                   else None for a in base.assets)
    return Context(base,active,authority)


def authorize(c):
    return replace(c,basis=replace(c.basis,budget=number(c.authority.budget,"authorized budget")))


def economics(tool,mark,n):
    if type(n) is not int or not n:
        raise InvalidPlan("Nonzero exact integer ticket required")
    direction = "buy" if n>0 else "sell"
    a = abs(n)
    if tool.channel=="ETF":
        shares = a*tool.step
        gross = shares*mark
        fee = max(tool.commission_floor,gross*tool.commission)
        loss = gross*tool.price_deviation
        cash = gross+fee+loss if n>0 else gross-fee-loss
        value = gross
    elif n>0:
        gross = a*tool.step
        value = gross/(1+tool.buy_fee)
        fee = gross-value
        shares = value/mark
        loss = ZERO
        cash = gross
    else:
        gross = a*tool.step
        fee = gross*tool.sell_fee
        shares = gross/mark
        value = gross
        loss = ZERO
        cash = gross-fee
    return Ticket(tool.asset,tool.code,direction,a,shares,gross,value,fee,loss,cash)


def maximum_buy(tool,mark,limit):
    if not tool or limit<=0:
        return 0
    if tool.channel=="fund":
        n = int(limit//tool.step)
    else:
        v = mark*tool.step
        constant = v*(1+tool.price_deviation)
        n = min(int((limit-tool.commission_floor)//constant),int(limit//(constant+v*tool.commission)))
    return n if n>0 and economics(tool,mark,n).cash>=tool.minimum else 0


def min_steps(tool,mark):
    if not tool.minimum:
        return 1
    left,right=1,1
    while economics(tool,mark,right).cash<tool.minimum:
        right*=2
    while left<right:
        middle=(left+right)//2
        if economics(tool,mark,middle).cash>=tool.minimum:
            right=middle
        else:
            left=middle+1
    return left


def evaluate(c, vector, *, allow_sales=False):
    b = c.basis
    if (len(vector)!=len(b.assets)+1 or any(type(n) is not int for n in vector)
            or vector[-1]<0):
        raise InvalidPlan("Wrong vector size, fractional order or negative strategic transfer")
    if b.budget>b.free:
        raise InvalidPlan("Budget exceeds confirmed cash")
    tickets = []
    amounts = list(b.values)
    for i,(tool,mark,n) in enumerate(zip(c.tools,b.marks,vector[:-1],strict=True)):
        if n==0:
            continue
        if tool is None:
            raise InvalidPlan("Unavailable, unverified or unauthorized tool")
        if n<0 and not (allow_sales and c.authority.sell and c.authority.proceeds_immediate):
            raise InvalidPlan("Sale authority and simulated immediate settlement both required")
        ticket = economics(tool,mark,n)
        if ticket.cash<0 or (n>0 and ticket.cash<tool.minimum):
            raise InvalidPlan("Negative sale proceeds or buy below minimum payment")
        if n<0 and ticket.shares>b.units[i]:
            raise InvalidPlan("Sale exceeds verified holdings")
        amounts[i] += ticket.value if n>0 else -ticket.value
        tickets.append(ticket)
    transfer = vector[-1]*TRANSFER_STEP
    paid = sum(x.cash for x in tickets if x.direction=="buy")+transfer
    proceeds = sum(x.cash for x in tickets if x.direction=="sell")
    authorization_used = max(ZERO,paid-proceeds)
    if paid> b.budget+proceeds:
        raise InvalidPlan("Exact fees and payment exceed authorized budget")
    fee = sum(x.fee for x in tickets)
    loss = sum(x.price_loss for x in tickets)
    free = b.free+proceeds-paid
    strategic = b.strategic+transfer
    total = b.total-fee-loss
    residual = sum(amounts)+strategic+b.restricted+free-total
    if residual or free<0 or total<0:
        raise InvalidPlan("Cash, securities and economic value do not reconcile")
    new_used = min(b.received,authorization_used)
    values = (*amounts,strategic)
    outside = free+b.restricted
    errors = deviations(values,outside,b.weights,total)
    proxy = (sum(abs(v-w*total) for v,w in zip(values,b.weights,strict=True))+outside)/b.total if b.total else None
    return Projection(tuple(tickets),tuple(vector),tuple(amounts),strategic,free,total,
                      authorization_used-new_used,new_used,fee,loss,
                      sum(x.value for x in tickets),paid,proceeds,transfer,
                      authorization_used,residual,errors,proxy)


def location(error):
    frames = extract_tb(error.__traceback__)
    return dict(error_type=type(error).__name__,
                trace=" -> ".join(f"{f.name}:{f.lineno}" for f in frames))
