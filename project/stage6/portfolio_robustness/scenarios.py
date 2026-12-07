"""Preregistered artificial one-shot shocks and descriptive historical regimes."""
import numpy as np
import pandas as pd

from . import protocol as p
from .statistics import signed_risk, rolling_positions


def shock(weights, equity, bond, gold):
    w=pd.Series(weights,dtype=float)
    if w.lt(0).any() or abs(w.sum()-1)>1e-10:
        raise ValueError("Invalid exposure in shock case")
    changes={"D":equity,"G":equity,"W":equity,"B":bond,"A":gold,"C":0.}
    return float(w.dot(pd.Series(changes).reindex(w.index)))


def duration_loss(duration, yield_change_bps):
    return -duration*yield_change_bps/10_000


def pressures(cases,weights):
    rows=[]
    for q in (1,2):
        for role in ("EQ100","C50","B50"):
            id_=f"Q{q}_{role}_M1"
            case=cases[id_]
            snapshots=[("target",weights[id_])]
            for year in (2020,2023):
                i=case.dates.searchsorted(pd.Timestamp(year,12,31),side="right")-1
                snapshots.append((str(case.dates[i].date()),(case.values.iloc[i]/case.nav[i]).to_dict()))
            for snap,w in snapshots:
                for k,h in p.BOND_SHOCKS.items():
                    rows.append(dict(scenario=k,id=id_,weights_at=snap,equity_shock=h[0],bond_shock=h[1],
                                     gold_shock=h[2],bond_weight=w.get("B",0.),gold_weight=0.,return_shock=shock(w,*h)))
    for g in ("GQ1","GQ2"):
        names={f"gold_label_{g}_{which}_M1" for which in ["BASE",*(f"{sub}10_{asset}" for sub in "BEP"
                                                                 for asset in ("AU","C"))]}
        for id_ in sorted(names):
            w=weights[id_]
            for k,h in p.GOLD_SHOCKS.items():
                rows.append(dict(scenario=k,id=id_,weights_at="target",equity_shock=h[0],bond_shock=h[1],
                                 gold_shock=h[2],bond_weight=w.get("B",0.),gold_weight=w.get("A",0.),
                                 return_shock=shock(w,*h)))
    frame=pd.DataFrame(rows)
    base=lambda key: key.split("_")[0]+"_C50_M1" if key.startswith("Q") else "_".join(key.split("_")[:3])+"_BASE_M1"
    ref=frame.assign(comparator=frame.id.map(base)).merge(
        frame[["scenario","id","weights_at","return_shock"]].rename(columns={"id":"comparator",
            "return_shock":"comparator_shock"}),on=["scenario","comparator","weights_at"],how="left",validate="many_to_one")
    # Drift dates align by construction in these dense domestic comparison cases.
    if ref.comparator_shock.isna().any():
        raise ValueError("Missing applicable pressure control")
    ref["delta_vs_comparator"]=ref.return_shock-ref.comparator_shock
    ref["matched_cash_control"]=ref.id.where(ref.id.str.contains("_AU_")).str.replace("_AU_","_C_")
    ref=ref.merge(frame[["scenario","id","weights_at","return_shock"]].rename(columns={
        "id":"matched_cash_control","return_shock":"matched_cash_shock"}),
        on=["scenario","matched_cash_control","weights_at"],how="left",validate="many_to_one")
    ref["delta_vs_matched_cash"]=ref.return_shock-ref.matched_cash_shock
    return ref


def rates_regimes(source, panel):
    rates=source.tracked("project/results_stage6/cash_bond/raw/chinabond_gov_yield_2018_2026.csv",
                         parse_dates=["date"]).set_index("date").gov_5y_pct
    if rates.index.has_duplicates or not rates.index.is_monotonic_increasing:
        raise ValueError("Invalid rate observations")
    r=rates.reindex(panel.index)
    move=(r-r.shift(63))*100
    return move


def historic_states(source,cases):
    panel=source.source.panel()
    fixes=panel.pct_change()
    rates=rates_regimes(source,panel)
    rows=[]
    examples=[]
    for q in (1,2):
        s=cases[f"Q{q}_EQ100_M1"]
        b=cases[f"Q{q}_B50_M1"]
        c=cases[f"Q{q}_C50_M1"]
        e=pd.Series(s.returns,index=s.dates)
        bret=fixes.B
        dd=pd.Series(s.nav/np.maximum.accumulate(s.nav)-1,index=s.dates)
        states={"equity_up":e.gt(0),"equity_down":e.lt(0),"bond_up":bret.gt(0),"bond_down":bret.lt(0),
                "both_down":e.lt(0)&bret.lt(0),"equity_drawdown_10":dd.le(p.EQUITY_DRAWDOWN),
                "5y_up_20bp_63":rates.ge(p.RATES_THRESHOLD_BPS),"5y_down_20bp_63":rates.le(-p.RATES_THRESHOLD_BPS)}
        for name,mask in states.items():
            pos=np.flatnonzero((mask & bret.notna()).to_numpy() & b.risk)
            part=b.pnl.to_numpy()[pos]/b.previous[pos,None]
            vc=signed_risk(b.returns[pos],part)
            corr=e.iloc[pos].corr(bret.iloc[pos]) if len(pos)>1 else np.nan
            rows.append(dict(q=q,state=name,n=len(pos),coverage_first=panel.index[1],coverage_last=panel.index[-1],
                valid_rate_move=int(rates.notna().sum()),equity_mean=e.iloc[pos].mean(),
                bond_mean=bret.iloc[pos].mean(),corr=corr,
                both_down_fraction=(e.iloc[pos].lt(0)&bret.iloc[pos].lt(0)).mean(),
                bond_vs_cash_mean=float(np.mean(b.returns[pos]-c.returns[pos])) if len(pos) else np.nan,
                bond_risk_share=vc[b.pnl.columns.get_loc("B")],mean_bond_weight=float(
                    (b.values.B.iloc[pos]/b.nav[pos]).mean())))
        both=states["both_down"]
        for date in (e[both]+bret[both]).nsmallest(3).index:
            i=s.dates.get_loc(date)
            examples.append(dict(q=q,date=date,equity=e[date],bond=bret[date],cash_portfolio=c.returns[i],
                                 bond_portfolio=b.returns[i],selection="lowest sum of equity and bond on joint down days"))
    return rows,examples


def correlations(source,cases):
    z=source.source.panel().pct_change()
    e=pd.Series(cases["Q2_EQ100_M1"].nav,index=z.index)
    stress=(e/e.cummax()-1).le(p.EQUITY_DRAWDOWN)
    pairs=(("D","G"),("D","W"),("G","W"),("D","B"),("G","B"),("W","B"))
    rows=[]
    eligible=z[["B","G","D","W"]].notna().all(axis=1)
    for n in p.CORR_WINDOWS:
        for lo,hi in rolling_positions(eligible,n):
            x=z.iloc[lo:hi+1]
            pressured=x.loc[stress.reindex(x.index)]
            for a,b in pairs:
                rows.append(dict(asset_a=a,asset_b=b,window=n,start=z.index[lo-1],end=z.index[hi],
                    correlation=x[a].corr(x[b]),relative_vol=x[a].std()/x[b].std(),
                    stress_n=len(pressured),stress_correlation=pressured[a].corr(pressured[b])
                    if len(pressured)>=10 else np.nan))
    return pd.DataFrame(rows)
