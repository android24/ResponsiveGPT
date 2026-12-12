from decimal import Decimal as D
import unittest

from price import cost, envelope


class TestEstimate(unittest.TestCase):
    rates = (D("1.75"), D("0.175"), D("14"))

    def test_cache_is_subset_not_extra(self):
        bill = cost(dict(prompt=2_000_000, cached_prompt=1_000_000, completion=1_000_000), self.rates)
        self.assertEqual(bill, D("15.925"))
        with self.assertRaises(ValueError):
            cost(dict(prompt=5, cached_prompt=6, completion=1), self.rates)

    def test_only_metered_counts_are_priced(self):
        bill = cost(dict(prompt=799585, cached_prompt=0, completion=58689,
                         local_reserve=183156, other_reserve=19629), self.rates)
        self.assertEqual(bill, D("2.22091975"))

    def test_independent_cost_bound_and_round_up(self):
        # Start with all input, then replace at most A * O tokens at the output premium.
        exact = 10 * self.rates[0] + D("6.144") * (self.rates[2] - self.rates[0])
        v = envelope(10_000_000, 3000, 2048, self.rates)
        self.assertTrue(v - D(".01") < exact <= v)
        self.assertEqual(v, D("92.77"))
        self.assertEqual(envelope(1_000_000, 1000, 2048, self.rates), D("14.00"))
