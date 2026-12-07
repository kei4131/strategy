"""Flow-adjusted performance and configuration diagnostics."""
from collections import defaultdict
from math import expm1, fsum, isfinite, sqrt

import numpy as np
from scipy.optimize import brentq

from .ledger import WEIGHT_EPS, close


def xirr(cashflows):
    dated = defaultdict(float)
    for day, amount in cashflows:
        if not isfinite(amount):
            return None, "nonfinite_cash_flow"
        dated[day] += amount
    items = sorted((day,amount) for day,amount in dated.items() if amount)
    if len(items) < 2:
        return None, "no_distinct_nonzero_dates"
    signs = [amount > 0 for _,amount in items]
    changes = sum(a != b for a,b in zip(signs,signs[1:]))
    if not changes:
        return None, "no_sign_change"
    if changes != 1:
        return None, "potential_multiple_roots_unresolved"
    elapsed = [(day-items[0][0]).days/365 for day,_ in items]
    amounts = np.array([amount for _,amount in items])
    magnitudes = np.log(np.abs(amounts))
    sign = np.sign(amounts)

    def scaled_npv(log_rate):
        exponents = magnitudes - log_rate*np.array(elapsed)
        return float(np.dot(sign,np.exp(exponents-max(exponents))))

    a,b = -50.,50.
    if scaled_npv(a)*scaled_npv(b) > 0:
        return None, "outside_stable_log_rate_search"
    solution = brentq(scaled_npv,a,b,xtol=1e-13)
    spread = abs(scaled_npv(solution+1e-6)-scaled_npv(solution-1e-6))
    if abs(scaled_npv(solution)) > 1e-9 or spread < 1e-10:
        return None, "unstable_root"
    rate = expm1(solution)
    if rate <= -1 or not isfinite(rate):
        return None, "unrepresentable_rate"
    return rate,"unique"


def drawdown(rows):
    episodes, trace = [],[]
    peak = valley = rows[0]
    for row in rows:
        if row["nav"] >= peak["nav"] * (1-1e-12):
            if valley is not peak:
                episodes.append(episode(peak,valley,row,False))
            peak = valley = row
        elif row["nav"] < valley["nav"]:
            valley = row
        trace.append(min(0.,row["nav"]/peak["nav"]-1))
    if valley is not peak:
        episodes.append(episode(peak,valley,rows[-1],True))
    worst = min(episodes,key=lambda x:x["mdd"]) if episodes else {}
    return trace, worst, episodes


def episode(peak,valley,end,censored):
    return dict(mdd=valley["nav"]/peak["nav"]-1,peak=peak["date"],trough=valley["date"],
                recovery=None if censored else end["date"],
                right_censored=censored,
                underwater_days=(end["date"]-peak["date"]).days,
                underwater_sessions=end["session"]-peak["session"])


def longest_deviation(rows, eps=WEIGHT_EPS):
    longest_days = longest_sessions = 0
    start = None
    for row in rows:
        if row["l1"] > eps and start is None:
            start = row
        elif row["l1"] <= eps and start is not None:
            longest_days = max(longest_days,(row["date"]-start["date"]).days)
            longest_sessions = max(longest_sessions,row["session"]-start["session"])
            start = None
    if start is not None:
        longest_days = max(longest_days,(rows[-1]["date"]-start["date"]).days)
        longest_sessions = max(longest_sessions,rows[-1]["session"]-start["session"])
    return longest_days,longest_sessions,start is not None


def summarize(rows, case):
    first, last = rows[0],rows[-1]
    dates = (last["date"]-first["date"]).days
    inflow,outflow = (fsum(x[k] for x in rows) for k in ("flow_in","flow_out"))
    gain = last["value"]-case.initial-inflow+outflow
    pnl_residual = close(gain,fsum(q["market_pnl"] for q in rows))
    twr = last["nav"]-1
    cash = [(first["date"],-case.initial),(last["date"],last["value"])]
    cash.extend((q["date"],q["flow_out"]-q["flow_in"]) for q in rows if q["flow_out"] or q["flow_in"])
    irr,irr_status = xirr(cash)
    trace,worst,episodes = drawdown(rows)
    paired = [(b["nav"]/a["nav"]-1,b) for a,b in zip(rows,rows[1:]) if b["span_sessions"] == 1]
    single = [x for x,_ in paired]
    if paired:
        worst_single, worst_row = min(paired, key=lambda q:q[0])
    else:
        worst_single,worst_row = None,{}
    past = {r["session"]:r for r in rows}
    rolls = [(r["nav"]/past[r["session"]-20]["nav"]-1,r["date"])
             for r in rows if r["session"]-20 in past]
    worst20, window_end = min(rolls) if rolls else (None,None)
    ndays, nsessions, off_end = longest_deviation(rows)
    executed = [q for q in rows if q["executed"] and (q["orders"] or q["strategic_move"])]
    realized_exact = sum(q["l1_after_trade"] <= WEIGHT_EPS for q in executed)
    cash_needed = [q["minimum_extra_cash"] for q in rows if q["minimum_extra_cash"] is not None]
    turn = fsum(q["turnover"] for q in rows)
    mean = lambda values: float(np.mean(values)) if values else None
    avg = lambda key: mean([q[key] for q in rows])
    peak_sessions = max((d["underwater_sessions"] for d in episodes), default=0)
    peak_days = max((d["underwater_days"] for d in episodes), default=0)
    end_invested = 1-(last["free"]+last["locked"]+last["receivable"])/last["value"]
    return dict(start=first["date"],end=last["date"],observed_marks=len(rows),
                initial=case.initial,initial_net=(case.initial if case.history_net is None else case.history_net),
                inflow=inflow,outflow=outflow,net_contributed=last["cash_flow_net"],
                highest_net_contributed=last["historical_high"],value=last["value"],
                investment_gain=gain,pnl_residual=pnl_residual,
                free=last["free"],strategic=last["strategic"],locked=last["locked"],
                receivable=last["receivable"],unconfirmed=last["unconfirmed"],
                twr=twr,twr_annual=((1+twr)**(365/dates)-1 if dates>=365 else None),
                mwr=irr,mwr_status=irr_status, volatility=(float(np.std(single,ddof=1))*sqrt(252)
                                                        if len(single)>1 else None),
                daily_risk_intervals=len(single),mdd=min(trace),mdd_peak=worst.get("peak"),
                mdd_trough=worst.get("trough"),mdd_recovery=worst.get("recovery"),
                mdd_right_censored=worst.get("right_censored",False),
                longest_underwater_days=peak_days,longest_underwater_sessions=peak_sessions,
                worst_single=worst_single,worst_single_day=worst_row.get("date"),
                worst_20_sessions=worst20,worst_20_end=window_end,
                l1_mean=avg("l1"),l1_end=last["l1"],l1_max=max(q["l1"] for q in rows),
                l1_p50=float(np.median([q["l1"] for q in rows])),
                l1_p90=float(np.quantile([q["l1"] for q in rows],.9)),
                max_gap_mean=avg("max_gap"),max_gap_max=max(q["max_gap"] for q in rows),
                mean_equity=avg("equity"),mean_signed_equity_gap=avg("equity_gap"),
                mean_abs_equity_gap=mean([abs(q["equity_gap"]) for q in rows]),
                longest_deviation_days=ndays,longest_deviation_sessions=nsessions,
                deviation_right_censored=off_end,
                mean_trade_improvement=mean([q["trade_l1_improvement"] for q in executed]),
                exact_restorations=realized_exact,exact_given_maintenance=(realized_exact/len(executed)
                                                                      if executed else None),
                exact_per_confirmed_inflow=(realized_exact/sum(q["flow_in"]>0 for q in rows)
                                            if inflow else None),
                min_extra_mean=mean(cash_needed),min_extra_end=last["minimum_extra_cash"],
                min_extra_defined=len(cash_needed),
                mean_free_weight=mean([q["free"]/q["value"] for q in rows]),
                mean_total_cash_weight=mean([(q["free"]+q["strategic"]+q["locked"]+q["receivable"])/q["value"]
                                             for q in rows]),
                end_allocated_ratio=end_invested,
                flow_use_ratio=(fsum(max(0.,q["buy"]-q["sell"]+q["strategic_move"]) for q in rows)/inflow
                                if inflow else None),
                maintenance_count=len(executed),flow_days=sum(q["flow_in"]>0 for q in rows),
                order_count=sum(q["orders"] for q in rows),buy_count=sum(q["buys"] for q in rows),
                sell_count=sum(q["sells"] for q in rows),
                buy=fsum(q["buy"] for q in rows),sell=fsum(q["sell"] for q in rows),
                gross_turnover=turn,max_abs_residual=max(abs(q["residual"]) for q in rows)),trace
