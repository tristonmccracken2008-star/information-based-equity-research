# Information-Based Equity Research

This repository accompanies my working paper, [*Can Public Information Generate Profitable Trading Strategies? Evidence from Small-Account Systematic Equity Trading*](paper/Information-Based-Trading-Paper.pdf) (December 2026).

Triston Mccracken, undergraduate student, University of Chicago

The paper investigates whether publicly available information, such as SEC filings and reported financial figures, can be used to generate trading profits in the U.S. equity market after accounting for execution costs and limited capital. I tested 115 signals within 166 registered experiments, using data from 2016 through September 2026. Of these, 84 were rejected. The strongest usable signal, based on corporate insider purchases, passed its historical validation test, but its measured advantage disappears if each side of a trade costs an additional 0.25%.

All results are historical simulations. No realized trading profit is claimed, and nothing here is investment advice.

## Method

- **Timing.** A trade may only use information that was already public. For many of the strategies, entry is the next eligible opening auction after the filing was accepted by the SEC.
- **Separate periods.** Rules were generally developed on data from 2021 through September 2026. Selected rules were then fixed and tested on 2016 through 2020. This is a historical holdout, not a forward test, and several rules used the same holdout period.
- **Costs.** Each side of a trade pays an assumed baseline cost, plus estimated market impact for most strategies. Results are repeated with higher costs.
- **Statistics.** Trades are averaged by entry day before calculating t-statistics. Certain formal tests use the Holm correction. About 10,000 parameter combinations were examined, so results from the development period alone are weak evidence.
- **Limited capital.** An account simulator allocates a fixed number of positions between strategies, using whole shares and no borrowing.

[docs/METHODOLOGY.md](docs/METHODOLOGY.md) connects these steps to the code.

## Findings

| Strategy | Information | Evidence |
|---|---|---|
| N3 | Insider purchases | Passed its formal historical test; sensitive to costs and to a small number of strong days |
| CFJ2 | Increase in operating cash flow | The original rule narrowly failed its formal test; the corrected version has not been independently validated |
| SDX | Special dividends | Passed its original test, but became much weaker after an audit of trading costs |
| NIGHT2 | Price and volume, not public information | Included for comparison only; failed one of its requirements |

**Predictive value did not establish profitability.** The table shows the average N3 return relative to the Russell 2000 ETF (IWM) per entry day, using up to four stocks a day.

| N3 | 2016–2020 | 2021–Sep. 2026 |
|---|---|---|
| Original cost model | +0.45% (t = 4.3) | +0.39% (t = 4.1) |
| Standardized baseline costs | +0.25% (t = 2.4) | +0.21% (t = 2.2) |
| Standardized, excluding the 10 best days | +0.08% (t ≈ 1.0) | +0.09% (t ≈ 1.0) |
| Original cost model plus 0.25% per side | −0.05% (t = −0.5) | −0.11% (t = −1.2) |

**Most signals were rejected.** None of the ten signals based on linked companies was retained, and none of the ten based on government and other outside sources.

![Outcomes of 115 signals and tests by category](figures/fig3_outcomes.png)

**Results depend on costs and account size.** The table shows simulated profit per year with standardized baseline costs. Percentage returns generally fall as the account grows.

| Starting capital | N3 | CFJ2 | SDX | N3, CFJ2 and SDX | All four |
|---|---|---|---|---|---|
| $1,000 | $456 | $525 | $179 | $470 | $598 |
| $5,000 | $1,475 | $1,863 | $525 | $1,535 | $1,756 |
| $25,000 | $3,280 | $4,423 | $970 | $6,009 | $6,482 |

These accounts use historical periods that had already been examined, so they are exploratory. CFJ2 does not pay a separate market-impact charge, which may favor it. The account with all four strategies had within-year drawdowns of 44% at $1,000 and 49% at $5,000.

![Simulated annual profit with additional execution costs](figures/fig4_cost_sensitivity.png)

## Limitations

- Execution costs were assumed, not measured. In the first paper-trading session for N3, seven of nine opening orders received no shares and two were partially filled.
- The holdout period was used for several rules and is not an untouched sample for the project as a whole.
- Some companies are missing from the price data. A follow-up study reduced this uncertainty but did not remove it.
- Benchmark-adjusted returns do not control for every source of risk, such as size, volatility and liquidity.
- Taxes and interest on idle cash are not included.

Section 9 of the paper discusses these further.

## Repository contents

| Path | Contents |
|---|---|
| [`paper/`](paper/) | Working paper |
| [`research/`](research/) | Cost model, statistical tools and account simulator |
| [`results/`](results/) | Summary data behind the tables and figures |
| [`figures/`](figures/) | Figures 2 to 7, rebuilt from `results/` |
| [`examples/`](examples/) | Worked examples from the paper and a simulation with made-up prices |
| [`monitor/`](monitor/) | Selected code from a system that monitors SEC filings and handles orders |
| [`scripts/`](scripts/), [`tests/`](tests/) | Figure builder, comparison of the paper with the data files, and tests |

The filing monitor is a separate engineering project. I built it to follow filings about one pending merger, the proposed acquisition of GoPro. It is not the source of the results in the paper. Its [README](monitor/README.md) explains what is included.

## Running the code

The code is written for Python 3.11 or later and was tested with Python 3.14. Only the figures need an additional package.

```bash
python3 -m unittest                       # tests, using local servers only
python3 -m examples.paper_examples        # worked examples from the paper
python3 -m examples.synthetic_market      # simulator with made-up prices
python3 -m scripts.check_tables           # compares the paper's tables with results/
python3 -m monitor.demo                   # one invented filing, from publication to a mock order
```

```bash
python3 -m pip install -r requirements.txt
python3 -m scripts.make_figures
```

The historical results cannot be recomputed from this repository alone, because the market data may not be redistributed. [docs/REPRODUCTION.md](docs/REPRODUCTION.md) explains what can and cannot be reproduced.

## AI assistance

I established the research objectives, directed the investigation, and participated in designing the experiments and interpreting their results. Claude Code assisted with implementation, backtesting, statistical analysis, and figures. I wrote the initial sections, and ChatGPT assisted with drafting and revising the manuscript. I take responsibility for the research decisions and conclusions.

## Rights

No license is granted for reuse. The code uses the Python standard library, and Matplotlib for the figures. No third-party code or market data is included.
