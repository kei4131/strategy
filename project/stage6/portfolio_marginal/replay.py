"""Reuse the original ETF ledger and add paired static sleeves on the same clock."""
import numpy as np
import pandas as pd

from stage5.portfolio_base.engine import COST, VALUES, Sleeve, static_shares, multiply
from stage5.portfolio_base.inputs import equity_splits, bond_actions

from .data import PB, ROOT, FROZEN, digest
from .engine import require_weights
from .protocol import CAPITAL, ETF_COMMON, ETF_START, CUTOFF, REPLAY_IDS, REUSED

ASSET_COLS={"159915":"G","512890":"D","511010":"B"}


def read_base(d):
    names=("etf_daily.csv.gz","module_ledger.csv.gz","trades_and_costs.csv",
           "corporate_action_journal.csv","calendar_and_marks.csv.gz")
    return [d.tracked(PB+name,parse_dates=["date"],dtype={"asset":str}).query("scenario == 'etf_main'")
            for name in names]


def reused_sleeve(ledger,trades,actions,group,module,weight):
    f=ledger.query("group == @group and module == @module").set_index("date")
    t=trades.query("group == @group and module == @module")
    a=actions.query("group == @group and module == @module")
    return multiply(Sleeve(f,t,a),1/weight)


def static_from_archived(marks, asset, reason, start, events=()):
    path=marks.loc[start:].filter(regex=f"^{reason}_").copy()
    path.columns=path.columns.str.removeprefix(reason+"_")
    s=static_shares(path,asset,events,equity_splits(asset) if asset!="511010" else {},start=start)
    if asset=="159915":
        # The inherited helper places non-red instruments in the bond column.
        s.daily["growth"]=s.daily.bond
        s.daily["bond"]=0.
    return s


def trade_day(trades, dates):
    if trades.empty:
        return pd.DataFrame(0.,index=dates,columns=["G","D","B","commission","slippage","gross","count"])
    t=trades.copy()
    t["security"]=t.asset.map(ASSET_COLS)
    if t.security.isna().any():
        raise ValueError("Unknown instrument on frozen ETF ledger")
    t["signed"]=t.quantity*t.unit_price
    s=t.pivot_table(index="date",columns="security",values="signed",aggfunc="sum",fill_value=0)
    costs=t.groupby("date").agg(commission=("commission","sum"),slippage=("slippage","sum"),
                               gross=("notional","sum"),count=("notional","size"))
    return s.join(costs).reindex(index=dates,columns=["G","D","B","commission","slippage","gross","count"]).fillna(0.)


def combine(sleeves,weights):
    require_weights(weights)
    used=[multiply(s,w) for s,w in zip(sleeves,weights,strict=True) if w>0]
    axis=used[0].daily.index
    if any(not s.daily.index.equals(axis) for s in used):
        raise ValueError("Inconsistent ledger axes")
    total=sum((s.daily[["nav",*VALUES,*COST]] for s in used))
    trades=pd.concat([s.trades for s in used if not s.trades.empty],ignore_index=True)
    events=[s.events for s in used if not s.events.empty]
    actions=pd.concat(events,ignore_index=True) if events else pd.DataFrame()
    t=trade_day(trades,axis)
    for k in COST:
        np.testing.assert_allclose(t[k],total[k],atol=1e-8,rtol=0)
    values=total[["growth","dividend","bond"]].rename(columns={"growth":"G","dividend":"D","bond":"B"}).copy()
    values["C"]=total[["waiting","ordinary","locked","receivable"]].sum(axis=1)-total.liabilities
    market_pnl=values[["G","D","B"]].diff().fillna(values[["G","D","B"]])-t[["G","D","B"]]
    if not actions.empty:
        accrued=actions.loc[actions.stage.eq("receivable")]
        for a,col in ASSET_COLS.items():
            amounts=accrued.loc[accrued.asset.eq(a)].groupby("date").cash_value.sum()
            market_pnl[col]+=amounts.reindex(axis,fill_value=0)
    market_pnl["fees"]=-t.commission-t.slippage
    change=total.nav.diff().fillna(total.nav.iloc[0]-CAPITAL)
    market_pnl["C"]=change-market_pnl.sum(axis=1)
    np.testing.assert_allclose(market_pnl.C,0,atol=1e-7,rtol=0)
    book=pd.DataFrame(dict(nav=total.nav,turnover=t.gross/total.nav.shift(fill_value=CAPITAL),
                           trade_count=t["count"],commission=t.commission,slippage=t.slippage))
    return book,values,market_pnl,trades,actions,total


def replay(d):
    original,ledger,trades,actions,marks=read_base(d)
    marks=marks.set_index("date")
    if str(marks.index[0].date())!=ETF_START or str(marks.index[-1].date())!=CUTOFF:
        raise ValueError("Original ETF span differs")
    for path in (FROZEN+"etf_159915_actions.csv",FROZEN+"etf_512890_actions.csv",
                 "project/results_stage5/portfolio_data/cash_action_checks.csv",
                 "project/results_stage5/portfolio_contract/notice_recheck.csv"):
        d.hashes[path]=digest(ROOT/path)
    for k in ("511010","511520"):
        name=f"project/results_stage5/portfolio_data/market/{k}_cash_actions.csv"
        d.hashes[name]=digest(ROOT/name)
    rotation=reused_sleeve(ledger,trades,actions,"C","rotation",.25)
    red=reused_sleeve(ledger,trades,actions,"A","static_red",.5)
    bond=reused_sleeve(ledger,trades,actions,"A","bond",.5)
    growth=static_from_archived(marks,"159915","growth",ETF_START)
    sleeves=(rotation,red,growth,bond)
    checks=[]
    saved={}
    mapping={}
    for id_,w in REPLAY_IDS.items():
        if w not in saved:
            saved[w]=(id_,combine(sleeves,w))
        use, result=saved[w]
        mapping[id_]=use
        if id_ in REUSED:
            ref=original.loc[original.group.eq(REUSED[id_])].set_index("date")
            assert result[5].index.equals(ref.index)
            columns=["nav",*VALUES,*COST]
            max_diff=(result[5][columns]-ref[columns]).abs().max().max()
            if max_diff>1e-7:
                raise ValueError(f"Frozen sleeve reuse failed for {id_}: {max_diff}")
            checks.append(dict(check="5.4.2:"+REUSED[id_],max_abs_error=max_diff))
    common={}
    for i,(k,asset,reason) in enumerate([("D","512890","dividend"),("G","159915","growth"),("B","511010","bond")]):
        s=static_from_archived(marks,asset,reason,ETF_COMMON,
                               bond_actions()["511010"] if asset=="511010" else ())
        common[k]=combine((s,),(1.,))
    return saved,mapping,checks,common,rotation
