"""Small charts from summary statistics, with no quote or daily path distribution."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def chart(statistics, public):
    panels=[
        ("Domestic theory | style substitutions",
         ["E01_M1","E04_M1","E07_M1","E10_M1","E11_M1"]),
        ("Domestic theory | bond and cash",
         ["Q1_EQ100_M1","Q1_C50_M1","Q1_B50_M1","Q2_C50_M1","Q2_B50_M1"]),
        ("Gold label panel | 10% substitutions",
         ["gold_label_GQ1_BASE_M1","gold_label_GQ1_B10_AU_M1","gold_label_GQ1_E10_AU_M1",
          "gold_label_GQ1_B10_C_M1","gold_label_GQ1_E10_C_M1"]),
        ("Frozen ETF replay | no outer rebalance",
         ["R0","R1","R2","R3","R4"]),
    ]
    fig,grid=plt.subplots(2,2,figsize=(10.5,7.5),layout="constrained")
    for ax,(title,chosen) in zip(grid.flat,panels,strict=True):
        x=np.arange(len(chosen))
        labels=[k.replace("gold_label_GQ1_","").removesuffix("_M1") for k in chosen]
        for name,label,color,offset in [("cagr","CAGR","#237679",-.22),("vol","Volatility","#476891",0),
                                         ("mdd","Drawdown magnitude","#B95E43",.22)]:
            values=[abs(statistics[k][name])*100 if name=="mdd" else statistics[k][name]*100 for k in chosen]
            ax.bar(x+offset,values,.18,label=label,color=color)
        ax.set(xticks=x,xticklabels=labels,title=title,ylabel="Percent")
        ax.grid(axis="y",alpha=.18)
        ax.set_axisbelow(True)
    grid[0,0].legend(frameon=False,fontsize=8)
    fig.suptitle("Stage 6.3.4-B2 | preregistered historical comparisons",fontsize=15)
    fig.savefig(public/"representative_comparisons.png",dpi=170)
    plt.close(fig)
