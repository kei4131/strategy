"""Metrics, flow-adjusted comparison and independent execution-journal verification."""
from decimal import Decimal, localcontext
import numpy as np
import pandas as pd
from scipy.optimize import brentq

from stage5.portfolio_base.metrics import performance
from stage5.execution_supplement.execution import relative_metrics
from stage5.portfolio_risk.stats import actual_covariance, rolling_covariance
from .ledger import MOVES
from .inputs import OWNER, ALLOCATIONS, SLOTS

ANNUAL=252
KEY_START={"economic":"2024-01-10","raw":"2024-01-10","theory":"2024-01-31"}
KEY_END="2026-05-13"

def xirr(index,flows,final):
    dates=(pd.DatetimeIndex(index)-pd.Timestamp(index[0])).days.to_numpy()/365.
    cash=np.asarray(flows,dtype=float).copy()
    cash[-1]+=final
    if final<=0 or len(dates)<2 or not np.any(cash<0):
        raise ValueError("XIRR needs terminal value and earlier negative funding")
    def equation(log_rate):
        return float(np.dot(cash,np.exp(-log_rate*dates)))
    root=brentq(equation,-25.,25.)
    return float(np.expm1(root))

def summary(result,case):
    f=result.daily
    ret=performance(f.unit_nav,capital=1.)
    trades=pd.DataFrame(result.trades)
    target=pd.DataFrame(result.targets)
    input_total=case.capital+f.flow.sum()
    flows=-f.flow.copy()
    flows.iloc[0]-=case.capital
    fees=f.fees.sum()
    gap=abs(f.equity_module-.50)
    equity= f.equity_actual
    max_error=float(f.check_error.abs().max())
    d_orders=target[target.event.eq("external")] if len(target) else target
    initial=target.loc[target.event.eq("initial")].iloc[0]
    onset=f.index[f.bond_weight.gt(0)]
    initial_nav=f.iloc[0].prior_flow_nav
    assert initial_nav==case.capital
    with_plan=f.loc[f.pending.gt(0),"pending_gap"]
    date_count=trades.date.nunique() if not trades.empty else 0
    sells=trades[trades.quantity.lt(0)] if not trades.empty else trades
    sold=float(sells.gross.sum()) if not sells.empty else 0.
    bought=float(trades.gross.sum())-sold if not trades.empty else 0.
    stats=dict(twr=f.unit_nav.iloc[-1]-1,xirr=xirr(f.index,flows,f.nav.iloc[-1]),net_contributions=input_total,
       ending_assets=f.nav.iloc[-1],net_investment_pnl=f.nav.iloc[-1]-input_total,
       fees=fees,fees_over_initial=fees/case.capital,gross=f.gross.sum(),market_gross=f.market_gross.sum(),
       buys=bought,sells=sold,orders=len(trades),sell_count=len(sells),buy_count=len(trades)-len(sells),
       fee_sells=(sells.commission+sells.slippage).sum() if not sells.empty else 0.,
       external_sell_count=int(sells.event.eq("external").sum()) if not sells.empty else 0,
       external_sell_fees=(sells.loc[sells.event.eq("external"),"commission"]+
           sells.loc[sells.event.eq("external"),"slippage"]).sum() if not sells.empty else 0.,
       external_plans=int(target.event.eq("plan").sum())+int(d_orders.get("trigger",pd.Series(dtype=str)).eq("funding_threshold").sum()),
       external_events=len(d_orders),external_trade_events=int(d_orders.get("gross",pd.Series(dtype=float)).gt(1e-8).sum()),
       external_zero_trade_events=int(d_orders.get("gross",pd.Series(dtype=float)).le(1e-8).sum()),
       external_fees=d_orders.get("fees",pd.Series(dtype=float)).sum(),
       external_pre_gap_mean=abs(d_orders.get("pre_equity",pd.Series(dtype=float))-.5).mean(),
       external_post_gap_mean=abs(d_orders.get("post_equity",pd.Series(dtype=float))-.5).mean(),
       execution_wait_mean=d_orders.get("days_waiting",pd.Series(dtype=float)).mean(),
       max_waiting_gap=with_plan.max() if len(with_plan) else np.nan,
       open_plan_at_cutoff=result.ending_plan is not None,
       external_unmet=int(d_orders.get("status",pd.Series(dtype=str)).str.contains("unmet").sum()),
       trade_days=date_count,turnover_annual=float((f.gross/(f.nav.shift(fill_value=case.capital)+f.flow)).mean()*ANNUAL/2),
       module_average=f.equity_module.mean(),module_min=f.equity_module.min(),module_max=f.equity_module.max(),
       actual_equity_average=equity.mean(),actual_equity_min=equity.min(),actual_equity_max=equity.max(),
       growth_average=f.growth_weight.mean(),growth_max=f.growth_weight.max(),bond_avg=f.bond_weight.mean(),
       cash_average=f.cash_weight.mean(),bond_first=onset.min() if len(onset) else pd.NaT,
       bond_initial=bool(f.iloc[0].bond_weight>0),bond_cash_block_count=int(target.get("debt_blocked",pd.Series(dtype=bool)).eq(True).sum()),
       average_module_abs_error=gap.mean(),initial_bond_weight=f.iloc[0].bond_weight,
       over_55=f.equity_module.gt(.55).mean(),over_60=f.equity_module.gt(.60).mean(),over_65=f.equity_module.gt(.65).mean(),
       initial_no_trade=initial.gross<=1e-8,initial_bond_shares=initial.actual_shares_bond,
       initial_goal_bond=initial.goal_bond,initial_bond_budget=case.capital*.5,
       initial_debt_cash_blocked=bool(initial.debt_blocked),
       zero_orders=int(target.get("gross",pd.Series(dtype=float)).eq(0).sum()),
       blocked_buys=target.get("blocked_buy",pd.Series(dtype=float)).sum(),
       fees_omitted=target.get("min_fee_omitted",pd.Series(dtype=float)).sum(),
       objective_error_mean=target.get("objective_error",pd.Series(dtype=float)).mean(),
       max_book_error=max_error)
    return ret|stats

def relative(f,control):
    if not f.index.equals(control.index):
        raise AssertionError("Relative paths must share the same session calendar")
    return relative_metrics(f.unit_nav.to_numpy()/control.unit_nav.to_numpy())

def risk_result(f,capital,include_rolling=True):
    prior=f.nav.shift(fill_value=capital)
    pieces=f[list(MOVES)].div(prior,axis=0)
    rolling=rolling_covariance(pieces,f["return"],[120,252]) if include_rolling else None
    return actual_covariance(pieces,f["return"]),rolling

def phase_pnl(f,case):
    start=pd.Timestamp(KEY_START[case.basis])
    end=pd.Timestamp(KEY_END)
    old=f.prior_flow_nav-f.nav.shift(fill_value=case.capital)
    new=f.nav-f.prior_flow_nav-f.flow
    if case.basis=="theory":
        return float((old+new).loc[(f.index>start)&(f.index<=end)].sum())
    within=(f.index>start)&(f.index<end)
    return float((old+new).loc[within].sum()+new.loc[start]+old.loc[end])

def funding_repair(result):
    logs=pd.DataFrame(result.cash_events)
    if logs.empty:
        return pd.DataFrame()
    x=logs.loc[logs.kind.eq("allocation")].copy()
    if x.empty:
        return x
    cols=["prior_module_weight","target_weight","proforma_module_weight"]
    x["before_gap"]=abs(x[cols[0]]-x[cols[1]])
    x["proforma_gap"]=abs(x[cols[2]]-x[cols[1]])
    e=x.groupby("date").agg(deposit=("amount","sum"),before_abs_error=("before_gap","sum"),
         after_allocation_abs_error=("proforma_gap","sum")).reset_index()
    f=result.daily
    actual=abs(f[["m_rotation","m_static","m_bond"]].to_numpy()-x.groupby("module").target_weight.first()
           .reindex(["rotation","static_red","bond"]).to_numpy()).sum(axis=1)
    e["close_abs_error"]=pd.Series(actual,index=f.index).reindex(e.date).to_numpy()
    e["allocation_repair"]=e.before_abs_error-e.after_allocation_abs_error
    return e

def independent_replay(tape,case,result):
    """Recompute representative balances and unit prices in decimal from independent share postings."""
    D=lambda a:Decimal(str(a))
    tx={}
    for row in result.trades:
        tx.setdefault(row["i"],[]).append(row)
    cash_entries={}
    for e in result.cash_events:
        if e["kind"] in {"allocation","module_transfer"}:
            cash_entries.setdefault(e["i"],[]).append(e)
    output=[]
    with localcontext() as ctx:
        ctx.prec=38
        cash=[D(case.capital)*D(w) for w in ALLOCATIONS[case.group]]
        q=[D(0)]*4
        accrued=locked=D(0)
        units=D(case.capital)
        record={}
        ledger=result.daily
        for i,date in enumerate(tape.dates):
            q=[a*D(m) for a,m in zip(q,tape.splits[i],strict=True)]
            cash[2]+=locked
            locked=D(0)
            for ident,*_ in tape.ex.get(i,()):
                accrued+=record[ident]
            opening=sum(a*D(b) for a,b in zip(q,tape.opens[i],strict=True))+sum(cash)+accrued
            flow=D(ledger.flow.iloc[i])
            units*=1+flow/opening
            for entry in cash_entries.get(i,()):
                idx=("rotation","static_red","bond").index(entry["module"])
                cash[idx]+=D(entry["amount"])
            for row in tx.get(i,()):
                j=SLOTS.index(row["slot"])
                m=OWNER[j]
                amount=D(row["quantity"])
                market=D(row["market_gross"])
                if market>0:
                    brokerage=max(D(case.minimum),market*D(case.fees.commission_rate))
                    slippage=market*D(case.fees.slippage_rate)
                else:
                    brokerage=slippage=D(0)
                cash[m]-=amount*D(row["price"])+brokerage+slippage
                q[j]+=amount
            for ident,dps,*_ in tape.record.get(i,()):
                record[ident]=q[3]*D(dps)
            for ident,*_ in tape.pay.get(i,()):
                credit=record[ident]
                accrued-=credit
                locked+=credit
            final=sum(a*D(b) for a,b in zip(q,tape.closes[i],strict=True))+sum(cash)+accrued+locked
            output.append((float(final),float(final/units),float(sum(cash)),float(accrued),float(locked)))
    v=np.array(output)
    f=result.daily
    truth=np.c_[f.nav,f.unit_nav,f[["c_rotation","c_static","c_bond"]].sum(axis=1),f.receivable,f.locked]
    np.testing.assert_allclose(v,truth,rtol=1e-11,atol=4e-7)
    return pd.DataFrame(dict(field=["nav","unit_nav","available_cash","receivable","locked"],
         max_abs_error=np.max(abs(v-truth),axis=0),n=len(output),case=case.name))
