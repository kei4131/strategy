"""Independent reserve-price algebra and buy-and-hold bookkeeping for cross-checks."""
from decimal import Decimal, localcontext
from itertools import product
import json

import numpy as np
import pandas as pd

from src.config import ROOT
from stage5.execution.history import stats
from .engine import CAPITAL

D=lambda x: Decimal(str(x))
ZERO=D(0)
ATOL=1e-7
RTOL=1e-10

def solve_post_fee(old,weight,rate,wealth):
    # On each side of a trade's zero crossing the fee is an affine function.
    for signs in product((-1,1),repeat=len(old)):
        post=(wealth+rate*sum(s*h for s,h in zip(signs,old,strict=True)))/(
                1+rate*sum(s*w for s,w in zip(signs,weight,strict=True)))
        move=[post*w-h for w,h in zip(weight,old,strict=True)]
        if all(s*m>=D("-1e-40") for s,m in zip(signs,move,strict=True)):
            return post,move
    raise AssertionError("No valid fee branch")

def reserve_rotation(prices,orders,capital,fee):
    orders=orders.set_index("date")
    shares=[ZERO,ZERO]
    cash=D(capital)
    enter=False
    rows=[]
    with localcontext() as ctx:
        ctx.prec=50
        for row in prices.itertuples():
            prices_o=list(map(D,(row.growth_open,row.dividend_open)))
            fee_paid=ZERO
            if row.date in orders.index:
                o=orders.loc[row.date]
                if not row.tradable or o.signal_date>=row.date:
                    raise AssertionError("Independent verification rejected a trade")
                holdings=[s*p for s,p in zip(shares,prices_o,strict=True)]
                weights=list(map(D,(o.target_growth,o.target_dividend)))
                post,changes=solve_post_fee(holdings,weights,D(fee),sum(holdings)+cash)
                fee_paid=sum(abs(x) for x in changes)*D(fee)
                shares=[post*w/p for w,p in zip(weights,prices_o,strict=True)]
                cash=post*(1-sum(weights))
                enter=True
            growth=shares[0]*D(row.growth_close)
            dividend=shares[1]*D(row.dividend_close)
            rows.append((row.date,float(growth+dividend+cash),float(growth),float(dividend),
                         float(cash) if not enter else 0.,float(cash) if enter else 0.,float(fee_paid)))
    return pd.DataFrame(rows,columns=["date","nav","growth","dividend","waiting","ordinary","cost"]).set_index("date")

def event_holding(quote,asset,events,splits,entry,capital,cost):
    """Closed-form holdings and cumulative event state, with no reuse of production account functions."""
    shares=(capital/(1+cost))/quote.at[entry,"raw_open"]
    initial_fee=capital-shares*quote.at[entry,"raw_open"]
    factor=pd.Series({d:v for d,v in splits.items()},dtype=float).reindex(quote.index,fill_value=1.)
    factor.loc[factor.index<entry]=1.
    qty=shares*factor.cumprod()
    qty.loc[qty.index<entry]=0.
    path=pd.DataFrame(index=quote.index)
    path["shares"]=qty
    path["security"]=qty*quote.valuation
    path["ordinary"]=np.where(quote.index<entry,capital,0.)
    path["receivable"]=path["locked"]=0.
    for event,*_ in events:
        record,ex,pay=map(pd.Timestamp,(event.record_date,event.ex_date,event.pay_date))
        if record<entry:
            continue
        value=qty.at[record]*float(event.per_old_share)
        path.loc[(path.index>=ex)&(path.index<pay),"receivable"]+=value
        path.loc[path.index==pay,"locked"]+=value
        path.loc[path.index>pay,"ordinary"]+=value
    path["nav"]=path[["security","ordinary","locked","receivable"]].sum(axis=1)
    path["cost"]=np.where(path.index==entry,initial_fee,0.)
    return path

def check_rows(label,left,right,columns):
    rows=[]
    assert left.index.equals(right.index),label
    for check,a,b in columns:
        x,y=left[a].to_numpy(float),right[b].to_numpy(float)
        gap=float(np.max(np.abs(x-y)))
        passed=bool(np.allclose(x,y,rtol=RTOL,atol=ATOL))
        rows.append(dict(scope=label,test=check,observations=len(x),max_abs_difference=gap,passed=passed,
                         atol=ATOL,rtol=RTOL))
        if not passed:
            raise AssertionError(f"{label}/{check}: {gap}")
    return rows

def frozen_recheck(independent,rotating,trades):
    expected=(ROOT/"results_stage4/frozen_rotation_75_daily.csv")
    saved=pd.read_csv(expected,index_col="date",parse_dates=["date"])
    # Saved weight columns are independent of the newly computed one-sleeve accounting.
    for asset in ("growth","dividend","cash"):
        saved[asset]=saved.nav*saved[asset+"_weight"]
    independent=independent.assign(cash=independent.ordinary+independent.waiting)
    measured=rotating.daily.assign(cost=lambda x:x.commission+x.slippage,cash=lambda x:x.ordinary+x.waiting)
    cols=[(k,k,k) for k in ("nav","growth","dividend","cash","cost")]
    facts=check_rows("stage4_archived_vs_decimal_100k",independent,saved,cols)
    facts+=check_rows("main_rotation_vs_decimal_100k",measured,independent,cols)
    assert sorted(trades.date.unique())==pd.read_csv(ROOT/"results_stage4/frozen_rotation_75_trades.csv",
                                                    parse_dates=["date"]).date.tolist()
    result=stats(independent.nav.to_numpy())
    original=json.loads((ROOT/"results_stage5/execution/frozen_validation.json").read_text("utf-8"))
    original=original["results"]["rotation_75"]
    values={"cagr":result["cagr"],"mdd":result["mdd"],"ending_nav":independent.nav.iloc[-1],
            "execution_days":trades.date.nunique(),"legs":len(trades)}
    for name,value in values.items():
        diff=abs(value-original[name])
        passed=bool(np.isclose(value,original[name],atol=ATOL,rtol=RTOL))
        assert passed,name
        facts.append(dict(scope="stage5_3_frozen_validation",test=name,observations=1,
                          independent_value=value,reference_value=original[name],max_abs_difference=diff,
                          atol=ATOL,rtol=RTOL,passed=passed))
    return facts
