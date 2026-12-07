"""D6-R1 execution and evidence adapter over the frozen D6 ledger."""
from copy import deepcopy
from dataclasses import dataclass

from ..c3a.policy import extra_needed
from ..c3b.allocation import budget_orders, error, quote, value
from ..c3b.mechanism import Need, SellPermit
from ..d6.ledger import D6Ledger, restrict
from ..d6.policy import Costs, Q, ZERO, assess, sufficient


@dataclass(frozen=True)
class FeeGrant:
    id: str
    purpose: str
    assets: frozenset
    expires: int

    def allows(self, purpose, asset, session):
        return self.purpose == purpose and asset in self.assets and session <= self.expires


def single(gross, cost, policy, grant, improves):
    if gross <= 0:
        return "invalid_amount"
    ratio = cost / gross
    if policy.hard is not None and ratio > policy.hard:
        return "hard_limit"
    if policy.soft is None or ratio <= policy.soft:
        return "ordinary"
    return "exception" if grant and improves else "requires_exception"


class RevisedLedger(D6Ledger):
    def __init__(self, *args, grants=(), cancellations=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.forecast = dict(self.forecast)
        self.grants = tuple(grants)
        self.cancellations = cancellations or {}
        self.proof = []
        self.wait_proof = []
        self.preflow = []
        self.at_open = False

    def fee_check(self, ticket, purpose, phase, before, after, delta):
        asset, units, gross, commission, slip = ticket
        policy = self.case.policy
        # A favorable portfolio-wide outcome is required for an active leg exception.
        improves = (delta >= Q(".005") and after.score < before.score
            and abs(after.equity) <= max(abs(before.equity),policy.ordinary)
            and (after.internal or ZERO) <= max(before.internal or ZERO,policy.ordinary)
            and all(abs(gap) <= max(abs(before.gap[a]),policy.ordinary) for a,gap in after.gap.items())
            and set(after.missing) <= set(before.missing))
        eligible = next((g for g in self.grants if g.allows(purpose,asset,self.i)),None)
        result = single(gross,commission+slip,policy,eligible,improves)
        self.proof.append(dict(case=self.case.id,session=self.i,date=self.p.day,phase=phase,
            purpose=purpose,asset=asset,units=units,gross=gross,cost=commission+slip,
            need=self.active.id if self.active else "", result=result,
            soft=policy.soft,hard=policy.hard,delta=delta,risk_before=before.score,
            risk_after=after.score,improves=improves,grant=eligible.id if eligible else ""))
        return result in ("ordinary","exception")

    def allowed_passive(self,bids,prices,wallet):
        legal=[]
        before=self.risk(prices)
        baseline=error(self.held,prices,self.case.weights,wallet.total,self.strategic,self.outstanding)
        for bid in bids:
            held,cash,after=self.holdings_after(self.held,[bid],prices,wallet.total)
            delta=baseline-error(held,prices,self.case.weights,cash,self.strategic,self.outstanding)
            if self.fee_check(bid,"passive","open" if self.at_open else "proposal",before,after,delta):
                legal.append(bid)
        return legal

    def plan_sale(self,sales,prices,permit):
        if not permit.accepts(sales,self.held,self.i,"rebalance"):
            return "sale_scope_or_lot",None
        if len({a for a,_,_ in sales}) != len(sales) or any(n % self.case.lots[a] for a,n,_ in sales):
            return "sale_scope_or_lot",None
        held=self.held.copy()
        costs=Costs(anchor=self.costs.anchor)
        tickets=[]
        for asset,units,price in sales:
            gross,fee,slip=self.case.fee.amounts(units,price)
            if gross<=fee+slip:
                return "sale_cost",None
            tickets.append((asset,units,gross,fee,slip))
            costs=costs.record(fee+slip,gross)
            held[asset]-=units
        proceeds=costs.gross-costs.actual
        before=self.risk(prices)
        funds=deepcopy(self.cash)
        targets={(a,"buy") for a,g in before.gap.items() if g<0 and a in self.p.opens
                 and (self.cycle is None or a in self.cycle["targets"])}
        with restrict(funds,lambda _:False):
            funds.add("projected-demand",proceeds,"projection",targets)
            bids,status=quote(held,prices,self.case.weights,funds,self.i,self.case.fee,self.case.lots,
                              self.case.method,self.strategic,self.outstanding)
            if not bids or len(budget_orders(bids,funds,self.i))!=len(bids):
                return "no_linked_purchase:"+status,None
        projected,cash,after=self.holdings_after(held,bids,prices,funds.total)
        base=error(self.held,prices,self.case.weights,self.cash.total,self.strategic,self.outstanding)
        delta=base-error(projected,prices,self.case.weights,cash,self.strategic,self.outstanding)
        phase="sale_open_preflight" if self.at_open else "sale_preflight"
        sale_ok=[self.fee_check(t,"sale",phase,before,after,delta) for t in tickets]
        buy_ok=[self.fee_check(t,"followup",phase,before,after,delta) for t in bids]
        amount=sum(t[2] for t in bids)
        direct=sum(t[3]+t[4] for t in bids)
        cumulative=costs.allowed(direct,amount,self.case.policy.complete_cost)
        if not all(sale_ok+buy_ok) or not cumulative:
            self.event("joint_preflight_rejected",phase=phase,sale_ticket_ok=all(sale_ok),
                buy_ticket_ok=all(buy_ok),cumulative_ok=cumulative,
                estimated_gross=costs.gross+amount,estimated_cost=costs.actual+direct)
            return ("single_ticket_cost" if not all(sale_ok+buy_ok) else "whole_demand_cost"),None
        if not sufficient(before,after,delta,base,self.case.policy):
            return "insufficient_projected_improvement",None
        return "candidate",(costs.gross+amount,costs.actual+direct,delta,tuple(t[0] for t in bids))

    def current_followup(self,bids,prices):
        if not bids:
            return "no_followup_candidate"
        before={a:h+self.cycle["sold"].get(a,ZERO) for a,h in self.held.items()}
        cash=self.cash.total-self.cycle["proceeds"]
        baseline=error(before,prices,self.case.weights,cash,self.strategic,self.outstanding)
        held,free,after=self.holdings_after(self.held,bids,prices,self.cash.total)
        delta=baseline-error(held,prices,self.case.weights,free,self.strategic,self.outstanding)
        risk=assess(value(before,prices),self.case.weights,sum(value(before,prices).values(),
                    cash+self.strategic+self.outstanding))
        checks=[self.fee_check(t,"followup","open" if self.at_open else "settled",risk,after,delta) for t in bids]
        result=super().current_followup(bids,prices)
        return "single_ticket_cost" if not all(checks) else result

    def trade_open(self,prices):
        before_position=self.held.copy()
        before_sources={k:(s.amount,s.reserved,s.expiry,tuple(sorted(s.scope)),s.source)
                        for k,s in self.cash.cash.items()} if self.orders else {}
        stage=self.stage
        decision=self.decision
        need=self.active.id if self.active else ""
        permit=self.active.permit if self.active else None
        tags={o.asset:dict(o.tags) for o in self.orders} if stage not in ("sale",None) else {}
        n=len(self.actions)
        self.at_open=True
        try:
            result=super().trade_open(prices)
        finally:
            self.at_open=False
        fills=[e for e in self.actions[n:] if e["state"]=="filled"]
        # Each fill carries pre-open authorization facts and the cash actually drawn by source.
        for fill in fills:
            a=fill["asset"]
            reserved=tags.get(a,{})
            draw={}
            due=fill["paid"]
            for key,limit in reserved.items():
                funded=min(limit,due)
                draw[key]=funded
                due-=funded
            fill.update(session=self.i,decision_session=decision,lots=self.case.lots[a],
                owned=before_position[a],positions_after=self.held[a],
                grant_id=need if stage=="sale" else "research-buy-scope",
                reservation_json={k:[str(x) if i<2 else x for i,x in enumerate(before_sources[k])] for k in reserved},
                draws_json={k:str(v) for k,v in draw.items()},
                source_after_json={k:str(self.cash.cash[k].amount) for k in reserved},
                eligible_open=self.open_ok,permit_expiry=permit.expiry if permit else None,
                permit_purpose=permit.purpose if permit else "",permit_scope=sorted(permit.scope) if permit else [],
                permit_maximum=permit.maximum if permit else None)
        return result

    def active_request(self,old_risk,month,week):
        self.preflow.append(dict(preflow_equity=float(old_risk.equity_signed),
            preflow_sleeve=float(old_risk.sleeve),preflow_internal=float(old_risk.internal)))
        policy=self.case.policy
        risk=self.risk(self.marks)
        severity,fresh=self.observed_risk(risk)
        cancelled=self.cancellations.get(self.i,())
        for session in cancelled:
            self.forecast.pop(session,None)
        start=self.wait_from
        gate_inputs,prices=self.signature()
        eligible=self.gate.eligible(self.i,gate_inputs+(severity,),prices)
        reason=""
        if start is not None:
            if fresh and severity=="normal":
                reason="market_recovery"
            elif fresh and severity=="severe":
                reason="severe_upgrade"
            elif any(self.i<=k<=start+policy.days for k in cancelled):
                reason="known_cancellation"
            elif self.i>=start+policy.days:
                reason="expired"
            if reason:
                self.wait_from=None
                self.wait_finished=reason!="market_recovery"
                self.event("wait_recovered" if reason=="market_recovery" else "wait_review",
                    reason=reason,elapsed=self.i-start,
                    source="buy_or_joint" if self.filled_today else "market_without_fill")
        self.wait_proof.append(dict(case=self.case.id,session=self.i,date=self.p.day,severity=severity,
            fresh=fresh,gate=eligible,start=start,deadline=start+policy.days if start is not None else None,
            cancelled=any(start is not None and self.i<=k<=start+policy.days for k in cancelled),
            exit=reason,active=self.active.id if self.active else ""))
        if fresh and severity=="normal":
            self.wait_finished=False
            return
        if (not self.case.active or self.active or self.orders or self.stopped or self.paused_after_sale
                or not self.open_ok or not fresh or risk.equity < -policy.ordinary):
            if reason and reason!="market_recovery":
                self.event("wait_exit_no_execution",reason="position_or_market_or_authority_gate")
            return
        due={"daily":True,"weekly":week,"monthly":month,"event":self.risk_observations[-1]["notice"]}[policy.frequency]
        if not (due or start is not None or severity=="severe"):
            return
        if not eligible:
            if reason:
                self.event("wait_exit_no_execution",reason="duplicate_gate")
            return
        bids=self.allowed_passive(self.quote()[0],self.marks,self.cash)
        if bids and self.holdings_after(self.held,bids,self.marks,self.cash.total)[2].score<=policy.ordinary:
            return
        if not self.wait_finished and severity=="ordinary" and policy.wait!="none" and policy.days:
            start=self.i if self.wait_from is None else self.wait_from
            amount=sum((n for k,n in self.forecast.items() if self.i<k<=start+policy.days),ZERO)
            projected=False
            lower=extra_needed(value(self.held,self.marks),self.case.weights,self.total(self.marks),policy.ordinary)
            if amount and lower is not None and amount>=lower:
                pretend=deepcopy(self.cash)
                pretend.add("known-plan",amount,"forecast",self.scope)
                bids=self.allowed_passive(self.quote(pretend)[0],self.marks,pretend)
                projected=bool(bids and self.holdings_after(self.held,bids,self.marks,pretend.total)[2].score<=policy.ordinary)
            if policy.wait=="fixed" or projected or (not policy.early and self.wait_from is not None and amount):
                if self.wait_from is None:
                    self.event("waiting",deadline=start+policy.days,known=amount)
                self.wait_from=start
                return
            if self.wait_from is not None:
                self.event("wait_review",reason="capacity_insufficient",elapsed=self.i-start)
                self.wait_proof[-1]["exit"]="capacity_insufficient"
            self.wait_from=None
            self.wait_finished=True
        self.gate.record(self.i,gate_inputs+(severity,),prices)
        if self.case.active=="denied":
            self.event("authorization_denied")
            return
        permit=SellPermit(frozenset((a,"sell") for a in self.held),Q(50000),self.i+20,reuse=self.case.reuse)
        sales=self.sale_rows(risk,self.marks)
        status,estimate=self.plan_sale(sales,self.marks,permit)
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
        self.post(sales,"sale")
