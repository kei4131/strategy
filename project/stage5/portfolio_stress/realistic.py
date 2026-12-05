"""Narrow S4 adapter around 5.4.4's original account, integer solver and executor."""
from dataclasses import dataclass
from decimal import Decimal

import numpy as np
import pandas as pd

from stage5.capital.allocation import allocate
from stage5.capital.config import Fees
from stage5.portfolio_rebalancing.allocator import (EPS, LOT, Plan, charges_for, discrete, integer_external, request_scale)
from stage5.portfolio_rebalancing.inputs import ALLOCATIONS, MODULE, OWNER, SLOTS
from stage5.portfolio_rebalancing.ledger import Book, Case, execute
from src.config import ROOT

from .history import draw
from .synthetic import path

BASE_FEES = Fees(5., 3., 2.)
STRESS_FEES = Fees(5., 20., 10.)
MAX_AGE = 5
MONEY_TOL = .01
RATIO_TOL = 1e-10
LABELS = ('base', 'fee', 'lock', 'combined', 'fault', 'price_only')


@dataclass
class Intent:
    confirmed: int
    first_attempt: int|None = None

    def expired(self, session):
        return self.first_attempt is not None and session - self.first_attempt >= MAX_AGE


def anchor():
    cols = ['growth_raw_close','dividend_raw_close','bond_raw_close']
    file = ROOT/'results_stage5/portfolio_base/calendar_and_marks.csv.gz'
    table = pd.read_csv(file, dtype={'date':str})
    row = table.loc[table.date.eq('2026-12-04') & table.scenario.eq('etf_main'),cols]
    if len(row) != 1 or not np.isfinite(row).all().all() or not (row > 0).all().all():
        raise ValueError('Missing raw 2026-12-04 price anchor.')
    return row.iloc[0].to_numpy(float)[[0,1,1,2]]


def one_lot(price, fees):
    return price*LOT*(1.+fees.slippage_rate)+max(fees.minimum,price*LOT*fees.commission_rate)


def affordable_lots(cash, price, fees):
    # Both branches of max(commission floor, proportional commission) must fit.
    limit = min((cash-fees.minimum)/(1.+fees.slippage_rate),cash/(1.+fees.rate))
    return LOT*max(0,int(np.floor((limit+EPS)/(LOT*price))))


def initial(book, p, capital, weights):
    goal = np.r_[capital*weights[0]*np.array([.75,.25]),capital*weights[1:]]/p
    q = np.r_[allocate(book.shares[:2],p[:2],book.cash[0],np.array([.75,.25]),BASE_FEES,LOT,'down')
              if weights[0] else [0.,0.],
              affordable_lots(book.cash[1],p[2],BASE_FEES),
              affordable_lots(book.cash[2],p[3],BASE_FEES)].astype(float)
    fees, slip, traded = charges_for(q,p,BASE_FEES)
    available = book.cash - np.bincount(OWNER,weights=q*p+fees+slip,minlength=3)
    return Plan(q,available,fees,slip,traded,0.,goal)


def external_plan(book, p, weights, fees, sellable, cap=None):
    uncapped = integer_external(book.shares,p,book.cash,book.blocked(),weights,fees,'down',sellable=sellable)
    if cap is None or abs(uncapped.quantity[3]-book.shares[3]) <= cap:
        return uncapped, False
    goal, want_cash = request_scale(book.shares,p,book.cash,book.blocked(),book.module_values(p).sum(),
                                    weights,integer=True)
    limit_goal = goal.copy()
    limit_goal[3] = book.shares[3]+np.sign(goal[3]-book.shares[3])*cap
    plan = discrete(book.shares,p,book.cash,book.blocked(),weights,limit_goal,want_cash,fees,'down',
                    pool=True,sellable=sellable)
    if abs(plan.quantity[3]-book.shares[3]) > cap:
        raise AssertionError('Bond cap exceeded.')
    return plan, True


def simulate(group, capital, label, p0, *, flat=False, due=(5,68), length=80, halt=(6,7), cap_day=8):
    weight = np.array(ALLOCATIONS[group])
    case = Case(label,group,'raw',capital,'R2','full',5.,'down')
    book = Book(capital*weight.copy())
    c, o = path('flat_80' if flat else 'S2')
    c, o = c[:length+1,[0,1,1,2]]*p0, o[:length+1,[0,1,1,2]]*p0
    if label=='fault':
        for day in halt:
            if day <= length:
                c[day,3] = o[day,3] = c[day-1,3]
    rows, trades, transfers, orders = [],[],[],[]
    pending = None
    imposed_lock = np.zeros(3)
    previous = capital
    for i,(close,op) in enumerate(zip(c,o,strict=True)):
        meta = dict(i=i, case=f'{group}_{capital}_{label}', group=group, capital=capital, variant=label)
        valid = np.array([True,True,True,not (label=='fault' and i in halt)])
        old = book.shares.copy()
        prior_close = c[i-1] if i else op
        locked_before = book.locked.copy()
        if label in ('lock','combined','fault'):
            if i==6:
                imposed_lock = .25*book.cash
                book.cash -= imposed_lock
                book.locked += imposed_lock
            if i==9:
                book.cash += imposed_lock
                book.locked -= imposed_lock
        for m, amount in enumerate(book.locked-locked_before):
            if amount:
                transfers.append(meta | dict(kind='stress_lock' if amount>0 else 'stress_release',
                                             module=MODULE[m],amount=float(abs(amount))))
        before = book.module_values(op).sum()
        fees = BASE_FEES if i==0 or label not in ('fee','combined','fault') else STRESS_FEES
        paid = 0.
        if i==0:
            plan = initial(book, op, capital, weight)
            paid,_,_ = execute(book,plan,op,valid,case,meta|dict(event='initial',intent=None),trades,transfers,pooled=False)
            orders.append(meta | dict(status='initial', debt_one_lot_cost=one_lot(op[3],fees),
                          debt_lot_unaffordable=bool(capital*weight[2]+EPS<one_lot(op[3],fees)),
                          **{f'initial_unbought_{slot}': bool(goal>EPS and q==0)
                             for slot, goal,q in zip(SLOTS,plan.requested,plan.quantity,strict=True)}))
        if pending is not None:
            active = meta | dict(intent=pending.confirmed, first_attempt=pending.first_attempt)
            if pending.expired(i):
                orders.append(active | dict(status='expired'))
                pending = None
            elif not valid.all():
                orders.append(active | dict(status='waiting_untradable'))
            else:
                if pending.confirmed >= i:
                    raise AssertionError('Close confirmation used for same-session trade.')
                if pending.first_attempt is None:
                    pending.first_attempt = i
                cap = LOT if label=='fault' and i==cap_day else None
                plan, cap_triggered = external_plan(book,op,weight,fees,old,cap)
                change = plan.quantity - old
                moved, traded, _ = execute(book,plan,op,valid,case,meta|dict(event='external',intent=pending.confirmed),
                                           trades,transfers,pooled=True)
                paid += moved
                after_values = book.module_values(op)
                error = .5*abs(after_values/after_values.sum()-weight).sum()
                if cap_triggered and i-pending.first_attempt < MAX_AGE-1:
                    status = 'partial_cap_retry' if traded>EPS else 'cap_waiting_retry'
                elif cap_triggered:
                    status = 'expired_after_last_attempt'
                elif traded<=EPS:
                    status = 'no_legal_trade' if error>RATIO_TOL else 'target_already_met'
                else:
                    status = 'filled_with_rounding' if error>RATIO_TOL else 'target_met'
                orders.append(active | dict(first_attempt=pending.first_attempt, status=status,
                    capped_bond=cap_triggered, bond_cap=cap, fees=moved, gross=traded, module_weight_error=error,
                    **{f'delta_{slot}': v for slot,v in zip(SLOTS,change,strict=True)},
                    **{f'goal_{slot}': v for slot,v in zip(SLOTS,plan.requested,strict=True)}))
                if not status.endswith('_retry'):
                    pending = None
        after = book.module_values(close).sum()
        price_pnl = old*(op-prior_close)+book.shares*(close-op)
        external_fee_error = after-previous-price_pnl.sum()+paid
        open_error = after-before+paid-book.shares@(close-op)
        if (max(abs(external_fee_error),abs(open_error))>MONEY_TOL or np.any(book.cash<-EPS)
                or np.any(book.receivable<-EPS) or np.any(book.locked<-EPS)):
            raise AssertionError('S4 wealth components do not reconcile.')
        if label!='price_only' and i in due:
            if pending is not None:
                orders.append(meta | dict(intent=pending.confirmed,status='replaced_by_new_confirmation'))
            pending = Intent(i)
            orders.append(meta | dict(intent=i,status='confirmed_artificial_quarter_close'))
        rows.append(meta | dict(nav=after, pnl_price=float(price_pnl.sum()),fees=paid,
                       cash=book.cash.sum(),locked=book.locked.sum(),receivable=book.receivable.sum(),
                       ledger_error=external_fee_error,open_error=open_error,bond_tradable=valid[3],
                       bond_observed_open=op[3] if valid[3] else np.nan, bond_valuation=close[3],
                       pending=pending.confirmed if pending else None) |
                    {f'{key}_{slot}': float(array[j]) for key,array in [('shares',book.shares),('close',close),
                        ('open',op),('pnl',price_pnl)] for j,slot in enumerate(SLOTS)} |
                    {f'{key}_{m}': float(array[j]) for key,array in [('cash',book.cash),('locked',book.locked),
                        ('receivable',book.receivable)] for j,m in enumerate(MODULE)})
        previous = after
    if pending is not None:
        orders.append(meta | dict(intent=pending.confirmed,first_attempt=pending.first_attempt,status='open_at_cutoff'))
    return pd.DataFrame(rows), trades, transfers, orders


def independent_replay(rows,trades,transfers):
    """Independent signed-money replay, using decimal journal amounts only."""
    def d(num):
        return Decimal(str(num))
    cash = list(map(d,rows.capital.iloc[0]*np.asarray(ALLOCATIONS[rows.group.iloc[0]])))
    lock = [Decimal(0)]*3
    shares = [Decimal(0)]*4
    greatest = 0.
    trade_days = {}
    cash_days = {}
    for item in trades:
        trade_days.setdefault(item['i'], []).append(item)
    for item in transfers:
        cash_days.setdefault(item['i'], []).append(item)
    for row in rows.itertuples(index=False):
        journal = cash_days.get(row.i,())
        for item in journal:
            if item['kind'] in ('stress_lock','stress_release'):
                m = MODULE.index(item['module'])
                amount = d(item['amount'])*(1 if item['kind']=='stress_lock' else -1)
                cash[m] -= amount
                lock[m] += amount
        posted = trade_days.get(row.i,())
        for item in posted:
            if item['quantity']<0:
                j,m=SLOTS.index(item['slot']),MODULE.index(item['module'])
                q=d(item['quantity'])
                shares[j]+=q
                cash[m]-=q*d(item['price'])+d(item['commission'])+d(item['slippage'])
        for item in journal:
            if item['kind']=='module_transfer':
                cash[MODULE.index(item['module'])]+=d(item['amount'])
        for item in posted:
            if item['quantity']>0:
                j,m=SLOTS.index(item['slot']),MODULE.index(item['module'])
                q=d(item['quantity'])
                shares[j]+=q
                cash[m]-=q*d(item['price'])+d(item['commission'])+d(item['slippage'])
        value=sum(shares[j]*d(getattr(row,f'close_{slot}')) for j,slot in enumerate(SLOTS))+sum(cash)+sum(lock)+d(row.receivable)
        greatest=max(greatest,abs(float(value)-row.nav),
            *(abs(float(cash[j])-getattr(row,f'cash_{m}')) for j,m in enumerate(MODULE)),
            *(abs(float(lock[j])-getattr(row,f'locked_{m}')) for j,m in enumerate(MODULE)))
        if any(shares[j]!=d(getattr(row,f'shares_{slot}')) for j,slot in enumerate(SLOTS)):
            raise AssertionError('Independent share ledger disagrees.')
    if greatest>MONEY_TOL or greatest/rows.capital.iloc[0]>RATIO_TOL:
        raise AssertionError(f'Independent cash or NAV error {greatest}')
    return greatest


def reality_outputs(out):
    daily, trades, transfers, orders, metrics = [],[],[],[],[]
    errors = []
    contrasts=[]
    p0=anchor()
    for group in 'ACE':
        for capital in (10000,30000):
            collected={}
            for label in LABELS:
                frame, t, a, pending = simulate(group,capital,label,p0)
                max_error = independent_replay(frame,t,a)
                errors.append(dict(group=group,capital=capital,variant=label,independent_error=max_error,
                              ledger_error=float(frame.ledger_error.abs().max()),
                              proportional_error=float(frame.ledger_error.abs().max()/capital)))
                daily.append(frame)
                trades.extend(t)
                transfers.extend(a)
                orders.extend(pending)
                series = frame.nav.to_numpy()
                m = dict(group=group,capital=capital,variant=label,initial_nav=series[0],
                         initial_cash=frame.cash.iloc[0],initial_fees=frame.fees.iloc[0],
                         initial_bond_shares=frame.shares_bond.iloc[0], terminal_nav=series[-1],terminal_return=series[-1]/capital-1.,
                         return_since_open=series[-1]/series[0]-1., max_locked=float(frame.locked.max()),
                         after_initial_fees=frame.fees.iloc[1:].sum(), orders_after_initial=sum(x['i']>0 for x in t),
                         cap_triggered=any(x.get('capped_bond',False) for x in pending),
                         fault_execution_status=('cap_triggered' if any(x.get('capped_bond',False) for x in pending)
                                               else 'cap_not_triggered') if label=='fault' else 'not_applicable',
                         external_fees=frame.fees.iloc[1:].sum()) | draw(series,frame.index,0,len(series)-1,len(series)-1)
                metrics.append(m)
                collected[label]=m
            for label,m in collected.items():
                base=collected['base']
                if abs(m['initial_nav']-base['initial_nav'])>MONEY_TOL:
                    raise AssertionError('Initial book is not shared.')
                contrasts.append(dict(group=group,capital=capital,variant=label,
                        terminal_difference=m['terminal_nav']-base['terminal_nav'],
                        fee_difference=m['external_fees']-base['external_fees'],mdd_difference=m['mdd']-base['mdd'],
                        order_count_difference=m['orders_after_initial']-base['orders_after_initial'],
                        terminal_vs_combined=m['terminal_nav']-collected['combined']['terminal_nav']))
    for name,rows in [('orders',orders),('cash_and_actions',transfers),('trades',trades),('daily',pd.concat(daily,ignore_index=True))]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    for name, rows in [('feasibility',metrics),('independent_checks',errors),('paired_differences',contrasts)]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv',index=False)
