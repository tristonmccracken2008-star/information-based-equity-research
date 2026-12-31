# Reproduction and data

## What can be reproduced

| Item | From this repository | Command |
|---|---|---|
| Worked cost example (Section 6.1) and Holm example (Figure 1) | Yes | `python3 -m examples.paper_examples` |
| Figures 2 to 7 | Yes, from summary data | `python3 -m scripts.make_figures` |
| Tables 3, 5, 7, 9, 11, 12 and 13 | Compared with summary data, not recomputed | `python3 -m scripts.check_tables` |
| Simulator and statistics | Yes, on made-up prices | `python3 -m examples.synthetic_market` |
| Table 6, Table A1 and the results of individual experiments | No | |
| Figures A1 and A2 | No, they need daily account values | |
| Historical trades and returns | No, they need market data and the original scripts | |

`check_tables` confirms that the numbers printed in the paper agree with the data files. It is not independent evidence that the results are correct. The rebuilt figures use the same values as the figures in the paper, with small differences in labels and layout.

## Data sources

- **Prices, volumes, quotes and auctions:** Alpaca's market data service. This data is subject to the provider's terms and is not included.
- **Filings and reported financial figures:** [SEC EDGAR](https://www.sec.gov/search-filings), which is public.

A reader with access to comparable data could test the N3, CFJ2 and SDX rules from their descriptions in Section 5 of the paper. Exact agreement is unlikely, because results also depend on data corrections, missing companies and additional filters.

## Files in `results/`

| File | Contents |
|---|---|
| `experiments.csv` | All 166 registered experiments with category, kind, outcome and main reason. The 115 signals and tests have the kind `signal` or `one-time` |
| `signal_results.csv` | Average net return relative to IWM per entry day, for N3, CFJ2 and SDX |
| `n3_rank.csv` | The same measure for N3 by number of signals used |
| `portfolio.csv` | Simulated accounts by starting capital, strategy and cost assumption, with 95% bootstrap ranges |
| `yearly.csv` | Profit, return and drawdown for each calendar year, standardized baseline costs |
| `benchmarks.csv` | Yearly price returns and drawdowns of SPY and IWM, excluding dividends |

The year 2026 ends in September. In the cost columns, `own` is each strategy's original cost model and `standardized` is the common baseline from Table 8, called "equal costs" in some of the paper's figures. It is not identical for every strategy: CFJ2 pays no separate market-impact charge.

## Relation to the paper

Appendix B of the paper refers to files in my private research repository. This repository is a selected version of that work, prepared after the paper. Experiment numbers such as E30 refer to the same experiments as in `experiments.csv`.
