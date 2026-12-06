import unittest

import pandas as pd

from run import inventory, lot_example, metrics


class FoundationTests(unittest.TestCase):
    def test_inventory_keeps_bad_and_duplicate_rows_visible(self):
        f = pd.DataFrame(dict(date=["2020-01-01", "2020-01-01", "bad"], close=[1, 2, 3]))
        x = inventory(f)
        self.assertEqual((x["valid_rows"], x["invalid_rows"], x["duplicate_valid_dates"]), (2, 1, 1))

    def test_drawdown(self):
        x = metrics(pd.Series([0.1, -0.2, 0.1]))
        self.assertAlmostEqual(x["max_drawdown"], -0.2)

    def test_lot_floor_and_budget(self):
        self.assertFalse(lot_example(100, 10000)["one_lot_feasible"])
        self.assertEqual(lot_example(1, 1000)["one_lot_commission"], 5)


if __name__ == "__main__":
    unittest.main()
