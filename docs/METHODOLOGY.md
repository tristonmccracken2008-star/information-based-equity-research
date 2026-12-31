# Methodology and code

This page connects the method described in the paper to the code in this repository. Section and equation numbers refer to the [paper](../paper/Information-Based-Trading-Paper.pdf).

| Step | Paper | Code |
|---|---|---|
| Baseline cost and market impact | Sections 4.3 and 6.1, Equation 6, Table 8 | [`research/costs.py`](../research/costs.py) |
| Return after costs | Equations 7 and 8 | `net_return` in [`research/costs.py`](../research/costs.py) |
| t-statistic by entry day | Section 4.4 | `daily_t` in [`research/statistics.py`](../research/statistics.py) |
| Holm correction | Section 4.5, Equation 13, Figure 1 | `holm` in [`research/statistics.py`](../research/statistics.py) |
| Block-bootstrap ranges and paired comparison | Section 7.4, Equation 21 | `annualized_range` and `paired_difference` in [`research/statistics.py`](../research/statistics.py) |
| Sharpe ratio and drawdown | Section 7.3, Equations 19 and 20 | [`research/statistics.py`](../research/statistics.py) |
| Capital allocation and settlement | Section 7.1, Equation 18 | [`research/simulator.py`](../research/simulator.py) |

## Order of events in the simulator

1. Cash from the previous session's sales becomes available.
2. At the opening auction, the allocator chooses purchases using available cash only. Positions due for sale are then sold.
3. The same happens at the closing auction.
4. The account is valued at the end of the session.

The allocator does not use the entry or exit price of a trade. It works with the last price known before the order. A purchase at a price above the order's limit does not take place.

## Validation

A rule considered promising on the development period was fixed in writing, together with its performance measure and its acceptance criteria, before it was evaluated on the earlier period. An audit found one exception, a rejected experiment whose file was edited after it had been fixed (Section 8 of the paper). The performance measure differs between tests. For N3, the formal test measured simulated dollars after costs in a $250 account with one position. The benchmark-adjusted returns shown in the README come from a later, separate comparison.

A formal test limits the number of chances a rule has to succeed. It does not make the holdout period new again for the next rule, which is why the paper describes the portfolio results as exploratory.

## Differences from the original code

The original research code consists of many experiment scripts that depend on licensed data. The modules here were rewritten for readability. The simulator was compared with the original account engine on 300 randomly generated markets, and account values and the number of trades agreed in every case. The rules of individual strategies are described in the paper and are not implemented here.
