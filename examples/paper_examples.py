"""Recomputes the worked examples in the paper. Run from the repository root:

    python3 -m examples.paper_examples
"""
from research.costs import cost_per_side, market_impact, standardized_baseline
from research.statistics import expected_best_t, holm


def main():
    volume, order, price, move = 4.17e6, 234, 29, 0.0142
    print("Section 6.1, one order of $234 in a stock trading $4.17 million a day")
    print(f"  standardized baseline  {standardized_baseline(volume, price):.3%} per side")
    print(f"  market impact          {market_impact(order, volume, move):.3%} per side")
    print(f"  total                  {cost_per_side(order, volume, move, price):.3%} per side")

    p_values = [0.002, 0.006, 0.018, 0.020, 0.022, 0.040]
    print("\nFigure 1, Holm correction at an overall 5% level")
    for p, rejected in zip(p_values, holm(p_values)):
        print(f"  p = {p:.3f}  {'reject' if rejected else 'not rejected'}")

    print("\nSection 4.5, false positives")
    print(f"  1,000 signals without predictive value at a 5% level: about {1000 * 0.05:.0f} appear significant")
    print(f"  expected best t-statistic among 10,000 independent ones: {expected_best_t(10_000):.1f}")


if __name__ == "__main__":
    main()
