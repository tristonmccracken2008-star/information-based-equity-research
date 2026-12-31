"""Execution cost model from Section 4.3 and Section 6.1 of the paper.

Costs are proportional and charged on each side of a trade. None of these values were measured from
real orders; they are assumptions, and the results are sensitive to them.
"""
from __future__ import annotations

import math

# Table 8: standardized baseline by recent average daily dollar volume.
BASELINE_TIERS = ((1e6, 0.0040), (5e6, 0.0020), (25e6, 0.0010), (math.inf, 0.0005))
MIN_COST_PER_SHARE = 0.005


def standardized_baseline(daily_dollar_volume: float, price: float) -> float:
    """Baseline cost per side, at least half a cent per share."""
    tier = next(cost for upper, cost in BASELINE_TIERS if daily_dollar_volume < upper)
    return max(tier, MIN_COST_PER_SHARE / price)


def market_impact(order_value: float, daily_dollar_volume: float, daily_move: float) -> float:
    """Square-root impact: typical daily price move times sqrt(order value / daily dollar volume)."""
    return daily_move * math.sqrt(max(order_value, 0.0) / daily_dollar_volume)


def cost_per_side(order_value: float, daily_dollar_volume: float, daily_move: float, price: float) -> float:
    """Equation (6) with the standardized baseline."""
    return (standardized_baseline(daily_dollar_volume, price)
            + market_impact(order_value, daily_dollar_volume, daily_move))


def net_return(entry: float, exit_: float, entry_cost: float, exit_cost: float) -> float:
    """Return of a long trade after moving both prices against the trader, Equations (7) and (8)."""
    return exit_ * (1 - exit_cost) / (entry * (1 + entry_cost)) - 1
