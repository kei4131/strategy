"""Recreate the stage 5.4.4 charts exclusively from saved results."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
from .run import daily_decode

PALETTE=["#16243f","#2f72a4","#13786f","#b47b2d","#a83b56","#745887"]
def clean(ax,title,unit=None,pct=False):
    ax.set_title(title,loc="left",fontweight="bold",fontsize=11)
    if unit:
        ax.set_ylabel(unit)
    if pct:
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y",color="#bcc6d1",alpha=.5)
    ax.set_axisbelow(True)

def generate(folder):
    folder=Path(folder)
    output=folder/"charts"
    output.mkdir(exist_ok=True)
    cases=pd.read_csv(folder/"cases.csv")
    pools=pd.read_csv(folder/"risk_contribution.csv")
    flows=pd.read_csv(folder/"funding_vs_control.csv")
    threshold=pd.read_csv(folder/"bond_one_lot.csv")
    def save(fig,root):
        fig.savefig(output/(root+".png"),dpi=135,bbox_inches="tight",facecolor="white")
        plt.close(fig)
    def layers(plots):
        for i,basis in enumerate(("economic","theory")):
            valid=cases.query("family=='ideal' and group=='C' and basis==@basis and mode in ['none','full']")
            cache={row.rule:daily_decode(folder/(row.bucket+".npz"),row.case_id) for row in valid.itertuples()}
            plots(i,basis,cache)
    fig,axs=plt.subplots(2,2,figsize=(12,7),layout="constrained")
    def draw_nav(i,basis,items):
        for j,(k,curve) in enumerate(items.items()):
            a=curve.unit_nav
            axs[i,0].plot(a.index,a,label=k,color=PALETTE[j],linewidth=1.1)
            axs[i,1].plot(a.index,a/a.cummax().clip(lower=1)-1,label=k,color=PALETTE[j],linewidth=.95)
        lab="ETF ledger" if basis=="economic" else "Theoretical indices"
        clean(axs[i,0],lab+" · C","Unit NAV")
        clean(axs[i,1],lab+" · C","Drawdown",True)
    layers(draw_nav)
    axs[0,0].legend(frameon=False,ncol=6,fontsize=8)
    save(fig,"01_nav_drawdowns")

    fig,axs=plt.subplots(2,2,figsize=(12,6.5),layout="constrained")
    for i,g in enumerate(("C","E")):
        for j,k in enumerate(("equity_module","equity_actual")):
            ax=axs[i,j]
            for n,rule in enumerate(("R0","R3","R4")):
                case=cases.query("family=='ideal' and basis=='economic' and group==@g and rule==@rule and mode in ['none','full']").iloc[0]
                f=daily_decode(folder/(case.bucket+".npz"),case.case_id)
                ax.plot(f.index,f[k],label=rule,color=PALETTE[n],linewidth=1.)
            ax.axhline(.50,linewidth=.8,linestyle="--",color="#525d65")
            clean(ax,"Group "+g+" · "+("equity module" if j==0 else "equity securities"),"Portfolio share",True)
    axs[0,0].legend(frameon=False,ncol=3)
    save(fig,"02_exposure_control")

    fig,axs=plt.subplots(1,2,figsize=(11,4.6),layout="constrained",sharey=True)
    for i,g in enumerate(("C","E")):
        q=cases.query("family=='ideal' and basis=='economic' and group==@g and mode in ['none','full']")
        r=pools[pools.case.isin(q.case_id)].merge(q[["case_id","rule"]],left_on="case",right_on="case_id")
        x=r.pivot(index="rule",columns="component",values="relative")
        for j,key in enumerate(("growth","dividend","bond","dividend_income","cost")):
            loc=np.arange(len(x))+(j-2)*.15
            axs[i].bar(loc,x[key],width=.14,label=key.replace("_"," ").title(),color=PALETTE[j])
        axs[i].set_xticks(np.arange(len(x)),x.index)
        axs[i].axhline(0,color="#3d4c55",linewidth=.7)
        clean(axs[i],"ETF · Group "+g,"Share of variance",True)
    axs[0].legend(frameon=False,fontsize=8,ncol=2)
    save(fig,"03_realized_risk")

    fig,axs=plt.subplots(1,2,figsize=(11,4.6),layout="constrained")
    for j,method in enumerate(("down","min_error")):
        ax=axs[j]
        for idx,mode in enumerate(("R0","R3","R4")):
            c=cases.query("family=='integer' and group=='C' and minimum==5 and rounding==@method and rule==@mode").sort_values("capital")
            ax.plot(c.capital,c.actual_equity_average,marker="o",label=mode,color=PALETTE[idx])
        ax.set_xscale("log")
        ax.axhline(.50,color="#3d4c55",linestyle=":",linewidth=.8)
        ax.set_xlabel("Initial capital · RMB")
        clean(ax,"C · "+("round down" if j==0 else "local joint minimum"),"Mean equity exposure",True)
    axs[0].legend(frameon=False,ncol=3)
    save(fig,"04_capital_and_feasibility")

    fig,axs=plt.subplots(1,2,figsize=(11,4.6),layout="constrained")
    for i,rule in enumerate(("R0","R4")):
        ax=axs[i]
        for j,fee in enumerate((0,1,5)):
            d=cases.query("family=='integer' and group=='C' and rule==@rule and minimum==@fee and rounding=='min_error'").sort_values("capital")
            ax.plot(d.capital,d.fees_over_initial,marker="o",color=PALETTE[j],label=f"{fee} RMB minimum")
        ax.set_xscale("log")
        ax.set_xlabel("Initial capital · RMB")
        clean(ax,"C · "+rule,"Historical fees / initial capital",True)
    axs[0].legend(frameon=False,fontsize=8)
    save(fig,"05_capital_and_fees")

    fig,axs=plt.subplots(1,2,figsize=(11,4.6),layout="constrained")
    case=cases.query("family=='integer' and group=='C' and minimum==5 and rounding=='down' and rule=='R0'").sort_values("capital")
    barrier=threshold.loc[threshold.commission_floor.eq(5),"initial_capital_needed"].iloc[0]
    axs[0].semilogx(case.capital,case.initial_bond_weight,color=PALETTE[0],marker="o")
    axs[0].axvline(barrier,color="#923250",linestyle="--",label=f"One-lot threshold {barrier:,.0f} RMB")
    axs[0].legend(frameon=False,fontsize=8)
    clean(axs[0],"Group C · R0 · first session","Bond security weight",True)
    for idx,cap in enumerate((1000,10000,20000)):
        stem=case[case.capital.eq(cap)].iloc[0]
        d=daily_decode(folder/(stem.bucket+".npz"),stem.case_id)
        axs[1].plot(d.index,d.c_bond,label=f"{cap:,} RMB",color=PALETTE[idx])
    axs[1].legend(frameon=False,ncol=3,fontsize=8)
    clean(axs[1],"Uninvested bond sleeve · R0","Available cash · RMB")
    axs[0].set_xlabel("Initial capital · RMB")
    save(fig,"06_bond_threshold_and_cash")

    fig,axs=plt.subplots(2,2,figsize=(11,7),layout="constrained")
    for i,g in enumerate(("C","E")):
        d=flows.query("capital==30000 and minimum==5 and group==@g")
        for j,amount in enumerate((500,1000)):
            x=d[d.deposit.eq(amount)].set_index("funding").reindex(["D0","D1","D2"])
            if i==0:
                axs[i,j].bar(x.index,x.average_module_abs_error,color=PALETTE[:3])
                clean(axs[i,j],f"C · monthly flow {amount} RMB","Mean module gap",True)
            else:
                axs[i,j].bar(x.index,x.external_sell_count,color=PALETTE[:3])
                clean(axs[i,j],f"E · monthly flow {amount} RMB","Outer sell order legs")
    save(fig,"07_funding_effects")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("results",type=Path)
    generate(parser.parse_args().results)
