"""Render the small set of principal study figures from archived tables."""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, PercentFormatter
import pandas as pd

from src.config import ROOT


def style(ax,title):
    ax.set_title(title,loc='left',fontweight='bold')
    ax.grid(axis='y',alpha=.2)
    ax.spines[['top','right']].set_visible(False)


def save(fig,out,name):
    fig.tight_layout()
    fig.savefig(out/name,dpi=145)
    plt.close(fig)


def event_chart(data,out):
    frame=pd.read_csv(data/'historical'/'event_metrics.csv')
    frame=frame.loc[(frame.drawdown_basis=='local')&(frame.segment=='post')&frame.group.isin(['A','E'])].copy()
    frame['label']=frame.event_id.str.rsplit('-',n=1).str[-1]+': '+frame.category.str.replace('_',' ')
    fig,axes=plt.subplots(1,2,figsize=(12,5.4),sharex=True)
    fig.suptitle('Maximum drawdown after event confirmation', fontweight='bold')
    groups=[('etf_main','ETF'),('theory_main','Theory')]
    for ax,(scope,label) in zip(axes,groups,strict=True):
        pivot=frame.loc[frame.scope.eq(scope)].pivot(index='label',columns='group',values='mdd').sort_index()
        if len(pivot):
            pivot.plot.barh(ax=ax,color=['#177E89','#D95D39'],width=.72,legend=False)
        style(ax,label)
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.set_ylabel('')
    axes[-1].legend(title='Group',frameon=False)
    save(fig,out,'01_historical_drawdown.png')


def relative_chart(out):
    fig,axes=plt.subplots(2,1,figsize=(10.3,6.6))
    for suffix,scope,ax in zip(['etf','theory'],['etf_main','theory_main'],axes,strict=True):
        table=pd.read_csv(ROOT/'results_stage5'/'portfolio_base'/f'{suffix}_daily.csv.gz',parse_dates=['date'])
        nav=table.loc[table.scenario.eq(scope)].pivot(index='date',columns='group',values='nav')
        comparable=nav/nav.iloc[0]
        q=comparable.div(comparable.A,axis=0)-1.
        for group,color in zip('BCDE',['#7792BE','#167C80','#C58224','#A53439'],strict=True):
            ax.plot(q.index,q[group],color=color,label=group,linewidth=1.3)
        ax.axhline(0,color='black',lw=.6)
        style(ax,suffix.upper()+' | same-start wealth relative to A')
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].legend(ncol=4,frameon=False)
    save(fig,out,'02_relative_wealth.png')


def synthetic_chart(data,out):
    book=pd.read_csv(data/'synthetic'/'fixed_ledger.csv.gz')
    fig,axes=plt.subplots(1,2,figsize=(11.2,4.1),sharey=True)
    for ax,state in zip(axes,'GV',strict=True):
        for name,color,style_ in [('S1','#168D87','-'),('S2','#C9553D','-'),('S2_reversed','#C9553D','--')]:
            lines=book.loc[book.group.eq('E')&book.state.eq(state)&book.scenario.eq(name)]
            ax.plot(lines.session,lines.nav/100000.-1.,color=color,ls=style_,label=name)
        static=book.loc[book.group.eq('A')&book.scenario.eq('S2')]
        ax.plot(static.session,static.nav/100000.-1.,color='#777777',label='A / S2',lw=1)
        style(ax,f'E | {state} initial tilt')
        ax.set_xlabel('Simulated session')
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].legend(frameon=False)
    save(fig,out,'03_ideal_path_order.png')


def execution_chart(data,out):
    file=data/'execution'/'daily.csv.gz'
    if not file.exists():
        return
    ledger=pd.read_csv(file)
    fig,axes=plt.subplots(1,2,figsize=(11.1,4.1),sharey=True)
    for capital,ax in zip((10000,30000),axes,strict=True):
        base=ledger.loc[ledger.group.eq('C')&ledger.capital.eq(capital)].pivot(index='i',columns='variant',values='nav')
        for label,color in [('fee','#C9553D'),('lock','#24709E'),('combined','#19837C'),('fault','#52375B'),('price_only','#9CA39D')]:
            ax.plot(base.index,base[label]-base.base,label=label,color=color,linewidth=1.2)
        ax.axhline(0,color='black',lw=.6)
        style(ax,f'C | initial CNY {capital:,}')
        ax.set_xlabel('Simulated session')
    axes[0].set_ylabel('Net value difference vs base (CNY)')
    axes[1].legend(frameon=False,fontsize=8)
    save(fig,out,'04_execution_differences.png')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results',type=Path)
    data=parser.parse_args().results
    out=data/'charts'
    out.mkdir(exist_ok=True)
    event_chart(data,out)
    relative_chart(out)
    synthetic_chart(data,out)
    execution_chart(data,out)


if __name__=='__main__':
    main()
