"""Statistical tools described in Sections 4.4, 4.5 and 7.4 of the paper."""
from __future__ import annotations

import collections
import math
import random
import statistics as st
from statistics import NormalDist

SESSIONS_PER_YEAR = 252
BLOCK = 10                      # sessions per bootstrap block, about two weeks


def daily_t(trades):
    """Mean and t-statistic after averaging trades by entry day.

    trades: iterable of (day, return). Trades entered on the same day share market conditions, so each
    day counts as one observation. Returns (mean, t, number of days).
    """
    by_day = collections.defaultdict(list)
    for day, value in trades:
        by_day[day].append(value)
    means = [st.mean(values) for values in by_day.values()]
    mean = st.mean(means)
    return mean, mean / (st.stdev(means) / math.sqrt(len(means))), len(means)


def holm(p_values, alpha=0.05):
    """Holm (1979) step-down procedure. Returns a list of booleans: reject or not, in the input order."""
    m = len(p_values)
    reject = [False] * m
    for k, i in enumerate(sorted(range(m), key=lambda i: p_values[i])):
        if p_values[i] > alpha / (m - k):
            break
        reject[i] = True
    return reject


def expected_best_t(tries: int) -> float:
    """Approximate expected maximum t-statistic among independent signals with no predictive value."""
    quantile, gamma = NormalDist().inv_cdf, 0.5772156649
    return (1 - gamma) * quantile(1 - 1 / tries) + gamma * quantile(1 - 1 / (tries * math.e))


def annualized_range(daily_profit, samples=2000, seed=3):
    """95% block-bootstrap range of annualized profit."""
    years = len(daily_profit) / SESSIONS_PER_YEAR
    blocks = [sum(daily_profit[i:i + BLOCK]) for i in range(0, len(daily_profit), BLOCK)]
    rng = random.Random(seed)
    totals = sorted(sum(rng.choices(blocks, k=len(blocks))) / years for _ in range(samples))
    tail = round(samples * 0.025)
    return totals[tail], totals[samples - tail - 1]


def paired_difference(first, second, samples=2000, seed=3):
    """Annualized profit of `second` minus `first`, with a paired block-bootstrap range (Equation 21)."""
    difference = [b - a for a, b in zip(first, second, strict=True)]
    low, high = annualized_range(difference, samples, seed)
    return sum(difference) / (len(difference) / SESSIONS_PER_YEAR), low, high


def sharpe(daily_profit):
    """Annualized Sharpe ratio of daily changes with a zero risk-free rate."""
    deviation = st.pstdev(daily_profit)
    return st.mean(daily_profit) / deviation * math.sqrt(SESSIONS_PER_YEAR) if deviation else 0.0


def max_drawdown(equity, start):
    """Largest fall from a previous peak, as a fraction of that peak."""
    peak, worst = start, 0.0
    for value in equity:
        peak = max(peak, value)
        worst = max(worst, 1 - value / peak)
    return worst
