"""Render figures from published 5.4.3 numerical tables."""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

SCOPES=("etf_main","theory_main")
TITLES={"etf_main":"ETF ledger","theory_main":"Theoretical indices"}
COLORS={"growth":"#254f87","dividend":"#b27735","bond":"#0e796b","cost":"#9d3049","cash":"#91a0ad",
        "corporate_bond":"#61a991","corporate_equity":"#684d8a","residual":"#424d5a"}
GROUPS=dict(zip("ABCDE",["#252e40","#1673a3","#0e817b","#ae6925","#9a2a46"],strict=True))
ASSETS=("growth","dividend","bond")
LABELS=["Growth","Dividend","Bond"]
CONDS=("growth_down","dividend_down","both_down","equal_worst_10pct","equal_drawdown_10pct")
COND_LABELS=["Growth down","Dividend down","Both down","Worst 10%","Drawdown ≥ 10%"]

def prep(ax,label,unit=None):
    ax.set_title(label,loc="left",fontsize=11,fontweight="bold")
    ax.spines[["right","top"]].set_visible(False)
    ax.grid(axis="y",color="#aebcca",alpha=.45)
    ax.set_axisbelow(True)
    if unit:
        ax.set_ylabel(unit)

def render(folder):
    folder=Path(folder)
    out=folder/"charts"
    out.mkdir(exist_ok=True)
    def read(name,**kw):
        suffix=".csv.gz" if (folder/(name+".csv.gz")).exists() else ".csv"
        return pd.read_csv(folder/(name+suffix),**kw)
    def save(fig,name):
        fig.savefig(out/(name+".png"),dpi=140,bbox_inches="tight",facecolor="white")
        plt.close(fig)
    correlation=read("correlation_summary")
    rolling=read("correlation_rolling",parse_dates=["date"])
    fig,axs=plt.subplots(2,2,figsize=(9.5,7),layout="constrained")
    for i,scope in enumerate(SCOPES):
        t=correlation.query("scope==@scope and kind=='strict' and period=='full'")
        for j,method in enumerate(("pearson","spearman")):
            matrix=pd.DataFrame(np.eye(3),index=ASSETS,columns=ASSETS)
            for a in t.itertuples():
                matrix.at[a.left,a.right]=matrix.at[a.right,a.left]=getattr(a,method)
            ax=axs[i,j]
            im=ax.imshow(matrix.to_numpy(),cmap="RdBu_r",vmin=-1,vmax=1)
            ax.set_xticks(range(3),LABELS)
            ax.set_yticks(range(3),LABELS)
            for y in range(3):
                for x in range(3):
                    v=matrix.iloc[y,x]
                    ax.text(x,y,f"{v:+.2f}",ha="center",va="center",
                            color="white" if abs(v)>.55 else "#222934")
            ax.set_title(TITLES[scope]+" · "+method.title(),loc="left")
    fig.colorbar(im,ax=list(axs.ravel()),label="Correlation",shrink=.79)
    save(fig,"01_asset_correlations")
    fig,axs=plt.subplots(2,2,figsize=(12,6.1),layout="constrained",sharey=True)
    for i,scope in enumerate(SCOPES):
        for j,asset in enumerate(ASSETS[:2]):
            ax=axs[i,j]
            for window,style in zip((60,120,252),(":", "--","-"),strict=True):
                t=rolling.query("scope==@scope and kind=='strict' and left==@asset and right=='bond' and window==@window")
                ax.plot(t.date,t.pearson,linestyle=style,label=f"{window} sessions",linewidth=1.1,color=COLORS[asset])
            ax.axhline(0,color="#293645",linewidth=.8)
            prep(ax,TITLES[scope]+" · "+asset.title()+"/Bond","Pearson")
    axs[0,0].legend(ncol=3,frameon=False,fontsize=8)
    save(fig,"02_rolling_equity_bond")
    actual=read("actual_risk")
    exposure=read("exposure_waiting")
    fig,axs=plt.subplots(2,3,figsize=(12,6),layout="constrained",sharey="row")
    for i,scope in enumerate(SCOPES):
        x=exposure.query("scope==@scope and slice=='full'").set_index("group")
        y=actual.query("scope==@scope and slice=='full' and level=='bottom_economic'")
        for j,asset in enumerate(ASSETS):
            ax=axs[i,j]
            r=y[y.component.eq(asset)].set_index("group").relative.reindex(list("ABCDE"))
            q=x["mean_"+asset+"_weight"].reindex(list("ABCDE"))
            k=np.arange(5)
            ax.bar(k-.18,q,.34,color="#a6b3c3",label="Mean capital weight")
            ax.bar(k+.18,r,.34,color=COLORS[asset],label="Variance share")
            ax.set_xticks(k,list("ABCDE"))
            ax.axhline(0,color="#28313e",linewidth=.75)
            ax.yaxis.set_major_formatter(PercentFormatter(xmax=1))
            prep(ax,TITLES[scope]+" · "+asset.title())
    axs[0,0].legend(frameon=False,fontsize=8)
    save(fig,"03_capital_and_risk_weights")
    risk=read("risk_rolling",parse_dates=["date"])
    fig,axs=plt.subplots(2,2,figsize=(12,6),layout="constrained")
    for i,scope in enumerate(SCOPES):
        for j,group in enumerate(("C","E")):
            ax=axs[i,j]
            d=risk.query("scope==@scope and group==@group and level=='bottom_economic' and unit=='relative' and window==120")
            for asset in ASSETS:
                ax.plot(d.date,d[asset],label=asset.title(),color=COLORS[asset],linewidth=1.1)
            ax.axhline(0,color="#323d49",linewidth=.7)
            ax.yaxis.set_major_formatter(PercentFormatter(xmax=1))
            prep(ax,TITLES[scope]+" · Group "+group,"Variance share")
    axs[0,0].legend(ncol=3,frameon=False,fontsize=8)
    save(fig,"04_rolling_actual_risk")
    cond=read("conditional_returns")
    fig,axs=plt.subplots(2,2,figsize=(12,6.4),layout="constrained")
    for i,scope in enumerate(SCOPES):
        x=cond.query("scope==@scope and group=='C'").set_index("condition").loc[list(CONDS)]
        k=np.arange(len(x))
        ax=axs[i,0]
        ax.bar(k,x.positive_bond,color=COLORS["bond"])
        ax.axhline(.5,color="#454f58",linestyle="--",linewidth=.8)
        ax.set_ylim(0,1)
        ax.set_xticks(k,COND_LABELS,rotation=12)
        ax.yaxis.set_major_formatter(PercentFormatter(xmax=1))
        prep(ax,TITLES[scope]+" · positive bond days","Share of days")
        ax=axs[i,1]
        ax.bar(k-.18,x.avg_bond*1e4,.35,color="#708a9e",label="Bond asset return")
        ax.bar(k+.18,x.mean_bond_pnl_share*1e4,.35,color=COLORS["bond"],label="Bond module portfolio contribution")
        ax.axhline(0,color="#454f58",linewidth=.8)
        ax.set_xticks(k,COND_LABELS,rotation=12)
        prep(ax,TITLES[scope]+" · daily mean","Basis points")
    axs[0,1].legend(frameon=False,fontsize=8)
    save(fig,"05_bond_on_equity_down_days")

    dd=read("drawdown_pnl")
    fig,axs=plt.subplots(1,2,figsize=(12,4.6),layout="constrained")
    for i,scope in enumerate(SCOPES):
        d=dd.query("scope==@scope").pivot(index="group",columns="component",values="peak_to_trough_share")
        ax=axs[i]
        p=np.zeros(len(d))
        n=np.zeros(len(d))
        for asset in [*ASSETS,"corporate_bond","cost"]:
            v=d[asset].to_numpy()
            orig=np.where(v<0,n,p)
            ax.bar(d.index,v,bottom=orig,label=asset.replace("_"," ").title(),color=COLORS[asset])
            p+=np.clip(v,0,None)
            n+=np.clip(v,None,0)
        ax.scatter(d.index,d.sum(axis=1),marker="D",s=25,color="#1f2530",label="Net drawdown",zorder=3)
        ax.yaxis.set_major_formatter(PercentFormatter(xmax=1))
        prep(ax,TITLES[scope],"P&L / peak NAV")
    axs[0].legend(frameon=False,ncol=2,fontsize=8)
    save(fig,"06_drawdown_attribution")

    eq=read("equal_risk")
    fig,axs=plt.subplots(2,2,figsize=(11,6.1),layout="constrained")
    methods=("expost_A","causal_120_cap")
    descriptions=("Ex post to A volatility","Lagged 120 sessions, no leverage")
    for i,scope in enumerate(SCOPES):
        for j,method in enumerate(methods):
            t=eq.query("scope==@scope and diagnostic==@method").set_index("group")
            base=t.at["A","cagr"]
            ax=axs[i,j]
            ax.bar(t.index,t.cagr-base,color=list(GROUPS.values()))
            ax.axhline(0,color="#293847",linewidth=.8)
            ax.yaxis.set_major_formatter(PercentFormatter(xmax=1))
            prep(ax,TITLES[scope]+" · "+descriptions[j],"CAGR difference vs A")
    save(fig,"07_equal_risk_diagnostics")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    render(p.parse_args().folder)
