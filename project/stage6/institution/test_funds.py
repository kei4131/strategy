import unittest
from copy import deepcopy

from funds import Ledger, distribution, emergency, release_review


class Verification(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger({'A': 10000, 'B': 5000}, {('A', 'living'): 6000,
                            ('A', 'reserve'): 4000, ('B', 'investment'): 5000})

    def test_distribution_priority_and_conservation(self):
        for income in (0, 1, 4000, 9999, 10000, 15000):
            d = distribution(income, 6000, 4000, 10000, 10000)
            self.assertEqual(sum(d.values()), income)
            self.assertTrue(all(v >= 0 for v in d.values()))
            if d['reserve']:
                self.assertEqual(d['living']+6000, 10000)
            if d['investment']:
                self.assertEqual(d['reserve']+4000, 10000)

    def test_planned_spending_follows_necessary_reserve(self):
        d = distribution(5000, 9000, 4000, 10000, 10000, planned_spending=2000)
        self.assertEqual(d, dict(living=1000, reserve=4000, planned_spending=0, investment=0))
        self.assertEqual(sum(d.values()), 5000)
        d = distribution(9000, 9000, 4000, 10000, 10000, planned_spending=2000)
        self.assertEqual(d, dict(living=1000, reserve=6000, planned_spending=2000, investment=0))
        self.assertEqual(sum(d.values()), 9000)

    def test_planned_spending_is_budget_line_not_pool(self):
        # Match the proposal's stated 9,000/10,000 starting balances exactly.
        ledger = Ledger({'A': 19000, 'B': 5000}, {('A', 'living'): 9000,
                        ('A', 'reserve'): 10000, ('B', 'investment'): 5000})
        d = distribution(5000, 9000, 10000, 10000, 10000, planned_spending=2000)
        self.assertEqual(d, dict(living=1000, reserve=0, planned_spending=2000, investment=2000))
        self.assertNotIn('planned_spending', ('living', 'reserve', 'investment'))
        self.assertEqual(distribution(2500, 9000, 8000, 10000, 10000, planned_spending=2000),
                         dict(living=1000, reserve=1500, planned_spending=0, investment=0))
        for name, amount in d.items():
            pool = 'living' if name == 'planned_spending' else name
            ledger.post(name, 'income', amount, account='A', pool=pool)
        self.assertEqual(sum(ledger.accounts.values()), 29000)
        self.assertEqual(ledger.accounts['A'], 24000)
        self.assertEqual(ledger.total('living'), 12000)
        self.assertEqual(ledger.total('reserve'), 10000)
        self.assertEqual(ledger.total('investment'), 7000)
        self.assertEqual({pool for _, pool in ledger.allocations}, {'living', 'reserve', 'investment'})
        self.assertEqual([event['id'] for event in ledger.events if event['pool'] == 'living'],
                         ['living', 'planned_spending'])

    def test_same_account_many_pools_and_inverse(self):
        self.ledger.post('1', 'account_transfer', 1000, account='A', pool='reserve', destination='B')
        self.assertEqual(sum(self.ledger.accounts.values()), 15000)
        self.assertEqual(self.ledger.total('reserve'), 4000)
        self.assertEqual(self.ledger.allocations[('B', 'reserve')], 1000)

    def test_confirmed_proposal_posts_only_the_external_amount(self):
        suggestion = distribution(15000, 6000, 4000, 10000, 10000)
        for pool, amount in suggestion.items():
            if pool != 'planned_spending':
                self.ledger.post('confirmed_' + pool, 'income', amount, account='A', pool=pool)
        self.assertEqual(sum(self.ledger.accounts.values()), 30000)
        self.assertEqual([self.ledger.total(pool) for pool in ('living', 'reserve', 'investment')],
                         [10000, 10000, 10000])

    def test_external_spend_and_internal_pool_transfer_have_distinct_totals(self):
        self.ledger.post('move', 'pool_transfer', 1000, account='B', pool='investment', destination='living')
        self.assertEqual(sum(self.ledger.accounts.values()), 15000)
        self.ledger.post('paid', 'spend', 1000, account='B', pool='living')
        self.assertEqual(sum(self.ledger.accounts.values()), 14000)
        self.assertEqual(self.ledger.capital, 4000)

    def test_separate_return_and_capital(self):
        self.ledger.post('1', 'reserve_return', 100, account='A', pool='reserve')
        self.ledger.post('2', 'investment_return', 200, account='B', pool='investment')
        self.assertEqual(self.ledger.capital, 5000)
        self.assertEqual(self.ledger.earnings, {'reserve': 100, 'investment': 200})
        self.ledger.post('3', 'pool_transfer', 1000, account='B', pool='investment', destination='living')
        self.assertEqual(self.ledger.capital, 4000)
        self.assertEqual(self.ledger.total('investment'), 4200)

    def test_atomic_failure_and_duplicate(self):
        for kind, amount, kwargs in [('spend', 6001, {}), ('income', -1, {}),
                                    ('reserve_return', 100, {'pool': 'living'})]:
            before = deepcopy(self.ledger.__dict__)
            with self.assertRaises(ValueError):
                self.ledger.post('bad', kind, amount, account='A', **({'pool': 'living'} | kwargs))
            self.assertEqual(before, self.ledger.__dict__)
        self.ledger.post('one', 'income', 100, account='A', pool='living')
        before = deepcopy(self.ledger.__dict__)
        with self.assertRaises(ValueError):
            self.ledger.post('one', 'income', 100, account='A', pool='living')
        self.assertEqual(before, self.ledger.__dict__)

    def test_invalid_schema_and_amounts(self):
        for value in (True, 1.5, float('nan'), -1):
            with self.assertRaises(ValueError):
                distribution(value, 0, 0, 1, 1)
        with self.assertRaises(ValueError):
            Ledger({'A': 100}, {('A', 'living'): 100, ('A', 'reserve'): 100})

    def test_no_invented_release_or_emergency(self):
        self.assertEqual(release_review(200, 100)['executed'], 0)
        self.assertEqual(emergency(1000, 100, 200, 400)['investment_shortfall'], 300)
        self.assertEqual(emergency(1000, 100, 200, 900, assessed=True)['status'], 'pending_execution_details')


if __name__ == '__main__':
    unittest.main(verbosity=2)
