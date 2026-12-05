"""Regenerate the study figures solely from published result tables."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

COLORS=dict(zip("ABCDE",["#111827","#1673a3","#0e817b","#ae6925","#9a2a46"],strict=True))
MAIN=("etf_main","theory_main")
TITLES={"etf_main":"ETF shares and frozen rotation","theory_main":"Theoretical total-return indices"}

def decorate(ax,caption,ylabel,pct=True):
    ax.set_title(caption,loc="left",fontweight="bold",fontsize=12)
    ax.set_ylabel(ylabel)
    if pct:
        ax.yaxis.set_major_formatter(PercentFormatter(xmax=1))
    ax.grid(axis="y",color="#c6ccd4",alpha=.55)
    ax.set_axisbelow(True)
    ax.spines[["top","right"]].set_visible(False)

def line(ax,table,metric,labels="ABCDE"):
    for g in labels:
        t=table[table.group.eq(g)]
        ax.plot(t.date,t[metric],label=g,color=COLORS[g],linewidth=1.35 if g=="A" else 1.05)

def draw(root):
    root=Path(root)
    dest=root/"charts"
    dest.mkdir(exist_ok=True)
    daily=pd.concat([pd.read_csv(root/name,parse_dates=["date"]) for name in
        ("etf_daily.csv.gz","theory_daily.csv.gz")],ignore_index=True)
    performance=pd.read_csv(root/"performance.csv")
    periods=pd.read_csv(root/"period_performance.csv")
    rolling=pd.read_csv(root/"rolling.csv.gz",parse_dates=["end"])
    comparisons=pd.read_csv(root/"bond_fee_dividend_comparisons.csv")
    pnl=pd.read_csv(root/"module_attribution.csv")

    def save(fig,name):
        fig.savefig(dest/f"{name}.png",bbox_inches="tight",dpi=130,facecolor="white")
        plt.close(fig)

    for i,scope in enumerate(MAIN,1):
        fig,ax=plt.subplots(figsize=(10,4.0),layout="constrained")
        sample=daily[daily.scenario.eq(scope)].assign(indexed=lambda x:x.nav/100_000)
        line(ax,sample,"indexed")
        decorate(ax,TITLES[scope],"NAV / initial capital",False)
        ax.legend(ncol=5,frameon=False)
        save(fig,f"0{i}_nav_{'etf' if i==1 else 'theory'}")

    fig,axs=plt.subplots(2,1,figsize=(10,6.0),layout="constrained")
    for ax,scope in zip(axs,MAIN,strict=True):
        line(ax,daily[daily.scenario.eq(scope)],"drawdown")
        decorate(ax,TITLES[scope],"Drawdown")
    axs[0].legend(ncol=5,frameon=False)
    save(fig,"03_drawdowns")
    for i,x,unit in ((4,"volatility","Annualized volatility"),(5,"mdd","Maximum drawdown")):
        fig,axs=plt.subplots(1,2,figsize=(10,4.0),layout="constrained")
        for ax,scope in zip(axs,MAIN,strict=True):
            frame=performance[performance.scenario.eq(scope)]
            decorate(ax,TITLES[scope],"Annualized return")
            ax.xaxis.set_major_formatter(PercentFormatter(xmax=1))
            ax.set_xlabel(unit)
            for v in frame.itertuples():
                px=getattr(v,x)
                ax.scatter([px],[v.cagr],color=COLORS[v.group],s=38,zorder=3)
                ax.annotate(v.group,(px,v.cagr),xytext=(6,4),textcoords="offset points",color=COLORS[v.group])
            ax.margins(.15)
        save(fig,f"0{i}_return_vs_{x}")
    fig,axs=plt.subplots(2,1,figsize=(10,6.0),layout="constrained")
    for ax,scope in zip(axs,MAIN,strict=True):
        line(ax,daily[daily.scenario.eq(scope)],"q","BCDE")
        ax.axhline(1,color=COLORS["A"],alpha=.7,linestyle="--",linewidth=1)
        decorate(ax,TITLES[scope],"NAV relative to A",False)
    axs[0].legend(ncol=4,frameon=False)
    save(fig,"06_relative_to_A")

    fig,axs=plt.subplots(2,1,figsize=(10,6.0),layout="constrained")
    for ax,scope in zip(axs,MAIN,strict=True):
        line(ax,daily[daily.scenario.eq(scope)],"equity_weight")
        ax.axhline(.5,color="#78838d",linewidth=1,linestyle="--")
        decorate(ax,TITLES[scope],"Realized equity weight")
    axs[0].legend(ncol=5,frameon=False)
    save(fig,"07_equity_exposure")

    fig,axs=plt.subplots(2,1,figsize=(10,6.5),layout="constrained")
    for ax,scope in zip(axs,MAIN,strict=True):
        c=daily[daily.scenario.eq(scope)&daily.group.eq("C")]
        fields=("growth_weight","dividend_weight","bond_weight","cash_weight","receivable_weight")
        ax.stackplot(c.date,*[c[k] for k in fields],colors=["#1673a3","#af6935","#1d7667","#c5cbd4","#7655a6"],
                    labels=["Growth","Dividend","Bond","Cash","Receivables"],alpha=.9)
        ax.set_ylim(0,1)
        decorate(ax,TITLES[scope]+" · C","Share of NAV")
    axs[0].legend(ncol=5,frameon=False,loc="upper center",bbox_to_anchor=(.5,1.03))
    save(fig,"08_underlying_weights")

    fig,axs=plt.subplots(2,1,figsize=(11,6.4),layout="constrained")
    for ax,scope in zip(axs,MAIN,strict=True):
        frame=periods[periods.scenario.eq(scope)&periods.freq.eq("year")]
        y=frame.pivot(index="period",columns="group",values="return_total")
        ticks=np.arange(len(y))
        partial=frame.groupby("period").partial_edge.any()
        for i,g in enumerate("ABCDE"):
            ax.bar(ticks+(i-2)*.15,y[g],width=.14,color=COLORS[g],label=g)
        ax.axhline(0,color="#3d4650",linewidth=.7)
        ax.set_xticks(ticks,[str(year)+("*" if bool(partial.loc[year]) else "") for year in y.index])
        decorate(ax,TITLES[scope]+" · * partial year","Period return")
    axs[0].legend(ncol=5,frameon=False)
    save(fig,"09_yearly")

    fig,axs=plt.subplots(2,4,figsize=(13.5,5.8),layout="constrained",sharey="row")
    x=rolling[rolling.complete&rolling.method.eq("overlap_21")]
    for i,scope in enumerate(MAIN):
        for j,n in enumerate((1,3,5,7)):
            ax=axs[i,j]
            data=x[x.scenario.eq(scope)&x.years.eq(n)].rename(columns={"end":"date"})
            line(ax,data,"relative_return","BCDE")
            ax.axhline(0,linestyle="--",color="#798695",linewidth=.7)
            ax.tick_params(axis="x",labelrotation=35)
            decorate(ax,f"{'ETF' if i==0 else 'Theory'} · {n} year", "Relative return" if j==0 else "")
    axs[0,0].legend(ncol=2,frameon=False,fontsize=8)
    save(fig,"10_rolling_excess")

    fig,axs=plt.subplots(1,2,figsize=(9,4.1),layout="constrained")
    bond=comparisons[comparisons.case.eq("same_period_511520")]
    for ax,metric,title in zip(axs,("cagr","mdd"),("Annualized return","Maximum drawdown"),strict=True):
        ticks=np.arange(len(bond))
        ax.bar(ticks-.18,bond["reference_"+metric],.35,color="#125568",label="511010")
        ax.bar(ticks+.18,bond["case_"+metric],.35,color="#ad7233",label="511520")
        ax.set_xticks(ticks,bond.group)
        ax.axhline(0,color="#516172",linewidth=.7)
        decorate(ax,title,"Common 999 sessions")
    axs[0].legend(frameon=False,ncol=2)
    save(fig,"11_bond_same_period")

    fig,axs=plt.subplots(1,2,figsize=(11,4.4),layout="constrained")
    for ax,scope in zip(axs,MAIN,strict=True):
        wide=pnl[pnl.scenario.eq(scope)].pivot(index="group",columns="module",values="net_pnl_over_initial")
        xx=np.arange(len(wide))
        for offset,(model,label,color) in enumerate((("rotation","Rotation","#1673a3"),("static_red","Static dividend","#af6935"),("bond","Bond","#1d7667"))):
            ax.bar(xx+(offset-1)*.25,wide[model],.23,label=label,color=color)
        ax.axhline(0,color="#516172",linewidth=.7)
        ax.set_xticks(xx,wide.index)
        decorate(ax,TITLES[scope],"Profit / initial capital")
    axs[0].legend(frameon=False,ncol=3,fontsize=8)
    save(fig,"12_module_contributions")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("results",type=Path)
    draw(parser.parse_args().results)
