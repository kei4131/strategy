"""D6 extension of the frozen C3-B raw-share simulation."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field, replace

from ..b2.precision import rounded
from ..c3a.policy import extra_needed
from ..c3b.allocation import after_buy, budget_orders, error, quote, value
from ..c3b.engine import Case, Ledger, schedule
from ..c3b.mechanism import Need, SellPermit
from .policy import Costs, Policy, Q, ZERO, assess, recovery_fraction, sufficient, ticket_allowed, wait_action


@dataclass(frozen=True)
class D6Case(Case):
    policy: Policy = field(default_factory=Policy)
    profile: str = ""
    hold: bool = False


@contextmanager
def restrict(wallet, permitted):
    original = {k: p.scope for k,p in wallet.cash.items()}
    try:
        for key, source in wallet.cash.items():
            if not permitted(key):
                source.scope = frozenset()
        yield
    finally:
        for key, scope in original.items():
            wallet.cash[key].scope = scope


class D6Ledger(Ledger):
    def __init__(self, case, points, splits, dividends, actual=None, forecast=None, faults=None):
        if actual is None:
            # Scheduled contributions are independent of whether the day's quote can trade.
            planned=schedule(case,[replace(p,common=True) for p in points])
            actual=planned
            if forecast is None and case.flows not in ("none","irregular"):
                forecast=planned
        super().__init__(case,points,splits,dividends,actual,forecast,faults)
        self.costs = Costs()
        self.cycle = None
        self.last_risk = None
        self.wait_finished = False
        self.risk_observations = []
        self.demand_costs = []
        self.had_buy = False
        self.cash_age = 0
        self.paused_after_sale = False

    def risk(self, prices, held=None, cash=None):
        return assess(value(self.held if held is None else held,prices),self.case.weights,
                      self.total(prices) if cash is None else cash)

    def rights_before_open(self):
        pnl = super().rights_before_open()
        if self.split_assets and self.active:
            self.stop_orders("corporate_action_reassessment")
        if self.i and self.case.policy.rate:
            days = (self.p.day-self.points[self.i-1].day).days
            interest = rounded(self.cash.budget(self.held,self.i-1)*self.case.policy.rate*days/365)
            if interest > 0:
                self.cash.add(f"research-interest-{self.i}",interest,"hypothetical_interest",self.scope)
                self.count["interest_cents"] += int(interest*100)
                pnl += interest
        return pnl

    def holdings_after(self, held, orders, prices, cash):
        post, free = after_buy(held,orders,cash)
        total = sum(value(post,prices).values(),free+self.strategic+self.outstanding)
        return post,free,assess(value(post,prices),self.case.weights,total)

    def improvement(self, held, cash, orders, prices, policy):
        after, rem, risk = self.holdings_after(held,orders,prices,cash)
        before = assess(value(held,prices),self.case.weights,sum(value(held,prices).values(),
                        cash+self.strategic+self.outstanding))
        base = error(held,prices,self.case.weights,cash,self.strategic,self.outstanding)
        delta = base-error(after,prices,self.case.weights,rem,self.strategic,self.outstanding)
        return sufficient(before,risk,delta,base,policy)

    def allowed_passive(self, bids, prices, wallet):
        pol=self.case.policy
        return [b for b in bids if ticket_allowed(b[2],b[3]+b[4],self.risk(prices),
                self.improvement(self.held,wallet.total,[b],prices,pol) if pol.exception else False,
                pol) in ("ordinary","authorized_exception")]

    def passive(self, inc, settled, month):
        if self.orders or self.active or self.stopped or not self.open_ok or (self.case.hold and self.had_buy):
            return
        budget=self.cash.budget(self.held,self.i)
        if not budget:
            return
        drive=month if self.case.frequency else bool(inc or settled or self.i%21==0)
        if self.i and (not drive or budget<self.case.amount_wait):
            return
        bids,status=self.quote()
        legal=self.allowed_passive(bids,self.marks,self.cash)
        if not legal or not self.post(legal,"passive"):
            self.event("no_passive_order",planner=status,authorized=budget,fee_deferred=bool(bids and not legal))

    def sale_rows(self, risk, prices):
        fraction=recovery_fraction(risk,self.case.policy)
        net=self.total(prices)
        return [(a,Q(n),prices[a]) for a,h in self.held.items()
                if (n:=int(max(ZERO,h-net*self.case.weights[a]/prices[a])*fraction
                          //self.case.lots[a])*self.case.lots[a])]

    def plan_sale(self, sales, prices, permit):
        if not permit.accepts(sales,self.held,self.i,"rebalance"):
            return "sale_scope_or_lot",None
        held=self.held.copy()
        costs=Costs(anchor=self.costs.anchor)
        for a,n,px in sales:
            g,f,s=self.case.fee.amounts(n,px)
            if g<=f+s:
                return "sale_cost",None
            costs=costs.record(f+s,g)
            held[a]-=n
        proceeds=costs.gross-costs.actual
        funds=deepcopy(self.cash)
        scope={(a,"buy") for a,g in self.risk(prices).gap.items()
               if g<0 and a in self.p.opens and (self.cycle is None or a in self.cycle["targets"])}
        with restrict(funds,lambda _:False):
            funds.add("projected-demand",proceeds,"projection",scope)
            bids,status=quote(held,prices,self.case.weights,funds,self.i,self.case.fee,self.case.lots,
                              self.case.method,self.strategic,self.outstanding)
            if not bids or len(budget_orders(bids,funds,self.i)) != len(bids):
                return "no_linked_purchase:"+status,None
        gross=sum(b[2] for b in bids)
        cost=sum(b[3]+b[4] for b in bids)
        if not costs.allowed(cost,gross,self.case.policy.complete_cost):
            return "whole_demand_cost",None
        following,cash,risk=self.holdings_after(held,bids,prices,funds.total)
        base=error(self.held,prices,self.case.weights,self.cash.total,self.strategic,self.outstanding)
        delta=base-error(following,prices,self.case.weights,cash,self.strategic,self.outstanding)
        if not sufficient(self.risk(prices),risk,delta,base,self.case.policy):
            return "insufficient_projected_improvement",None
        return "candidate",(costs.gross+gross,costs.actual+cost,delta,tuple(b[0] for b in bids))

    def observed_risk(self, risk):
        severity=risk.severity(self.case.policy)
        fresh=all(a in self.p.opens for a in self.held)
        key=(severity, "excess" if risk.equity>0 else "shortfall",risk.missing) if severity!="normal" else ("normal",)
        actual_cash=self.cash.total-self.cash.locked
        self.cash_age=self.cash_age+1 if actual_cash>0 else 0
        repeat=key==self.last_risk
        if not repeat:
            self.count["notices"]+=int(severity!="normal")
        self.last_risk=key
        self.risk_observations.append(dict(date=self.p.day,severity=severity,notice=not repeat and severity!="normal",
             equity=float(risk.equity),sleeve=float(risk.sleeve),internal=float(risk.internal or ZERO),
             missing=len(risk.missing),fresh=fresh,cash_age=self.cash_age))
        return severity,fresh

    def active_request(self, old_risk, month, week):
        pol=self.case.policy
        risk=self.risk(self.marks)
        severity,fresh=self.observed_risk(risk)
        if severity=="normal":
            if self.wait_from is not None:
                self.event("wait_recovered",days=self.i-self.wait_from,
                           source="buy_or_joint" if self.filled_today else "market_without_fill")
            self.wait_from=None
            self.wait_finished=False
            return
        if not self.case.active or self.active or self.orders or self.stopped or self.paused_after_sale or not self.open_ok or not fresh:
            return
        if risk.equity < -pol.ordinary:
            return  # equity shortage is handled by buy-only, not a risk-reduction sell
        due={"daily":True,"weekly":week,"monthly":month,"event":self.risk_observations[-1]["notice"]}[pol.frequency]
        if not (due or self.wait_from is not None or severity=="severe"):
            return
        fingerprint,prices=self.signature()
        if not self.gate.eligible(self.i,fingerprint+(severity,),prices):
            return
        bids=self.allowed_passive(self.quote()[0],self.marks,self.cash)
        if bids and self.holdings_after(self.held,bids,self.marks,self.cash.total)[2].score<=pol.ordinary:
            return
        if not self.wait_finished:
            start=self.i if self.wait_from is None else self.wait_from
            amount=sum((n for k,n in self.forecast.items() if self.i<k<=start+pol.days),ZERO)
            projected=False
            lower=extra_needed(value(self.held,self.marks),self.case.weights,self.total(self.marks),pol.ordinary)
            if amount and lower is not None and amount>=lower:
                pretend=deepcopy(self.cash)
                pretend.add("known-plan",amount,"forecast",self.scope)
                bids=self.allowed_passive(self.quote(pretend)[0],self.marks,pretend)
                projected=bool(bids and self.holdings_after(self.held,bids,self.marks,pretend.total)[2].score<=pol.ordinary)
            action=wait_action(pol,risk,self.i-start,projected,bool(amount))
            if action=="wait":
                if self.wait_from is None:
                    self.event("waiting",deadline=start+pol.days,known=amount)
                self.wait_from=start
                return
            if self.wait_from is not None:
                self.event("wait_review",reason=action,elapsed=self.i-start)
            self.wait_from=None
            self.wait_finished=True
        self.gate.record(self.i,fingerprint+(severity,),prices)
        if self.case.active=="denied":
            self.event("authorization_denied")
            return
        permit=SellPermit(frozenset((a,"sell") for a in self.held),Q(50000),self.i+20,reuse=self.case.reuse)
        status,estimate=self.plan_sale(self.sale_rows(risk,self.marks),self.marks,permit)
        if not estimate:
            self.event("temporarily_no_candidate",reason=status)
            return
        turnover,cost,delta,targets=estimate
        self.costs=Costs(anchor=turnover)
        self.cycle=dict(targets=targets,sold={},proceeds=ZERO,initial_estimate=cost,
                        start_value=self.total(self.marks),reached_sale=False)
        label=f"{self.case.id}-demand-{self.count['demand_created']+1}"
        self.active=Need(label,self.i,(severity,),tuple(self.case.weights.items()),permit)
        self.event("demand_created",gross_expected=turnover,cost_expected=cost,delta=delta,targets=str(targets))
        self.post(self.sale_rows(risk,self.marks),"sale")

    def current_followup(self, bids, prices):
        if not bids:
            return "no_followup_candidate"
        g=sum(b[2] for b in bids)
        cost=sum(b[3]+b[4] for b in bids)
        self.event("cost_recheck",gross_before=self.costs.gross,cost_before=self.costs.actual,
                   next_gross=g,next_cost=cost,anchor=self.costs.anchor,
                   budget=self.costs.anchor*self.case.policy.complete_cost)
        if not self.costs.allowed(cost,g,self.case.policy.complete_cost):
            return "whole_demand_cost"
        before={a:h+self.cycle["sold"].get(a,ZERO) for a,h in self.held.items()}
        cash=self.cash.total-self.cycle["proceeds"]
        follow,free,risk=self.holdings_after(self.held,bids,prices,self.cash.total)
        base=error(before,prices,self.case.weights,cash,self.strategic,self.outstanding)
        delta=base-error(follow,prices,self.case.weights,free,self.strategic,self.outstanding)
        if not sufficient(self.risk(prices,before,sum(value(before,prices).values(),cash+self.strategic+self.outstanding)),
                          risk,delta,base,self.case.policy):
            return "insufficient_rechecked_improvement"
        return None

    def stop_orders(self, reason):
        if self.stage!="sale":
            for order in self.orders:
                self.cash.release(order.tags)
        self.orders=[]
        self.event("paused_before_trade",reason=reason)
        if self.active:
            self.terminal(reason)

    def trade_open(self, px):
        if not self.orders or self.stopped or not self.open_ok or self.faults.get(self.i)=="unknown":
            return super().trade_open(px)
        stale=bool(self.split_assets) and self.active is not None
        if self.active and (stale or self.i>self.active.permit.expiry):
            self.stop_orders("corporate_action_reassessment" if stale else "authority_expired")
            return super().trade_open(px)
        stage=self.stage
        if stage=="sale":
            sales=[(a,n,px[a]) for a,n,_ in self.orders]
            reason,estimate=self.plan_sale(sales,px,self.active.permit)
            if not estimate:
                self.stop_orders("sale_recheck:"+reason)
                return super().trade_open(px)
        else:
            valid=[]
            for order in self.orders:
                a,n=order.asset,order.units
                g,f,s=self.case.fee.amounts(n,px[a])
                row=(a,n,g,f,s)
                if stage=="passive" and self.allowed_passive([row],px,self.cash):
                    valid.append(order)
                elif stage=="followup":
                    valid.append(order)
                else:
                    self.cash.release(order.tags)
                    self.event("cost_rejected_open",asset=a)
            self.orders=valid
            if stage=="followup":
                bids=[(o.asset,o.units,*self.case.fee.amounts(o.units,px[o.asset])) for o in valid]
                funding_fail=any(g+f+s>sum(o.tags.values()) or
                                 any(not k.startswith(self.active.id+"/") or not self.cash.cash[k].usable(o.asset,self.i)
                                     for k in o.tags)
                                 for o,(_,_,g,f,s) in zip(valid,bids,strict=True))
                reason="followup_budget_or_scope" if funding_fail else self.current_followup(bids,px)
                if reason:
                    self.stop_orders("buy_recheck:"+reason)
                    return super().trade_open(px)
        begin=len(self.actions)
        delta,legs,stage=super().trade_open(px)
        self.had_buy |= bool(legs["buys"])
        if self.active:
            self.costs=self.costs.record(legs["fees"]+legs["slippage"],legs["buy"]+legs["sell"])
            for event in self.actions[begin:]:
                if event["state"]=="filled" and event.get("side")=="sell":
                    self.cycle["sold"][event["asset"]]=event["shares"]
                    self.cycle["proceeds"]+=event["paid"]
            if (self.costs.actual > self.costs.anchor*self.case.policy.complete_cost or
                    stage=="followup" and legs["buys"] and
                    not self.costs.allowed(ZERO,ZERO,self.case.policy.complete_cost)):
                self.event("incurred_cost_exceeds_cap",actual=self.costs.actual)
                self.stop_orders("actual_excess_cost")
        return delta,legs,stage

    def followup(self,status,stats,risk):
        if not self.active or self.stopped:
            return
        if status=="sale" and not stats["sells"]:
            self.terminal("sale_unfilled")
            return
        if status=="followup":
            final=self.risk(self.marks)
            self.terminal("completed" if stats["buys"] and final.score<=self.case.policy.ordinary
                          else "filled_still_outside" if stats["buys"] else "followup_unfilled")
            return
        if self.orders or any(k.startswith(self.active.id+"/") for k in self.claims):
            return
        if self.i>self.active.permit.expiry:
            self.terminal("permission_expired")
            return
        if status is None and self.active.stage not in ("settlement","await_permission"):
            return
        if self.active.stage=="await_permission":
            return
        if not self.open_ok:
            return
        for key,src in self.cash.cash.items():
            if key.startswith(self.active.id+"/"):
                src.scope &= frozenset((a,"buy") for a in self.cycle["targets"])
        with restrict(self.cash,lambda key:key.startswith(self.active.id+"/")):
            bids,_=self.quote()
            reason=self.current_followup(bids,self.marks)
            posted=not reason and self.post(bids,"followup")
        if not posted:
            self.terminal("settled_recheck:"+(reason or "unreserved"))

    def terminal(self,state,**kwargs):
        if self.active:
            self.store_cost(state)
            if self.cycle["sold"] and state not in ("completed","filled_still_outside"):
                self.paused_after_sale=True
                self.event("active_lane_manual_review",reason=state)
        super().terminal(state,**kwargs)
        self.cycle=None
        self.costs=Costs()

    def store_cost(self, state):
        self.demand_costs.append(dict(id=self.active.id,state=state,created=self.points[self.active.created].day,
            end=self.p.day,estimated_gross=self.costs.anchor,estimated_direct=self.cycle["initial_estimate"],
            actual_gross=self.costs.gross,actual_direct=self.costs.actual,
            cost_over_expected=self.costs.actual/self.costs.anchor,
            cost_over_actual=self.costs.actual/self.costs.gross if self.costs.gross else None,
            cost_over_value=self.costs.actual/self.cycle["start_value"],received=self.active.received))

    def run(self):
        rows,actions,demands,counts=super().run()
        if self.active:
            self.store_cost("right_censored_"+self.active.stage)
        return rows,actions,demands,counts
