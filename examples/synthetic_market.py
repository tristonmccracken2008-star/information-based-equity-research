"""Runs the simulator on made-up prices with a known answer. No real data or strategy is involved.

    python3 -m examples.synthetic_market

FREQUENT trades often for a small gain. RARE trades less often for a larger gain. The example shows how an
additional cost affects the two differently, and how they behave in one shared account.
"""
import random

from research.simulator import Signal, simulate
from research.statistics import annualized_range, max_drawdown, paired_difference, sharpe

STRATEGIES = {                  # average gain per trade, trades per day, sessions held
    "FREQUENT": (0.008, 1.2, 3),
    "RARE": (0.024, 0.3, 10),
}
PRIORITY = {"FREQUENT": 0, "RARE": 1}


def make_market(seed=1, sessions=1000):
    rng = random.Random(seed)
    days = [f"{i:05d}" for i in range(sessions)]
    signals = []
    for i, day in enumerate(days):
        market = [rng.gauss(0, 0.011) for _ in range(10)]
        for name, (gain, rate, hold) in STRATEGIES.items():
            count = int(rate) + (rng.random() < rate % 1)
            if i + hold > sessions:
                continue
            for j in range(count):
                price = round(rng.uniform(3, 60), 2)
                move = gain + sum(market[:hold]) + rng.gauss(0, 0.03 * hold ** 0.5)
                signals.append(Signal(name, f"{name[0]}{i}_{j}", day, "open", days[i + hold - 1], "close",
                                      price, (rng.random(),), 5000.0, price, max(0.05, price * (1 + move)),
                                      0.001, 0.001))
    return days, signals


def main():
    days, signals = make_market()
    results = {}
    print("Made-up market, $2,500 account, 6 slots\n")
    print(f"{'':12}{'extra cost':>11}{'profit/year':>13}{'95% range':>19}{'Sharpe':>8}{'drawdown':>10}")
    for label, caps in (("FREQUENT", {"FREQUENT": 1}), ("RARE", {"RARE": 1}), ("Both", {"FREQUENT": 1, "RARE": 0.5})):
        for extra in (0.0, 0.0025):
            run = simulate(signals, days, 2500, 6, caps, PRIORITY, extra)
            profit = run["daily_profit"]
            results[label, extra] = profit
            low, high = annualized_range(profit)
            print(f"{label:12}{extra:>11.2%}{sum(profit) / (len(days) / 252):>13,.0f}{f'{low:,.0f} to {high:,.0f}':>19}"
                  f"{sharpe(profit):>8.2f}{max_drawdown(run['equity'], 2500):>10.0%}")
    mean, low, high = paired_difference(results["FREQUENT", 0.0], results["Both", 0.0])
    print(f"\nBoth minus FREQUENT alone: {mean:,.0f} per year, 95% range {low:,.0f} to {high:,.0f}")


if __name__ == "__main__":
    main()
