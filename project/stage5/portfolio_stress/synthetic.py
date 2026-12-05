"""Deterministic fixed economic shares, with no synthetic execution signals."""
from itertools import pairwise

import numpy as np
import pandas as pd

from stage5.portfolio_rebalancing.inputs import ALLOCATIONS

from .history import draw

ASSETS = ('growth','dividend','bond')
ENDPOINTS = {
    'S1': [(10, [-.38,-.27,.015]), (20, [-.30,-.20,.03])],
    'S2': [(10, [-.38,-.27,-.03]), (20, [-.30,-.20,-.08])],
    'S3': [(63, [-.20,-.12,-.01]), (126, [-.05,.02,0.]), (189, [-.16,-.08,-.005]), (252, [0.,0.,0.])],
}
TAILS = {'S1':80, 'S2':80, 'S3':378, 'S2_reversed':80, 'flat_80':80, 'flat_378':378}


def path(name):
    """Return close and synthetic ETF open arrays, D0 inclusive."""
    horizon = TAILS[name]
    daily = np.ones((horizon+1,3))
    if not name.startswith('flat'):
        base = 'S2' if name == 'S2_reversed' else name
        levels = [(0,np.zeros(3))]+ENDPOINTS[base]
        factors = [np.broadcast_to(((1.+np.array(y))/(1.+np.array(x)))**(1./(j-i)), (j-i,3))
                   for (i,x),(j,y) in pairwise(levels)]
        if name == 'S2_reversed':
            factors = factors[::-1]
        block = np.vstack(factors)
        daily[1:len(block)+1] = block
    close = np.cumprod(daily,axis=0)
    opened = np.vstack([close[0], close[:-1]*np.sqrt(daily[1:])])
    if not np.isfinite(close).all() or (close <= 0).any() or (opened <= 0).any():
        raise ValueError('Synthetic price must be positive and finite.')
    return close, opened


def weights(group,state):
    dynamic,static,bond = ALLOCATIONS[group]
    tilt = .75 if state == 'G' else .25
    return np.array([dynamic*tilt, static+dynamic*(1.-tilt), bond])


def fixed_outputs(out):
    moves, ledger, summaries, pairs = [], [], [], []
    lookup = {}
    names = ('S1','S2','S3','S2_reversed','flat_80','flat_378')
    for name in names:
        close, opened = path(name)
        days = pd.Index(range(len(close)),name='session')
        shock_end = 252 if name.endswith('378') or name=='S3' else 20
        if name in ENDPOINTS:
            for day, cum in ENDPOINTS[name]:
                np.testing.assert_allclose(close[day],1.+np.asarray(cum),rtol=0,atol=1e-12)
        moves.extend(pd.DataFrame(dict(scenario=name,session=days,asset=asset,scope=scope,
                            economic_close=close[:,i],economic_open=opened[:,i] if scope=='etf' else np.nan))
                     for i,asset in enumerate(ASSETS) for scope in ('etf','theory'))
        for group in 'ABCDE':
            for state in ('G','V'):
                if group=='A' and state=='V':
                    lookup[name,group,state] = lookup[name,group,'G'] | dict(state='V',computed_as='A/G')
                    summaries.append(lookup[name,group,state])
                    continue
                w = weights(group,state)
                values = 100000.*close*w
                nav = values.sum(axis=1)
                meta = dict(scenario=name, group=group, state=state, computed_as=f'{group}/{state}',
                            initial_growth=w[0],initial_dividend=w[1],initial_bond=w[2])
                metrics = meta | draw(nav,days,0,len(nav)-1,len(nav)-1) | dict(
                    shock_end=shock_end, return_at_shock_end=nav[shock_end]/nav[0]-1.,
                    terminal_return=nav[-1]/nav[0]-1., terminal_value=nav[-1],
                    pnl_growth=values[-1,0]-values[0,0],pnl_dividend=values[-1,1]-values[0,1],
                    pnl_bond=values[-1,2]-values[0,2],end_of_observation=len(nav)-1)
                lookup[name,group,state] = metrics
                summaries.append(metrics)
                ledger.append(pd.DataFrame(meta | dict(session=days, nav=nav, drawdown=nav/np.maximum.accumulate(nav)-1.,
                              growth_value=values[:,0],dividend_value=values[:,1],bond_value=values[:,2])))
    for group in 'ABCDE':
        for state in ('G','V'):
            one,two = (lookup[name,group,state] for name in ('S2','S2_reversed'))
            error=two['terminal_value']-one['terminal_value']
            if abs(error)>1e-8:
                raise AssertionError('Same-terminal fixed-shares identity failed.')
            pairs.append(dict(group=group,state=state,terminal_difference=error,
                              original_terminal=one['terminal_value'], reversed_terminal=two['terminal_value'],
                              original_mdd=one['mdd'],reversed_mdd=two['mdd'],
                              original_trough=one['trough'],reversed_trough=two['trough'],
                              original_water_sessions=one['water_sessions'],reversed_water_sessions=two['water_sessions'],
                              original_water_total=one['water_sessions_in_segment'],
                              reversed_water_total=two['water_sessions_in_segment'],
                              original_recovery=one['recovery'],reversed_recovery=two['recovery']))
    compression={'method':'gzip','mtime':0}
    pd.concat(moves,ignore_index=True).to_csv(out/'paths.csv.gz',index=False,compression=compression)
    pd.concat(ledger,ignore_index=True).to_csv(out/'fixed_ledger.csv.gz',index=False,compression=compression)
    pd.DataFrame(summaries).to_csv(out/'fixed_metrics.csv',index=False)
    pd.DataFrame(pairs).to_csv(out/'pair_metrics.csv',index=False)
