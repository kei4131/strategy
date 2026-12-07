"""Bounded amount scenarios and buy-first phase migration. No orders are routed."""
from itertools import product
import runpy

from fees import etf_entry, etf_threshold, BROKER, EXECUTION, fund_entry, redemption_rate
from nav import read_csv, ROOT
from policy import D, HARD, MILESTONES, SOFT, fee_reason
from project.stage6.portfolio_maintenance.b1.contract import Authority, Tool
from project.stage6.portfolio_maintenance.b1.planner import make_plan
from project.stage6.portfolio_maintenance.c3a.funding import Wallet
from project.stage6.portfolio_maintenance.state import Cash, Position, Q, State, Target

QUOTES = ROOT/"project/results_stage6/tool_selection/market_point_and_volume.csv"
ROUTE = ROOT/"06-第六阶段/6.3.4-C-R1/check_feasibility.py"
PERCENTS = (D(0),D(".025"),D(".05"),D(".10"),D(".15"),D(".20"))
FEES = (D(0),D(1),D(5))
SHOCKS = (D(".8"), D(1), D("1.2"))
ZERO = D(0)
ORDINARY = "within_synthetic_fee_contract"
SIDES = (("G",(D(".75"),D(".25"))),("V",(D(".25"),D(".75"))))
FULL = (("G",(D(1),ZERO)),("V",(ZERO,D(1))))


def bid_fee(value, minimum):
    return max(minimum, value*BROKER) + value*EXECUTION if value else ZERO


def opening(prices, budget, target, minimum, limit):
    # Bounded nominal target sleeves: each strictly paid from its leg budget.
    quantities, value, costs = [],[],[]
    for price, fraction in zip(prices,target,strict=True):
        shares,notional,commission,impact,_=etf_entry(budget*fraction,price,minimum)
        if notional and (commission+impact)/notional>limit:
            shares,notional,commission,impact=0,ZERO,ZERO,ZERO
        quantities.append(shares)
        value.append(notional)
        costs.append(commission+impact)
    cash=budget-sum(value)-sum(costs)
    resulting_equity=(budget-sum(costs))
    l1=sum(abs(v/resulting_equity-t) for v,t in zip(value,target,strict=True))+cash/resulting_equity if resulting_equity else None
    return quantities,value,costs,cash,l1


def opposite(prices,budget,start,end,minimum,cash_mode):
    shares,values,entry_costs,cash,_=start
    if not any(shares):
        return ("no_ordinary_open",0,0,None,None,None,None,None)
    sell_i=0 if values[0]>values[1] else 1
    buy_i=1-sell_i
    if end[buy_i]<=D(".5"):
        return ("opening_already_on_other_side",0,0,None,None,None,None,None)
    equity=budget-sum(entry_costs)
    # Sell only the old book's overweight leg toward the opposite frozen target.
    # No more than owned; round the sell target toward zero.
    lot=prices[sell_i]*100
    sell=int(max(ZERO,values[sell_i]-equity*end[sell_i])//lot)*100
    sell=min(sell,shares[sell_i])
    sell_nom=prices[sell_i]*sell
    if not sell:
        return ("no_sell_lot",0,0,None,None,None,None,None)
    sell_fee=bid_fee(sell_nom,minimum)
    proceeds=sell_nom-sell_fee
    buy_budget=min(cash+proceeds,max(ZERO,(equity-sell_fee)*end[buy_i]-values[buy_i]))
    buy,buy_nom,commission,impact,_=etf_entry(buy_budget,prices[buy_i],minimum)
    buy_fee=commission+impact
    turn=sell_nom+buy_nom
    aggregate=(sell_fee+buy_fee)/turn
    initial_gate=fee_reason(sell_fee,sell_nom,sell_fee+buy_fee,turn,turn)
    buy_gate=fee_reason(buy_fee,buy_nom,sell_fee+buy_fee,turn,turn) if buy else "no_followup_lot"
    cash_need=max(ZERO,buy_nom+buy_fee-cash)
    fees_gate=initial_gate if initial_gate!=ORDINARY else buy_gate
    if fees_gate!=ORDINARY:
        return (fees_gate,0,0,sell_fee,buy_fee,aggregate,None,cash_need)
    if cash_mode!="settled_in_scope" and cash_need:
        return ("settlement_or_permission_unknown" if cash_mode=="unknown" else "settlement_wait",0,0,sell_fee,buy_fee,aggregate,None,cash_need)
    after=values.copy()
    after[sell_i]-=sell_nom
    after[buy_i]+=buy_nom
    cash=cash+proceeds-buy_nom-buy_fee
    if min(after+[cash])<0:
        raise ArithmeticError("invalid switch cash or inventory")
    net=equity-sell_fee-buy_fee
    assert sum(after)+cash==net
    error=sum(abs(v/net-t) for v,t in zip(after,end,strict=True))+cash/net
    # Full means the held value changes direction; residual exposure remains measurable.
    state="two_leg_direction_changed" if after[buy_i]>after[sell_i] else "two_leg_partial_no_direction_change"
    return (state,sell,buy,sell_fee,buy_fee,aggregate,error,cash_need)


def budget_output():
    prices=quote_book()
    out=[]
    for i,nav in enumerate(MILESTONES,1):
        for fraction,minimum,factor,(version,sides) in product(PERCENTS,FEES,SHOCKS,(("75_25",SIDES),("100_0",FULL))):
            marks=(prices["159915"]*factor,prices["512890"]*factor)
            budget=nav*fraction
            lv3 = i>=6 and ZERO<fraction<=D(".05")
            lv4 = i>=7 and ZERO<fraction<=D(".15")
            for side,t in sides:
                financial=opening(marks,budget,t,minimum,D(1))
                entry=opening(marks,budget,t,minimum,SOFT)
                exception=opening(marks,budget,t,minimum,HARD)
                needed=sum(f>0 for f in t)
                ordinary=sum(x>0 for x in entry[0])
                within_hard=sum(x>0 for x in exception[0])
                end=(t[1],t[0])
                # The ordinary follow-up can use only remaining confirmed sleeve cash.
                balance=budget-sum(entry[2])
                remaining_gaps=[max(ZERO,balance*f-v) for f,v in zip(t,entry[1],strict=True)]
                main_gap=max(range(2),key=remaining_gaps.__getitem__)
                follow_qty,follow_nom,follow_c,follow_i,_=etf_entry(
                    min(entry[3],remaining_gaps[main_gap]),marks[main_gap],minimum)
                if follow_nom and (follow_c+follow_i)/follow_nom>SOFT:
                    follow_qty=0
                floor_g,floor_v=(etf_threshold(p,minimum,SOFT) for p in marks)
                global_both,bundle_floor=None,None
                if needed==2:
                    bundle_floor=floor_g+floor_v
                    global_both=budget>=bundle_floor
                for cash_mode in ("settled_in_scope","locked","unknown"):
                    switch=opposite(marks,budget,entry,end,minimum,cash_mode)
                    out.append(dict(stage=f"S{i}",nominal_NAV=nav,fraction=fraction,budget=budget,version=version,opening=side,
                                    quote_factor=factor,quote_basis="2026-12-04 raw close" if factor==1 else "counterfactual quote factor",
                                    broker_floor=minimum,l3_amount_gate=lv3,l4_amount_gate=lv4,
                                    scope_status="no_real_authority" if lv3 or lv4 else "counterfactual_or_zero",
                                    settlement=cash_mode,legs_needed=needed,legs_cash_feasible=sum(x>0 for x in financial[0]),
                                    legs_ordinary=ordinary,legs_at_most_hard=within_hard,
                                    growth_shares=entry[0][0],red_shares=entry[0][1],opening_cost=sum(entry[2]),cash_left=entry[3],
                                    gross_ordinary_floor_growth=floor_g,gross_ordinary_floor_red=floor_v,
                                    both_ticket_amount_feasible_ignoring_weight_caps=global_both,
                                    both_ticket_amount_floor=bundle_floor,
                                    ordinary_followup_qty_from_idle=follow_qty,ordinary_followup_asset=("159915","512890")[main_gap] if follow_qty else None,
                                    entry_shortfall=entry[4],switch_state=switch[0],sell_shares=switch[1],buy_shares=switch[2],
                                    projected_sell_cost=switch[3],projected_buy_cost=switch[4],cumulative_ratio=switch[5],
                                    switch_abs_error=switch[6],required_settled_sale_cash=switch[7]))
    return out


def quote_book():
    return {r["code"]:D(r["anchor"]) for r in read_csv(QUOTES) if r["end"]=="2026-12-04"}


def alternatives():
    # A-class age distribution is an explicit synthetic cohort, not actual holdings.
    feespec={"007466":(D(".012"),[[0,150],[7,50],[365,25],[730,0]]),
             "007467":(ZERO,[[0,150],[7,10],[30,0]]),
             "004744":(ZERO,[[0,150],[7,0]]),
             "001512":(D(".008"),[[0,150],[7,10],[365,5],[730,0]])}
    pairs=(("512890","007467"),("007466","512890"),("159915","004744"),
           ("004744","159915"),("511010","001512"),("001512","511010"))
    prices=quote_book()
    rows=[]
    for nav,(old,new),minimum,discount in product((1500,20000,50000),pairs,FEES,(D(1),D(".1"))):
        target=D(nav)*D(".5")
        # Holdings are actual full shares for ETF and verified economic nominal for OTC cases.
        if old in prices:
            held=int(target//(prices[old]*100))*100
            value=held*prices[old]
            sale=bid_fee(value,minimum)
            lot_fees=f"ETF={sale}"
            max_lot_exit=sale/value if value else None
        else:
            held=None
            value=target
            amounts=[value*ratio for ratio in (D(".1"),D(".3"),D(".6"))]
            cohort=[v*redemption_rate(day,feespec[old][1]) for v,day in zip(amounts,(6,90,400),strict=True)]
            sale=sum(cohort)
            lot_fees=" | ".join(f"{day}d:{cost}" for day,cost in zip((6,90,400),cohort,strict=True))
            max_lot_exit=max(fee/amount for fee,amount in zip(cohort,amounts,strict=True))
        scope="different_bond_benchmark" if "001512" in (old,new) else "similar_factor_different_clock"
        for action in ("keep_original","direct_new_cash","active_replace"):
            active=action=="active_replace"
            if active and not value:
                available=ZERO
            else:
                available=(value-sale) if active else D(nav)*D(".10") if action=="direct_new_cash" else ZERO
            if new in prices:
                _,deployed,c,i,idle=etf_entry(available,prices[new],minimum)
                buy=c+i
            else:
                deployed,buy,idle=fund_entry(new,available,D(1),feespec[new][0],discount)
            paid=sale if active else ZERO
            amount=(value if active else ZERO)+deployed
            cumulative=(paid+buy)/amount if amount else None
            max_ticket=max(v for v in (paid/value if value and active else ZERO,buy/deployed if deployed else ZERO))
            if action=="keep_original":
                state="retains_exposure_no_trade"
            elif not deployed or active and not value:
                state="tool_or_funding_gap"
            elif max_ticket>HARD or cumulative>HARD:
                state="ordinary_hard_stop"
            elif max_ticket>SOFT:
                state="exception_d7_no_permission"
            elif scope=="different_bond_benchmark":
                state="different_risk_scope_review"
            else:
                state="cash_schedule_and_authority_required"
            forecast_20=(paid+buy)/(deployed*D(".002")) if deployed and active else None
            forecast_50=(paid+buy)/(deployed*D(".005")) if deployed and active else None
            rows.append(dict(pool=nav,source_code=old,destination_code=new,plan=action,quote_date="2026-12-04",
                             hypotheses="3bp and 2bp; flat NAV; 6/90/400d cohorts; no proven account discount",
                             initial_asset_value=value,old_etf_shares=held,new_budget=available,
                             new_value_if_executed=deployed,cash_if_executed=idle,existing_exposure_retained=ZERO if active else value,
                             sale_cost=paid,max_held_lot_redemption_rate=max_lot_exit,lot_costs=lot_fees if active else None,
                             buy_cost=buy,max_single_ratio=max_ticket,cumulative_ratio=cumulative,broker_floor=minimum,
                             entry_discount=discount,risk_scope=scope,preflight=state,execution="research_preflight_only",
                             wait_required=active and old!=new,years_at_assumed_20bp=forecast_20,years_at_assumed_50bp=forecast_50,
                             net_cash_benefit_year_1_20bp=deployed*D(".002")-paid-buy if forecast_20 is not None else None,
                             net_cash_benefit_year_1_50bp=deployed*D(".005")-paid-buy if forecast_50 is not None else None,
                             verified_net_improvement=False,independent_live_authority=False))
    return rows


def stage_migrations():
    routes=runpy.run_path(str(ROUTE))["ROUTES"]
    marks=quote_book()
    assets={
        "dividend":("512890",marks["512890"]),
        "growth":("159915",marks["159915"]),
        "bond_short_policy":("007365",D(1)),
        "bond_mid_gov":("511010",marks["511010"]),
    }
    rows=[]
    for route,(before,after),minimum,funding in product(routes,((4,5),(6,7),(7,6),(3,7)),FEES,("settled_in_scope","locked","wrong_scope")):
        nav=MILESTONES[before-1]
        cash_new=Q(MILESTONES[after-1],10)
        source_id=f"{route}-S{before}-S{after}:{funding}"
        starting=routes[route][before-1]
        target=routes[route][after-1]
        held_total=Q(0)
        position=[]
        for a,(code,mark) in assets.items():
            desired=Q(nav)*starting.get(a,0)/100
            qty=desired//(Q(mark)*100)*100 if code!="007365" else desired
            position.append(Position(a,qty,mark))
            held_total+=Q(mark)*qty
        strategic_cash=Q(nav)-held_total
        wallet=Wallet()
        allowed=frozenset((a,"buy") for a in assets) if funding=="settled_in_scope" else frozenset()
        wallet.add(source_id,cash_new,"synthetic_new_money",allowed)
        eligible=wallet.budget(assets,0)
        accounting=State(tuple(position),(Cash("old_idle","old",strategic_cash),
                    Cash(source_id,"received" if funding=="settled_in_scope" else "locked",cash_new)))
        target_port=Target(tuple((a,Q(target.get(a,0),100)) for a in assets))
        tools=tuple(Tool(a,code,"fund",Q(".01"),minimum=Q(1)) if code=="007365"
                    else Tool(a,code,"ETF",Q(100),commission=Q(BROKER),price_deviation=Q(EXECUTION),
                              commission_floor=Q(minimum)) for a,(code,_) in assets.items())
        plan=make_plan(accounting,target_port,tools,Authority(eligible,True),"R2")
        before_error=make_plan(accounting,target_port,tools,Authority(Q(0),True),"R0").projection.metrics[0]
        executed=[]
        pending=[]
        realized={p.asset:Q(p.units)*Q(p.mark) for p in position}
        for ticket in plan.projection.tickets if plan.projection else ():
            selected=wallet.reserve(ticket.asset,0,ticket.cash) if ticket.cost/ticket.value<=SOFT else None
            if selected is None:
                pending.append(ticket.asset)
                continue
            if not wallet.pay(ticket.asset,0,selected,ticket.cash):
                raise ArithmeticError("reservation invalidated")
            executed.append(ticket)
            realized[ticket.asset]+=ticket.value
        fee=sum((t.cost for t in executed),Q(0))
        value=Q(nav)+cash_new-fee
        idle=strategic_cash+wallet.total
        assert sum(realized.values())+idle==value
        after_error=sum(abs(realized[a]/value-Q(target.get(a,0),100)) for a in assets)+idle/value
        rows.append(dict(route=route,from_stage=before,target_stage=after,nominal_NAV=nav,new_cash=float(cash_new),
                         source=source_id,funding=funding,minimum=minimum,b1_planner=plan.status,authorized_budget=float(eligible),
                         outcome="hypothetical_partial_open" if after_error and executed else "hypothetical_exact" if executed else "no_new_trade",
                         n_tickets=len(executed),buy=" | ".join(f"{t.code}:{float(t.value):.4f}" for t in executed),
                         sales=0,excluded_tickets="|".join(pending),fees=float(fee),idle_including_unavailable=float(idle),
                         l1_before=float(before_error),l1_after=float(after_error),leftover_overweight=" | ".join(
                             a for a in assets if realized[a]/value>Q(target.get(a,0),100)),
                         original_shared_idle_ineligible=float(strategic_cash)))
    return rows
