"""Conditional share-ledger adapter; separates monitoring, authorization and execution."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass

from ..state import Q
from ..b2.precision import rounded
from ..c3a.funding import Wallet
from ..c3a.policy import monitor,extra_needed
from ..c3a.trading import Fee,buy_fill,Order
from .allocation import error,fee_ratio,preflight,quote,budget_orders,after_buy,value
from .mechanism import Gate,Need,SellPermit,ORDINARY,SEVERE,ZERO,waiting_choice


FEES=Fee(Q(".0003"),Q(5),Q(".0002"))


@dataclass(frozen=True)
class Case:
    id: str
    initial: int
    method: str="R2"
    flows: str="100"
    lot_b: int=100
    fee: Fee=FEES
    active: str=""
    partial: Q=Q(1)
    edge: Q | None=None
    lag: int=2
    reuse: bool=True
    release_permission: bool=True
    dividends: bool=False
    expansion: bool=False
    strategic_only: bool=False
    calendar: str="joint"
    amount_wait: int=0
    minimum_gate: bool=False
    fee_limit: Q | None=None
    frequency: str=""
    window: tuple=("2019-01-18","2026-12-04")
    history_net: float | None=None

    @property
    def weights(self):
        if self.expansion:
            return {"D":Q(".4"),"G":Q(".1"),"B":Q(".5")}
        if self.strategic_only:
            return {"D":Q(".5")}
        return {"D":Q(".5"),"B":Q(".5")}

    @property
    def lots(self):
        return {a:self.lot_b if a=="B" else 100 for a in self.weights}


def schedule(case,points):
    first={}
    for i,p in enumerate(points):
        if p.common:
            first.setdefault((p.day.year,p.day.month),i)
    ix=[i for i in first.values() if i]
    if case.flows=="none":
        return {}
    if case.flows=="once":
        return {ix[11]:Q(500)} if len(ix)>11 else {}
    if case.flows=="pause":
        return {i:Q(100) for k,i in enumerate(ix) if not 24<=k<36}
    if case.flows=="irregular":
        amounts=(0,0,100,0,500,0,50)
        return {i:Q(amounts[k%7]) for k,i in enumerate(ix) if amounts[k%7]}
    amount=Q(case.initial,20) if case.flows=="5pct" else Q(case.flows)
    return dict.fromkeys(ix,amount)


class Ledger:
    def __init__(self,case,points,splits,dividends,actual,forecast,faults):
        self.case,self.points,self.splits,self.dividends=case,points,splits,dividends
        self.actual=schedule(case,points) if actual is None else actual
        self.forecast=((self.actual if case.flows not in ("none","irregular") else {})
                       if forecast is None and actual is None else (forecast or {}))
        self.faults=faults or {}
        self.held=dict.fromkeys(case.weights,ZERO)
        self.marks={a:points[0].marks[a] for a in self.held}
        self.scope=[(a,"buy") for a in self.held]
        self.cash=Wallet()
        self.strategic=Q(case.initial,2) if case.strategic_only else ZERO
        self.cash.add("opening",Q(case.initial)-self.strategic,"opening",self.scope)
        self.net=self.prior=Q(case.initial)
        self.units=float(case.initial)
        self.claims={}
        self.entitled={}
        self.actions=[]
        self.demands=[]
        self.rows=[]
        self.count=Counter()
        self.gate=Gate()
        self.active=None
        self.orders=[]
        self.stage=None
        self.decision=-1
        self.wait_from=None
        self.stopped=False
        self.month=None
        self.week=None

    @property
    def outstanding(self):
        return sum((x[0] for x in self.claims.values()),ZERO)

    def total(self,marks):
        return sum((h*marks[a] for a,h in self.held.items()),
                   self.cash.total+self.strategic+self.outstanding)

    def event(self,kind,**kwargs):
        self.count[kind]+=1
        self.actions.append(dict(date=self.p.day,state=kind,
                                 need=self.active.id if self.active else "",**kwargs))

    def terminal(self,state,**kwargs):
        if not self.active:
            return
        n=self.active
        self.demands.append(dict(id=n.id,decision=self.points[n.created].day,end=self.p.day,state=state,
                                 triggers="|".join(n.triggers),target=str(n.target),scope=str(sorted(n.permit.scope)),
                                 sell_cap=n.permit.maximum,deadline_session=n.permit.expiry,reuse=n.permit.reuse,
                                 fills=n.filled,received=n.received,**kwargs))
        self.event(state)
        for key,w in self.cash.cash.items():
            if key.startswith(n.id+"/"):
                w.scope=frozenset()
        self.active=None
        fingerprint,prices=self.signature()
        self.gate.record(self.i,fingerprint,prices)

    def signature(self):
        w=self.case.weights
        budgets=tuple((a,self.cash.budget([a],self.i)) for a in self.held)
        prices=tuple(self.marks[a]*self.case.lots[a] for a in self.held)
        rules=(budgets,tuple(w.items()),tuple(a for a in self.held if a in self.p.opens),
               self.case.reuse,self.case.release_permission)
        return rules,prices

    def quote(self,budget=None):
        return quote(self.held,self.marks,self.case.weights,budget or self.cash,self.i,
                     self.case.fee,self.case.lots,self.case.method,self.strategic,self.outstanding)

    def post(self,trades,stage):
        orders=budget_orders(trades,self.cash,self.i) if stage!="sale" else list(trades)
        if not orders:
            return False
        self.orders,self.stage,self.decision=orders,stage,self.i
        for o in orders:
            a,n,amount,scope=(o[0],o[1],ZERO,"") if stage=="sale" else (
                o.asset,o.units,o.predicted,str(sorted(o.tags)))
            self.event("submitted",asset=a,shares=n,decision=self.p.day,side=stage,
                       amount=amount,funding_sources=scope)
        return True

    def rights_before_open(self):
        pnl=ZERO
        self.split_assets=set()
        for a in self.held:
            f=self.splits.get((self.p.day,a),Q(1))
            if f!=1:
                old=self.held[a]*self.marks[a]
                self.held[a]*=f
                self.marks[a]/=f
                if old!=self.held[a]*self.marks[a]:
                    raise ArithmeticError("split created economic value")
                self.split_assets.add(a)
                self.event("split",asset=a,shares=self.held[a],factor=f)
        for e,_,_ in self.dividends:
            if self.p.day==e.ex_date and e.event_id in self.entitled:
                amount=rounded(self.entitled[e.event_id]*Q(str(e.per_old_share)))
                self.claims[e.event_id]=(amount,e.pay_date,"dividend")
                pnl+=amount
                self.event("dividend_receivable",amount=amount)
        return pnl

    def trade_open(self,px):
        delta=ZERO
        values={"buy":ZERO,"sell":ZERO,"fees":ZERO,"slippage":ZERO,"minimum":ZERO,"buys":0,"sells":0}
        if not self.orders or self.stopped:
            return delta,values,None
        if self.faults.get(self.i)=="unknown":
            self.stopped=True
            if self.active:
                self.active.stage="manual_review"
            self.event("unknown_quarantine")
            return delta,values,None
        expired=self.i-self.decision>20
        if not self.open_ok and not expired:
            self.event("blocked_market")
            return delta,values,None
        stage=self.stage
        gross_sold=ZERO
        for o in self.orders:
            a,n=(o[0],o[1]) if stage=="sale" else (o.asset,o.units)
            if expired or a in self.split_assets:
                if stage!="sale":
                    self.cash.release(o.tags)
                self.event("intent_expired" if expired else "intent_split_invalidated",asset=a)
                continue
            price=px[a]
            if stage=="sale":
                if not self.active.permit.accepts(((a,n,price),),self.held,self.i,"rebalance"):
                    self.event("sale_authority_rejected",asset=a)
                    continue
                g,f,s=self.case.fee.amounts(n,price)
                if g<=f+s or gross_sold+g>self.active.permit.maximum:
                    self.event("sale_authority_rejected",asset=a)
                    continue
                gross_sold+=g
                self.held[a]-=n
                self.claims[self.active.id+"/"+a]=(g-f-s,self.i+self.case.lag,"sale")
                delta+=g-f-s-n*price
                side="sell"
            else:
                g0,f0,s0=self.case.fee.amounts(n,price)
                if self.case.fee_limit is not None and (f0+s0)/g0>self.case.fee_limit:
                    self.cash.release(o.tags)
                    self.event("cost_rejected_open",asset=a)
                    continue
                linked=Order(a,"buy",n,sum(o.tags.values()),o.tags,self.active.id if self.active else "")
                filled=buy_fill(linked,self.cash,self.i,price,self.case.fee)
                if not filled:
                    self.event("price_budget_rejected",asset=a)
                    continue
                _,g,f,s=filled
                self.held[a]+=n
                delta+=n*price-g-f-s
                side="buy"
            values[side]+=g
            values[side+"s"]+=1
            values["fees"]+=f
            values["slippage"]+=s
            values["minimum"]+=f-rounded(g*self.case.fee.rate)
            if self.active:
                self.active.filled+=1
            self.event("filled",asset=a,side=side,shares=n,price=price,gross=g,
                       fee=f,slippage=s,paid=(g+f+s if side=="buy" else g-f-s),
                       decision=self.points[self.decision].day,funding_sources=str(sorted(o.tags)) if side=="buy" else "")
        self.orders=[]
        return delta,values,stage

    def settlements(self):
        new=False
        for key,(balance,due,kind) in tuple(self.claims.items()):
            available=self.p.day>=due if kind=="dividend" else self.i>=due and self.open_ok
            if not available:
                continue
            permitted=(self.case.dividends if kind=="dividend" else self.active is not None and
                       key.startswith(self.active.id+"/") and self.active.permit.reuse and self.case.release_permission
                       and self.i<=self.active.permit.expiry)
            self.cash.add(key,balance,kind,self.scope if permitted else (),
                          self.active.permit.expiry if permitted and kind=="sale" else None)
            del self.claims[key]
            self.event("cash_trade_allowed" if permitted else "cash_not_authorized",amount=balance,origin=kind)
            new|=permitted and balance>0
            if kind=="sale" and self.active:
                self.active.received+=1
                if not permitted:
                    self.active.stage="await_permission"
        for e,_,_ in self.dividends:
            if self.p.day==e.record_date:
                self.entitled[e.event_id]=self.held.get("B",ZERO)
        return new

    def followup(self,status,stats,risk):
        if not self.active or self.stopped:
            return
        if status=="sale":
            if stats["sells"]:
                if self.active.stage!="await_permission":
                    self.active.stage="settlement"
            else:
                self.terminal("sale_unfilled")
        if status=="followup":
            self.terminal("completed" if stats["buys"] and not risk.triggers(ORDINARY) else
                          "filled_still_outside" if stats["buys"] else "followup_unfilled",
                          final_gap=risk.sleeve,final_equity=risk.equity_signed,final_internal=risk.internal)
        if not self.active or self.orders:
            return
        if self.active.stage=="settlement" and not any(k.startswith(self.active.id+"/") for k in self.claims):
            self.active.stage="followup_ready"
        if self.active.stage=="followup_ready" and self.open_ok:
            bids,source=self.quote()
            if not bids or not self.post(bids,"followup"):
                self.event("no_followup_legal_order",planner=source)
                self.terminal("followup_unavailable")
        if self.active and self.active.stage=="await_permission" and self.i>self.active.permit.expiry:
            self.terminal("permission_expired")

    def active_request(self,risk,month,week):
        causes=risk.triggers(ORDINARY)
        self.count["observations"]+=1
        if not causes:
            if self.wait_from is not None:
                self.event("wait_ended_in_range",elapsed=self.i-self.wait_from,
                           attribution="market_or_buy_mixed" if self.filled_today else "market_or_valuation")
            self.wait_from=None
            return
        self.count["warnings"]+=1
        if risk.triggers(SEVERE):
            self.count["severe_warnings"]+=1
        if self.active or self.stopped:
            self.count["blocked_duplicate"]+=1
            return
        if not self.case.active or self.orders or not self.open_ok:
            return
        periodic=month if self.case.active=="full" else week
        if not periodic and self.wait_from is None:
            return
        w=self.case.weights
        h=self.held
        i=self.i
        budget=self.cash.budget(h,i)
        fingerprint,prices=self.signature()
        if not self.gate.eligible(i,fingerprint,prices):
            self.count["suppressed_review"]+=1
            return
        bids,_=self.quote()
        after,cash=after_buy(h,bids,self.cash.total)
        if bids and not monitor(value(after,self.marks),w,self.total(self.marks)-sum(
                (f+s+g-n*self.marks[a] for a,n,g,f,s in bids),ZERO)).triggers(ORDINARY):
            return  # existing cash can do the work; passive lane decides scheduling
        if self.case.active in ("F","G"):
            if self.wait_from is None:
                self.wait_from=i
                self.event("wait_started",triggers="|".join(causes))
            planned=sum((n for k,n in self.forecast.items() if i<k<=self.wait_from+5),ZERO)
            needed=extra_needed(value(h,self.marks),w,self.total(self.marks),ORDINARY)
            prospective=False
            if self.case.active=="G" and planned and needed is not None and planned>=needed:
                sandbox=deepcopy(self.cash)
                sandbox.add("hypothetical",planned,"predictive",self.scope)
                q,_=self.quote(sandbox)
                after,cash=after_buy(h,q,sandbox.total)
                total=sum(value(after,self.marks).values(),cash+self.strategic+self.outstanding)
                prospective=bool(q) and fee_ratio(q)<=Q(".01") and not monitor(
                    value(after,self.marks),w,total).triggers(ORDINARY)
            branch=waiting_choice(self.case.active,severe=bool(risk.triggers(SEVERE)),
                                  elapsed=i-self.wait_from,forecast=planned,forecast_works=prospective)
            self.event(branch,forecast=planned,confirmed_budget=budget,continuous_extra=needed)
            if branch!="review":
                return
            self.event("wait_ended_for_review",elapsed=i-self.wait_from)
            self.wait_from=None
        self.gate.record(i,fingerprint,prices)
        self.count["active_reviews"]+=1
        permit=SellPermit(frozenset((a,"sell") for a in h),Q(50000),i+20,reuse=self.case.reuse)
        reason,sales,improvement=preflight(h,self.marks,w,self.cash,i,self.case.fee,self.case.lots,
                                           self.case.method,permit,fraction=self.case.partial,strategic=self.strategic,
                                           claims=self.outstanding,edge=self.case.edge)
        if reason!="candidate":
            self.event("temporarily_no_candidate",reason=reason,expected_improvement=improvement)
            return
        ident=f"{self.case.id}-need-{self.count['demand_created']+1:04d}"
        self.active=Need(ident,i,causes,tuple(w.items()),permit)
        self.event("demand_created",triggers="|".join(causes),expected_improvement=improvement)
        self.post(sales,"sale")

    def passive(self,inc,settled,month):
        if self.orders or self.active or self.stopped or not self.open_ok or self.case.method=="R0":
            return
        b=self.cash.budget(self.held,self.i)
        if not b:
            return
        initial=self.i==0
        drive=month if self.case.frequency else bool(inc or settled or self.i%21==0)
        if not initial and (not drive or b<self.case.amount_wait):
            return
        if self.case.minimum_gate and not initial and all(
            b<sum(self.case.fee.amounts(self.case.lots[a],self.marks[a])) for a in self.held):
            self.count["accumulating_minimum"]+=1
            return
        self.count["passive_checks"]+=1
        q,source=self.quote()
        if self.case.fee_limit is not None:
            q=[row for row in q if fee_ratio([row])<=self.case.fee_limit]
        if not q or not self.post(q,"passive"):
            self.event("no_passive_order",planner=source,authorized=b)

    def run(self):
        for self.i,self.p in enumerate(self.points):
            p,i=self.p,self.i
            self.open_ok=p.common if self.case.calendar=="joint" else all(a in p.opens for a in self.held)
            pnl=self.rights_before_open()
            opened={a:p.opens.get(a,self.marks[a]) for a in self.held}
            pnl+=sum((h*(opened[a]-self.marks[a]) for a,h in self.held.items()),ZERO)
            before=error(self.held,opened,self.case.weights,self.cash.total,self.strategic,self.outstanding)
            trade,leg,stage=self.trade_open(opened)
            pnl+=trade
            self.filled_today=leg["buys"]+leg["sells"]
            improved=before-error(self.held,opened,self.case.weights,self.cash.total,self.strategic,self.outstanding)
            self.marks={a:p.marks[a] for a in self.held}
            pnl+=sum((h*(self.marks[a]-opened[a]) for a,h in self.held.items()),ZERO)
            if stage=="sale" and leg["sells"] and self.active:
                self.active.stage="settlement"
            settled=self.settlements()
            pre=self.total(self.marks)
            if pre-self.prior!=pnl:
                raise ArithmeticError("cash, claims or price PnL residual")
            nav=float(pre)/self.units
            risk=monitor(value(self.held,self.marks),self.case.weights,pre)
            inc=self.actual.get(i,ZERO)
            if inc:
                strategy=inc/2 if self.case.strategic_only else ZERO
                self.strategic+=strategy
                self.net+=inc
                self.cash.add(f"external-{i}",inc-strategy,"deposit",self.scope)
                self.units+=float(inc)/nav
            m=(p.day.year,p.day.month)
            w=p.day.isocalendar()[:2]
            month,week=self.month!=m,self.week!=w
            if self.open_ok:
                self.month,self.week=m,w
            self.followup(stage,leg,risk)
            self.active_request(risk,month,week)
            self.passive(inc,settled,month)
            total=self.total(self.marks)
            self.cash.validate()
            if total!=pre+inc or any(h<0 or h.denominator!=1 for h in self.held.values()):
                raise ArithmeticError("cash-flow or integer share invariant")
            l1=error(self.held,self.marks,self.case.weights,self.cash.total,self.strategic,self.outstanding)
            r=monitor(value(self.held,self.marks),self.case.weights,total)
            assets=value(self.held,self.marks)
            equity=sum((v for a,v in assets.items() if a in ("D","G")),ZERO)/total
            row=dict(date=p.day,session=i,span_sessions=int(i>0 and self.open_ok and self.rows[-1]["open_ok"]),
                     open_ok=self.open_ok,value=float(total),nav=nav,market_pnl=float(pnl),flow_in=float(inc),
                     flow_out=0.,cash_flow_net=float(self.net),historical_high=float(self.net),
                     l1=float(l1),max_gap=float(max(r.sleeve,(self.cash.total+self.outstanding)/total)),
                     equity=float(equity),equity_gap=float(r.equity_signed),internal=float(r.internal),
                     free=float(self.cash.total-self.cash.locked),eligible=float(self.cash.budget(self.held,i)),
                     locked=float(self.cash.locked),receivable=float(self.outstanding),
                     strategic=float(self.strategic),unconfirmed=0.,executed=bool(leg["buys"]+leg["sells"]),
                     orders=leg["buys"]+leg["sells"],strategic_move=0.,
                     l1_after_trade=float(error(self.held,self.marks,self.case.weights,
                                                self.cash.total-inc+(inc/2 if self.case.strategic_only else ZERO),
                                                self.strategic-(inc/2 if self.case.strategic_only else ZERO),self.outstanding)),
                     trade_l1_improvement=float(improved),minimum_extra_cash=None,
                     turnover=float((leg["buy"]+leg["sell"])/self.prior),residual=0.,
                     active_need=self.active.id if self.active else "",**{k:float(v) for k,v in leg.items()})
            for a,h in self.held.items():
                row[a+"_shares"]=str(h)
                row[a+"_mark"]=float(self.marks[a])
            row["shortfall"]=sum(1 for a,w in self.case.weights.items() if w and not self.held[a])
            self.rows.append(row)
            self.prior=total
        if self.active:
            # A right censor retains locks and source permissions in the final row.
            n=self.active
            self.demands.append(dict(id=n.id,decision=self.points[n.created].day,end=self.p.day,
                                     state="right_censored_"+n.stage,fills=n.filled,received=n.received))
        if self.orders:
            self.event("end_unfinished_order",outstanding=len(self.orders))
        return self.rows,self.actions,self.demands,self.count


def simulate(case,points,splits,events,*,actual=None,forecast=None,faults=None):
    return Ledger(case,points,splits,events,actual,forecast,faults).run()
