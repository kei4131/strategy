"""Independent edge cases before approved market inputs are read."""
import unittest

import numpy as np
import pandas as pd

from stage5.capital.allocation import legal_delta
from stage5.portfolio_rebalancing.ledger import Book

from stage5.portfolio_stress.history import draw, lags, select_events
from stage5.portfolio_stress.realistic import (BASE_FEES, MONEY_TOL, STRESS_FEES, Intent, affordable_lots,
                                               external_plan, independent_replay, one_lot, simulate)
from stage5.portfolio_stress.synthetic import ENDPOINTS, path, weights


class HistoryTests(unittest.TestCase):
    def test_availability_and_future_isolation(self):
        days = pd.date_range('2020-01-01', periods=110, freq='B')
        raw = np.zeros((len(days),2))
        raw[25] = [-.2,-.03]
        first,_ = select_events(pd.DataFrame(raw,index=days), np.ones(len(days),bool))
        selected = [r for r in first if r['status']=='selected']
        self.assertEqual({r['category'] for r in selected},
                         {'equity_crash','joint_decline','no_positive_bond'})
        self.assertTrue(all(r['event_date']==days[25] and r['confirmation_date']==days[26] for r in selected))
        self.assertTrue(all(r['cross_category_peer_count']==2 and r['post_right_censored']==False
                            and r['recovery_calendar_censored']==True for r in selected))
        raw[40]=[-.45,-.1]
        second,_ = select_events(pd.DataFrame(raw,index=days),np.ones(len(days),bool))
        self.assertEqual([(r['event_id'],r['confirmation_date']) for r in first],
                         [(r['event_id'],r['confirmation_date']) for r in second if r['event_date']<=days[26]])

    def test_left_censor_unknown_and_same_category_de_dup(self):
        days=pd.date_range('2010-01-01',periods=220,freq='B')
        raw=np.zeros((len(days),2))
        raw[1,0]=-.22
        raw[50,0]=-.20
        raw[80,0]=-.21
        raw[81,0]=np.nan
        rows,_=select_events(pd.DataFrame(raw,index=days),np.ones(len(days),bool))
        equity=[r for r in rows if r['category']=='equity_crash']
        self.assertEqual([r['status'] for r in equity],
                         ['left_censored','selected','same_category_overlap'])

    def test_last_event_without_confirmation(self):
        days=pd.date_range('2020-01-01',periods=30,freq='B')
        r=np.zeros((30,2))
        r[-1,0]=-.25
        events,_=select_events(pd.DataFrame(r,index=days),np.ones(30,bool))
        self.assertTrue(all(x['status']=='unconfirmed_at_cutoff' for x in events))

    def test_separate_long_window(self):
        days=pd.date_range('2010-01-01',periods=805,freq='B')
        r=np.zeros((len(days),2))
        r[30,0]=.001
        r[780,0]=-.002
        rows,_=select_events(pd.DataFrame(r,index=days),np.ones(len(r),bool))
        long=[x for x in rows if x['category']=='long_weak_equity'][0]
        self.assertEqual((long['left'],long['right'],long['target_post_sessions'],long['target_recovery_sessions']),
                         (24,780,252,504))

    def test_gap_uses_full_scheduled_distance(self):
        days=pd.date_range('2020-01-01',periods=52,freq='B')
        raw=np.zeros((52,2))
        raw[25]=np.nan
        raw[26]=[-.25,-.05]
        flag=np.ones(52,bool)
        flag[25]=False
        events,_=select_events(pd.DataFrame(raw,index=days),flag)
        self.assertTrue(all(x['formation_start']==days[6] for x in events))
        self.assertTrue(any(x['event_date']==days[26] for x in events))

    def test_drawdown_and_parity(self):
        ix=pd.date_range('2020-01-01',periods=6)
        d=draw(np.array([1.,1.,.8,.8,1.,1.1]),ix,0,3,5)
        self.assertEqual((d['peak'],d['trough'],d['recovery']),(ix[1],ix[2],ix[4]))
        episodes=list(lags(np.array([1.,.9,.95,1.-1e-13,.96,.90]),ix))
        self.assertEqual(episodes[0]['first_parity'],ix[3])
        self.assertTrue(episodes[1]['parity_right_censored'])
        self.assertTrue(draw(np.array([1.,1.,.9,.9,.9,.9]),ix,0,3,5)['recovery_right_censored'])


class SyntheticTests(unittest.TestCase):
    def test_compounds_and_tails(self):
        for name, endpoints in ENDPOINTS.items():
            c,o=path(name)
            for t,y in endpoints:
                np.testing.assert_allclose(c[t],1.+np.array(y),atol=1e-12,rtol=0)
            np.testing.assert_allclose(o[1:]**2,c[1:]*c[:-1],atol=1e-12,rtol=0)
            np.testing.assert_array_equal(c[-1],c[endpoints[-1][0]])
            self.assertTrue((c>0).all())

    def test_reordered_pair_and_flat(self):
        one=path('S2')[0]
        two=path('S2_reversed')[0]
        np.testing.assert_allclose(one[-1],two[-1],atol=1e-12,rtol=0)
        self.assertFalse(np.allclose(one[10],two[10]))
        np.testing.assert_array_equal(path('flat_378')[0],np.ones((379,3)))
        np.testing.assert_array_equal(weights('A','G'),weights('A','V'))


class RealityGateTests(unittest.TestCase):
    def setUp(self):
        self.p=np.array([2.,1.,1.,101.])

    def test_one_lot_boundary_and_odd_shares(self):
        bound=one_lot(101.,BASE_FEES)
        self.assertEqual(affordable_lots(bound,101.,BASE_FEES),100)
        self.assertEqual(affordable_lots(bound-.01,101.,BASE_FEES),0)
        self.assertTrue(legal_delta(150,100,100))
        self.assertFalse(legal_delta(150,120,100))
        self.assertFalse(legal_delta(150,200,100))

    def test_flat_cash_lock_and_fees(self):
        frame,t,a,_=simulate('C',10000,'combined',self.p,flat=True)
        start=frame.nav.iloc[0]
        np.testing.assert_allclose(frame.nav,np.full(len(frame),start)-frame.fees.where(frame.i.ne(0),0).cumsum(),
                                   atol=1e-9,rtol=0)
        self.assertGreater(frame.locked.iloc[6],0)
        self.assertEqual(frame.locked.iloc[9],0.)
        for x in t:
            rate=BASE_FEES if x['i']==0 else STRESS_FEES
            self.assertAlmostEqual(x['commission'],max(rate.minimum,x['gross']*rate.commission_rate))
            self.assertAlmostEqual(x['slippage'],x['gross']*rate.slippage_rate)
        self.assertLess(independent_replay(frame,t,a),MONEY_TOL)

    def test_true_cap_can_partial_then_reprice_without_double_order(self):
        q=np.array([0.,0.,15000.,0.])
        book=Book(np.array([0.,0.,0.]),shares=q.copy())
        prices=np.array([10.,10.,10.,100.])
        target=np.array([0.,.5,.5])
        cap, triggered = external_plan(book,prices,target,BASE_FEES,q,100)
        self.assertTrue(triggered)
        self.assertEqual(cap.quantity[3],100)
        after=Book(cap.cash.copy(),shares=cap.quantity.copy())
        replanned,again=external_plan(after,prices,target,BASE_FEES,after.shares)
        self.assertFalse(again)
        self.assertGreater(replanned.quantity[3]-after.shares[3],0)
        self.assertLess(replanned.quantity[3]-after.shares[3], (book.module_values(prices).sum()/2)/prices[3])

    def test_locked_and_receivable_excluded_from_budget_and_new_shares_not_sold(self):
        book=Book(np.zeros(3),shares=np.array([2000.,0.,0.,0.]),
                  receivable=np.array([0.,0.,500.]),locked=np.array([0.,0.,500.]))
        p=np.array([5.,2.,2.,100.])
        plan,_=external_plan(book,p,np.array([.5,0.,.5]),BASE_FEES,np.zeros(4))
        np.testing.assert_array_equal(plan.quantity,book.shares)
        self.assertEqual(book.module_values(p).sum(),11000.)

    def test_waiting_reopen_and_replay(self):
        frame,t,a,o=simulate('E',30000,'fault',self.p)
        self.assertEqual([x['i'] for x in o if x['status']=='waiting_untradable'],[6,7])
        self.assertFalse(any(x['i'] in (6,7) for x in t))
        self.assertTrue(frame.bond_observed_open.iloc[6:8].isna().all())
        self.assertEqual(frame.bond_valuation.iloc[5],frame.bond_valuation.iloc[7])
        expected=frame.shares_bond.iloc[7]*(frame.open_bond.iloc[8]-frame.close_bond.iloc[7])
        expected+=frame.shares_bond.iloc[8]*(frame.close_bond.iloc[8]-frame.open_bond.iloc[8])
        self.assertAlmostEqual(frame.pnl_bond.iloc[8],expected)
        self.assertLess(independent_replay(frame,t,a),MONEY_TOL)

    def test_expiry_and_cutoff(self):
        intent=Intent(5,8)
        self.assertFalse(intent.expired(12))
        self.assertTrue(intent.expired(13))
        _,_,_,result=simulate('E',30000,'fault',self.p,length=7)
        self.assertEqual(result[-1]['status'],'open_at_cutoff')
        self.assertIsNone(result[-1]['first_attempt'])


if __name__=='__main__':
    unittest.main(verbosity=2)
