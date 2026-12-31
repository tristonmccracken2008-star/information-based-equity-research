import unittest

from research.costs import cost_per_side, net_return, standardized_baseline
from research.simulator import Ledger, Position, Signal, allocate, simulate
from research.statistics import daily_t, expected_best_t, holm, max_drawdown, paired_difference

DAYS = ["d1", "d2", "d3", "d4"]
PRIORITY = {"A": 0, "B": 1, "N": 2}


def signal(strategy="A", symbol="X", entry=("d1", "open"), exit_=("d2", "close"), price=10.0, out=11.0,
           max_usd=1e9, limit=None):
    return Signal(strategy, symbol, *entry, *exit_, price, (0,), max_usd, price, out, 0.0, 0.0, limit)


class Costs(unittest.TestCase):
    def test_worked_example_in_section_6_1(self):
        self.assertAlmostEqual(cost_per_side(234, 4.17e6, 0.0142, 29), 0.00211, 5)

    def test_tier_boundaries_and_minimum_per_share(self):
        self.assertEqual([standardized_baseline(v, 100) for v in (999_999, 1e6, 5e6, 25e6)],
                         [0.004, 0.002, 0.001, 0.0005])
        self.assertEqual(standardized_baseline(1e9, 1.0), 0.005)

    def test_costs_reduce_the_return_on_both_sides(self):
        self.assertAlmostEqual(net_return(10, 10.5, 0, 0), 0.05)
        self.assertAlmostEqual(net_return(10, 10, 0.01, 0.01), 0.99 / 1.01 - 1)


class Statistics(unittest.TestCase):
    def test_holm_example_in_figure_1(self):
        self.assertEqual(holm([0.002, 0.006, 0.018, 0.020, 0.022, 0.040]), [True, True, False, False, False, False])

    def test_holm_keeps_the_input_order(self):
        self.assertEqual(holm([0.04, 0.001, 0.03]), [False, True, False])

    def test_repeated_trades_on_one_day_add_no_observations(self):
        trades = [(day, value) for day, value in enumerate((0.01, -0.005, 0.02, 0.0)) for _ in range(50)]
        mean, t, days = daily_t(trades)
        self.assertEqual(days, 4)
        self.assertLess(t, 2)

    def test_best_result_by_chance_grows_with_the_number_of_tries(self):
        self.assertAlmostEqual(expected_best_t(1000), 3.26, 1)
        self.assertLess(expected_best_t(100), expected_best_t(10_000))

    def test_drawdown_and_paired_difference(self):
        self.assertAlmostEqual(max_drawdown([110, 55, 120], 100), 0.5)
        mean, low, high = paired_difference([1.0] * 250, [2.0] * 250)
        self.assertEqual((mean, round(low), round(high)), (252, 252, 252))


class Simulator(unittest.TestCase):
    def test_never_spends_more_than_the_account_holds(self):
        run = simulate([signal(symbol=s) for s in "ABCDEFG"], DAYS, 1000, 4, {"A": 1}, PRIORITY)
        self.assertEqual(len(run["trades"]), 4)
        self.assertLessEqual(sum(t["cost"] for t in run["trades"]), 1000)

    def test_sale_cannot_fund_a_purchase_in_the_same_or_next_auction_of_the_day(self):
        first = signal("N", "X", ("d1", "close"), ("d2", "open"))
        same_auction = signal("A", "Y", ("d2", "open"), ("d3", "close"))
        same_day = signal("A", "Y", ("d2", "close"), ("d3", "close"))
        next_day = signal("A", "Y", ("d3", "open"), ("d3", "close"))
        for second, trades in ((same_auction, 1), (same_day, 1), (next_day, 2)):
            run = simulate([first, second], DAYS, 100, 1, {"A": 1, "N": 1}, PRIORITY)
            self.assertEqual(len(run["trades"]), trades)

    def test_ledger_refuses_to_overspend(self):
        ledger = Ledger(100)
        ledger.buy(60)
        ledger.sell(70)
        self.assertEqual(ledger.available, 40)
        ledger.new_session()
        self.assertEqual(ledger.available, 110)
        with self.assertRaises(ValueError):
            ledger.buy(111)

    def test_priority_caps_and_one_strategy_per_stock(self):
        signals = [signal("B", "P"), signal("B", "Q"), signal("A", "R"), signal("A", "P")]
        chosen = allocate(signals, [], 1000, 250, 4, {"A": 1, "B": 0.25}, PRIORITY)
        self.assertEqual([(s.strategy, s.symbol) for s, _ in chosen], [("A", "P"), ("A", "R"), ("B", "Q")])
        held = [Position(signal("B", "Z"), 1, 10.0)]
        self.assertEqual(allocate(signals, held, 1000, 250, 4, {"B": 0.25}, PRIORITY), [])

    def test_order_size_and_price_limit(self):
        self.assertEqual(allocate([signal(max_usd=52)], [], 1000, 1000, 1, {"A": 1}, PRIORITY)[0][1], 5)
        self.assertEqual(simulate([signal(limit=9.5)], DAYS, 100, 1, {"A": 1}, PRIORITY)["trades"], [])

    def test_profit_equals_the_change_in_equity(self):
        run = simulate([signal(), signal("B", "Y", ("d2", "open"), ("d3", "open"), out=8.0)], DAYS, 1000, 2,
                       {"A": 1, "B": 1}, PRIORITY)
        self.assertAlmostEqual(run["equity"][-1] - 1000, sum(t["profit"] for t in run["trades"]))
        self.assertAlmostEqual(sum(run["daily_profit"]), run["equity"][-1] - 1000)


if __name__ == "__main__":
    unittest.main()
