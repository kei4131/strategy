"""Historical stress labels and relative lag without replaying holdings."""
import numpy as np
import pandas as pd

from stage5.portfolio_risk.pnl import asset_returns, load, scoped

PARTS = ('growth', 'dividend', 'bond', 'cash', 'cost', 'corporate_bond', 'corporate_equity', 'residual')
MODULES = ('rotation', 'static_red', 'bond')
RULES = {
    'equity_crash': (20, -.15, None, 60, 252),
    'joint_decline': (20, -.10, -.02, 60, 252),
    'no_positive_bond': (20, -.10, 0., 60, 252),
    'long_weak_equity': (756, 0., None, 252, 504),
}
WINDOWS = (252, 756, 1260, 1764)
TIE = 1e-12


def return_endpoints(archive, scope):
    marks = scoped(archive.calendar, scope)
    components = asset_returns(archive, scope)
    joint = marks.all_joint_observed.astype(bool)
    quotes = components['carry']
    dates = marks.index
    previous = None
    gaps = 0
    intervals = np.full((len(dates), 2), np.nan)
    valid_joint = joint.to_numpy()
    for i in range(len(dates)):
        if not valid_joint[i]:
            continue
        if previous is not None:
            statuses = marks.iloc[previous + 1:i]
            internal = statuses[[x + '_status' for x in ('growth', 'dividend', 'bond')]]
            known = internal.isin(['observed_trade', 'known_halt']).all().all()
            # Equity economic marks carry only authenticated halts. Compound the
            # full endpoint ratio for each asset, then take the equal-weight return.
            changes = (1. + quotes.iloc[previous + 1:i + 1]).prod(skipna=False) - 1.
            if known and np.isfinite(changes).all():
                intervals[i] = [changes.iloc[:2].mean(), changes.iloc[2]]
            else:
                gaps += 1
        previous = i
    return pd.DataFrame(intervals, index=dates, columns=['equity', 'bond']), valid_joint, components['strict'], gaps


def select_events(intervals, valid_joint):
    """The sole inputs are as-of asset observations and eligibility flags."""
    dates = intervals.index
    joint = np.flatnonzero(valid_joint)
    left_at = np.searchsorted(joint, np.arange(len(dates)))
    numeric = intervals.to_numpy()
    found = []
    audit = []
    for key, (width, eq_level, bond_level, post, tail) in RULES.items():
        last_value = None
        previous_kept = None
        for right in joint:
            left = right - width
            if left < 0 or not valid_joint[left]:
                audit.append((key, dates[right], False, 'formation_unavailable', np.nan, np.nan))
                continue
            block = numeric[joint[left_at[left] + 1:left_at[right] + 1]]
            if not np.isfinite(block).all():
                audit.append((key, dates[right], False, 'inside_gap', np.nan, np.nan))
                continue
            re, rb = np.prod(1. + block, axis=0) - 1.
            compared = (1. + re)**(252 / width) - 1. if width == 756 else re
            active = compared <= eq_level + 1e-14 and (bond_level is None or rb <= bond_level + 1e-14)
            audit.append((key, dates[right], True, 'condition_true' if active else 'condition_false', re, rb))
            start = last_value is not None and not last_value
            left_cut = active and last_value is None
            last_value = active
            if not active or not (start or left_cut):
                continue
            next_joint = left_at[right] + 1
            confirmation = int(joint[next_joint]) if next_joint < len(joint) else None
            item = dict(event_id=f'{key}-{dates[right]:%Y%m%d}', category=key, formation_start=dates[left],
                        event_date=dates[right], confirmation_date=(dates[confirmation] if confirmation is not None else pd.NaT),
                        left_censored=left_cut, formation_sessions=width, equity_return=re, bond_return=rb,
                        equity_annualized=compared if width == 756 else np.nan,
                        positive_bond=bool(rb > 0), target_post_sessions=post, target_recovery_sessions=tail,
                        left=left, right=int(right), confirm=confirmation, peer_event_ids='', overlap_with='')
            if confirmation is None:
                item.update(status='unconfirmed_at_cutoff', post_end=None, recovery_end=None)
            else:
                post_end, recovery_end = confirmation + post, confirmation + tail
                item.update(post_end=post_end, recovery_end=recovery_end,
                            post_right_censored=post_end >= len(dates), recovery_calendar_censored=recovery_end >= len(dates),
                            observed_post_sessions=min(post, len(dates) - 1 - confirmation),
                            observed_recovery_sessions=min(tail, len(dates) - 1 - confirmation))
                if left_cut:
                    item['status'] = 'left_censored'
                elif previous_kept and left <= previous_kept['post_end']:
                    item.update(status='same_category_overlap', overlap_with=previous_kept['event_id'])
                else:
                    item['status'] = 'selected'
                    previous_kept = item
            found.append(item)
    kept = [row for row in found if row['status'] == 'selected']
    for row in kept:
        peers = [item for item in kept if item['category'] != row['category']
                 and row['left'] <= item['post_end'] and item['left'] <= row['post_end']]
        row['peer_event_ids'] = '|'.join(item['event_id'] for item in peers)
        row['cross_category_peer_count'] = len(peers)
        row['shared_observed_sessions'] = len({i for peer in peers for i in range(
            max(row['left'], peer['left']), min(row['post_end'], peer['post_end'], len(dates) - 1) + 1)})
        row['recovery_overlap_ids'] = '|'.join(
            peer['event_id'] for peer in kept if peer is not row
            and row['confirm'] <= peer['recovery_end'] and peer['confirm'] <= row['recovery_end'])
    by_id = {row['event_id']: row for row in kept}
    for row in sorted(kept, key=lambda x: (x['confirm'], x['event_id'])):
        if 'cross_category_cluster' in row:
            continue
        cluster = row['event_id']
        pending = [cluster]
        while pending:
            member = by_id[pending.pop()]
            if 'cross_category_cluster' not in member:
                member['cross_category_cluster'] = cluster
                pending.extend(filter(None, member['peer_event_ids'].split('|')))
    return found, pd.DataFrame(audit, columns=['category', 'date', 'formation_valid', 'status', 'equity_return', 'bond_return'])


def elapsed(index, i, j):
    span = index[j] - index[i]
    return span.days if isinstance(span, pd.Timedelta) else np.nan


def draw(values, index, base, end, limit, *, inherited=False):
    """Choose first tied trough and the most recent tied peak before it."""
    begin = 0 if inherited else base
    running = np.maximum.accumulate(values[begin:end + 1])
    dd = values[base:end + 1] / running[base - begin:] - 1
    minimum = float(dd.min())
    water = dd < -TIE
    edges = np.diff(np.r_[False, water, False].astype(int))
    durations = np.flatnonzero(edges == -1) - np.flatnonzero(edges == 1)
    if minimum >= -TIE:
        return dict(mdd=0., peak=None, trough=None, recovery=None, recovery_right_censored=False,
                    peak_to_trough_sessions=0, trough_to_recovery_sessions=0, water_sessions=0,
                    water_calendar_days=0, peak_to_trough_calendar_days=0, trough_to_recovery_calendar_days=0,
                    water_sessions_in_segment=0, longest_water_in_segment=0, recovery_observed_through=index[limit])
    trough = base + int(np.flatnonzero(dd <= minimum + TIE)[0])
    high = values[begin:trough + 1].max()
    peak = begin + int(np.flatnonzero(values[begin:trough + 1] >= high*(1.-TIE))[-1])
    above = np.flatnonzero(values[trough + 1:limit + 1] >= high*(1.-TIE))
    recovery = trough + 1 + int(above[0]) if len(above) else None
    terminal = limit if recovery is None else recovery
    return dict(mdd=minimum, peak=index[peak], trough=index[trough],
                recovery=index[recovery] if recovery is not None else None, recovery_right_censored=recovery is None,
                peak_to_trough_sessions=trough - peak, trough_to_recovery_sessions=terminal - trough,
                water_sessions=terminal - peak, water_calendar_days=elapsed(index, peak, terminal),
                peak_to_trough_calendar_days=elapsed(index, peak, trough),
                trough_to_recovery_calendar_days=elapsed(index, trough, terminal),
                water_sessions_in_segment=int(water.sum()), longest_water_in_segment=int(durations.max(initial=0)),
                recovery_observed_through=index[limit])


def correlation(strict, first, last):
    values = strict.iloc[first + 1:last + 1]
    rows = []
    for x, y in [('growth', 'bond'), ('dividend', 'bond'), ('growth', 'dividend'), ('equity_equal', 'bond')]:
        pair = values.assign(equity_equal=(values.growth + values.dividend)/2)[[x, y]].dropna()
        eligible = len(pair) >= 10 and (pair.nunique() > 1).all()
        rows.append(dict(x=x, y=y, n=len(pair), pearson=pair[x].corr(pair[y]) if eligible else np.nan,
                         spearman=pair[x].corr(pair[y], method='spearman') if eligible else np.nan,
                         status='descriptive' if eligible else 'insufficient_or_constant'))
    return rows


def historical_outputs(root, out):
    archive = load()
    pnl = pd.read_csv(root / 'results_stage5/portfolio_risk/pnl_daily.csv.gz', parse_dates=['date'])
    events, audits, summaries, attributions, correlations, coverage = [], [], [], [], [], []
    nav = {}
    for scope in ('etf_main', 'theory_main'):
        interval, joint, strict, gaps = return_endpoints(archive, scope)
        dates = interval.index
        found, audit = select_events(interval, joint)
        events.extend(dict(scope=scope, **row) for row in found)
        audits.append(audit.assign(scope=scope))
        coverage.append(dict(scope=scope, dates=len(dates), joint_count=int(joint.sum()), bridge_gaps=gaps,
                             first=dates[0], last=dates[-1]))
        tiles = {g: scoped(archive.daily, scope, g).reindex(dates) for g in 'ABCDE'}
        nav[scope] = pd.DataFrame({g: tiles[g].nav for g in tiles}, index=dates)
        if not np.isfinite(nav[scope]).all().all() or (nav[scope] <= 0).any().any():
            raise ValueError(f'Missing or non-positive original NAV in {scope}')
        pieces = {g: pnl.loc[pnl.scope.eq(scope) & pnl.group.eq(g)].set_index('date').reindex(dates) for g in tiles}
        for event in found:
            if event['status'] != 'selected':
                continue
            cid = event['confirm']
            last = min(event['post_end'], len(dates) - 1)
            limit = min(event['recovery_end'], len(dates) - 1)
            for label, a, b in [('formation', event['left'], event['right']), ('post', cid, last)]:
                common = dict(scope=scope, event_id=event['event_id'], category=event['category'], segment=label)
                correlations.extend(common | row for row in correlation(strict, a, b))
                for g, equity in tiles.items():
                    series = equity.nav.to_numpy()
                    a_return = float(nav[scope].A.iloc[b] / nav[scope].A.iloc[a] - 1.)
                    result = float(series[b] / series[a] - 1.)
                    slice_ = pieces[g].iloc[a + 1:b + 1]
                    amounts = {x: float(slice_[f'pnl_{x}'].sum()) for x in PARTS}
                    modules = {x: float((slice_[f'module_{x}']*slice_.prior_nav).sum()) for x in MODULES}
                    gap, module_gap = sum(amounts.values()) - (series[b] - series[a]), sum(modules.values()) - (series[b] - series[a])
                    if max(abs(gap), abs(module_gap)) > .01:
                        raise AssertionError(f'Attribution not reconciled: {scope} {g}, {gap}/{module_gap}')
                    summary = common | dict(group=g, start=dates[a], end=dates[b], sessions=b-a,
                            complete=label == 'formation' or not event['post_right_censored'], return_pct=result,
                            vs_A_percentage_points=result-a_return, pnl=series[b]-series[a],
                            **{f'{c}_{d}': float(fn(equity[c].iloc[a:b+1]))
                               for c in ('equity_weight', 'growth_weight', 'dividend_weight', 'bond_weight', 'cash_weight',
                                         'waiting_weight', 'receivable_weight')
                               for d, fn in [('start', lambda z: z.iloc[0]), ('mean', np.mean), ('end', lambda z: z.iloc[-1])]})
                    for name, inherited in [('local', False), ('historical_highwater', True)]:
                        dd = draw(series, dates, a, b, limit, inherited=inherited)
                        summaries.append(summary | dict(drawdown_basis=name) | dd)
                        if dd['mdd'] < 0:
                            pa, pb = dates.get_loc(dd['peak']), dates.get_loc(dd['trough'])
                            loss = pieces[g].iloc[pa+1:pb+1]
                            gap_dd = float(loss[[f'pnl_{x}' for x in PARTS]].to_numpy().sum()-(series[pb]-series[pa]))
                            if abs(gap_dd) > .01:
                                raise AssertionError('Peak-to-trough attribution not reconciled.')
                            attributions.append(common | dict(group=g, basis=name, start=dates[pa], end=dates[pb],
                                pnl=series[pb]-series[pa], bottom_error=gap_dd,
                                **{x: float(loss[f'pnl_{x}'].sum()) for x in PARTS},
                                **{f'module_{x}': float((loss[f'module_{x}']*loss.prior_nav).sum()) for x in MODULES}))
                    attributions.append(common | dict(group=g, basis='segment', start=dates[a], end=dates[b],
                                        pnl=series[b]-series[a], bottom_error=gap, module_error=module_gap,
                                        **amounts, **{f'module_{x}': v for x, v in modules.items()}))
    event_table = pd.DataFrame(events)
    event_table.drop(columns=['left', 'right', 'confirm', 'post_end', 'recovery_end'], errors='ignore').to_csv(out/'events.csv', index=False)
    ledger = pd.concat(audits, ignore_index=True)
    ledger.to_csv(out/'selector_audit.csv.gz', index=False, compression={'method':'gzip','mtime':0})
    counts = []
    for scope in nav:
        for category in RULES:
            mask = event_table.scope.eq(scope) & event_table.category.eq(category)
            kept = mask & event_table.status.eq('selected')
            counts.append(dict(scope=scope, category=category, selected=int(kept.sum()),
                complete_post=int((kept & event_table.post_right_censored.eq(False)).sum()),
                right_censored_post=int((kept & event_table.post_right_censored.eq(True)).sum()),
                left_censored=int((mask & event_table.status.eq('left_censored')).sum()),
                same_category_overlap=int((mask & event_table.status.eq('same_category_overlap')).sum()),
                unconfirmed=int((mask & event_table.status.eq('unconfirmed_at_cutoff')).sum()),
                valid_formation=int((ledger.scope.eq(scope) & ledger.category.eq(category) & ledger.formation_valid).sum())))
    pd.DataFrame(counts).to_csv(out/'event_counts.csv', index=False)
    for name, records in [('event_metrics', summaries), ('event_attribution', attributions),
                          ('event_correlation', correlations), ('coverage', coverage)]:
        pd.DataFrame(records).to_csv(out/f'{name}.csv', index=False)
    return nav


def lags(relative, dates):
    low = relative < 1. - TIE
    changes = np.diff(np.r_[False, low, False].astype(int))
    for i, j in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1), strict=True):
        deepest = i + int(np.argmin(relative[i:j]))
        recover = j < len(relative)
        terminal = j if recover else j-1
        yield dict(first_lag=dates[i], deepest_date=dates[deepest], deepest_ratio=relative[deepest]-1.,
                   observed_lag_sessions=j-i, observed_calendar_days=elapsed(dates, i, terminal),
                   first_parity=dates[j] if recover else None, parity_right_censored=not recover,
                   observed_through=dates[terminal])


def relative_outputs(nav, out):
    windows, episodes = [], []
    for scope, table in nav.items():
        index = table.index
        total = len(index)
        for length, mode in [(total-1, 'full')] + [(w, mode) for w in WINDOWS for mode in ('overlap','nonoverlap')]:
            step = length if mode == 'nonoverlap' else 21
            starts = [0] if mode == 'full' else range(0, total-1, step)
            for start in starts:
                end = min(start+length, total-1)
                dates = index[start:end+1]
                norm = table.iloc[start:end+1]/table.iloc[start]
                for g in table.columns:
                    current = norm[g].to_numpy()
                    ratio = current/norm.A.to_numpy()
                    label = dict(scope=scope, group=g, mode=mode, target_sessions=length,
                                 start=dates[0], end=dates[-1], sessions=end-start, complete=end-start==length)
                    lagged = list(lags(ratio, dates))
                    longest = max(lagged, key=lambda x: x['observed_lag_sessions']) if lagged else None
                    episodes.extend(label | r for r in lagged)
                    p0 = 100000.
                    dd = draw(current, dates, 0, len(current)-1, len(current)-1)
                    relative_dd = draw(ratio, dates, 0, len(current)-1, len(current)-1)
                    windows.append(label | dd | dict(return_pct=current[-1]-1, absolute_pnl=p0*(current[-1]-1),
                        investment_loss=max(0.,p0*(1-current[-1])), min_investment_pnl=p0*(current.min()-1),
                        opportunity_cost=p0*(norm.A.iloc[-1]-current[-1]), relative_end=ratio[-1]-1,
                        relative_mdd=relative_dd['mdd'], relative_peak_recovery=relative_dd['recovery'],
                        relative_peak_right_censored=relative_dd['recovery_right_censored'],
                        annualized_difference=current[-1]**(252/(end-start))-norm.A.iloc[-1]**(252/(end-start)),
                        first_lag=lagged[0]['first_lag'] if lagged else None,
                        deepest_lag=min((r['deepest_ratio'] for r in lagged),default=0.),
                        first_parity=lagged[0]['first_parity'] if lagged else None,
                        first_lag_right_censored=lagged[0]['parity_right_censored'] if lagged else False,
                        longest_lag_sessions=longest['observed_lag_sessions'] if longest else 0,
                        longest_lag_right_censored=longest['parity_right_censored'] if longest else False,
                        terminal_lag_right_censored=lagged[-1]['parity_right_censored'] if lagged else False))
    compression = {'method':'gzip','mtime':0}
    pd.DataFrame(windows).to_csv(out/'windows.csv.gz', index=False, compression=compression)
    pd.DataFrame(episodes).to_csv(out/'lag_episodes.csv.gz', index=False, compression=compression)
    pd.DataFrame([row for row in windows if row['mode']=='full']).to_csv(out/'full_period.csv', index=False)
    pd.DataFrame([row for row in episodes if row['mode']=='full']).to_csv(out/'full_period_lag_episodes.csv', index=False)
