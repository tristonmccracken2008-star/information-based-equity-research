"""Compares numbers printed in the paper with the files in results/.

    python3 -m scripts.check_tables

This confirms that the paper and the data files agree. It does not recompute the results from market data, which
is not included in the repository.
"""
import collections
import csv
import statistics
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"
OLD, NEW = "2016-2020", "2021-Sep 2026"
CAPITAL = ("250", "500", "1000", "2500", "5000", "10000", "25000")
INFORMATION = "Three information strategies"

TABLE_3 = {                     # cost view: net benchmark-adjusted return in % and t, for both periods
    "own": (0.45, 4.3, 0.39, 4.1),
    "standardized": (0.25, 2.4, 0.21, 2.2),
    "own + 0.25% per side": (-0.05, -0.5, -0.11, -1.2),
}
TABLE_3_WITHOUT_BEST = (0.08, 1.0, 0.09, 1.0)               # t is printed as approximately 1.0
TABLE_5 = {
    "standardized": (1.60, 4.4, 1.75, 4.7),
    "own + 0.25% per side": (1.09, 3.0, 1.24, 3.4),
}
TABLE_5_WITHOUT_BEST = (1.01, 3.2, 1.08, 3.7)
TABLE_7 = {                     # tested, rejected
    "Merger news and pending deals": (14, 7),
    "Insider purchases (Form 4)": (29, 17),
    "Other SEC filings and company events": (26, 23),
    "Reported financial figures and earnings": (10, 8),
    "Linked companies (rivals, suppliers, owners)": (10, 10),
    "Government, agency and other outside sources": (10, 10),
    "Public attention and famous people": (4, 4),
    "Order flow and forced trading": (9, 4),
    "Short-side tests": (3, 1),
}
TABLE_9 = {                     # profit per year for $1,000 and $5,000
    ("N3", "own"): (667, 2133), ("N3", "standardized"): (456, 1475), ("N3", "own + 0.25% per side"): (155, -12),
    ("N3", "own + 0.50% per side"): (-300, -1937), ("CFJ2", "own"): (525, 1863),
    ("CFJ2", "own + 0.25% per side"): (412, 1423), ("CFJ2", "own + 0.50% per side"): (305, 977),
}
TABLE_11 = {
    "N3": (219, 324, 456, 858, 1475, 2050, 3280),
    "CFJ2": (187, 348, 525, 1013, 1863, 2456, 4423),
    "SDX": (42, 118, 179, 297, 525, 650, 970),
    "NIGHT2": (226, 300, 436, 764, 1171, 1472, 1798),
    INFORMATION: (219, 335, 470, 926, 1535, 2621, 6009),
    "All four": (219, 437, 598, 1093, 1756, 2929, 6482),
}
TABLE_12 = {                    # Sharpe ratio and maximum drawdown in %
    ("N3", "1000"): (1.24, 43), ("CFJ2", "1000"): (1.86, 54), ("SDX", "1000"): (1.07, 17),
    (INFORMATION, "1000"): (1.28, 45), ("All four", "1000"): (1.44, 44), ("N3", "5000"): (1.03, 48),
    ("CFJ2", "5000"): (1.78, 50), ("SDX", "5000"): (0.96, 13), (INFORMATION, "5000"): (1.06, 44),
    ("All four", "5000"): (1.16, 49),
}
TABLE_13 = {                    # difference to N3 and its range
    "500": (113, 16, 212), "1000": (141, 9, 293), "2500": (235, -19, 492), "5000": (282, -154, 720),
    "10000": (879, 229, 1583), "25000": (3202, 2003, 4489),
}

passed, failed = collections.Counter(), []


def read(name):
    with open(RESULTS / name, newline="") as f:
        return list(csv.DictReader(f))


def compare(table, label, printed, actual, digits=0):
    if abs(float(actual) - printed) <= 0.5 * 10 ** -digits + 1e-9:
        passed[table] += 1
    else:
        failed.append(f"{table}, {label}: paper {printed}, file {actual}")


def main():
    signals = {(r["period"], r["strategy"], r["cost_view"]): r for r in read("signal_results.csv")}
    for table, strategy, main_rows, without_best in (("Table 3", "N3", TABLE_3, TABLE_3_WITHOUT_BEST),
                                                     ("Table 5", "CFJ2", TABLE_5, TABLE_5_WITHOUT_BEST)):
        for view, printed in main_rows.items():
            for i, period in enumerate((OLD, NEW)):
                row = signals[period, strategy, view]
                compare(table, f"{view}, {period}", printed[2 * i], row["net_excess_pct"], 2)
                compare(table, f"{view}, {period}, t", printed[2 * i + 1], row["t"], 1)
        for i, period in enumerate((OLD, NEW)):
            row = signals[period, strategy, "standardized"]
            compare(table, f"without best days, {period}", without_best[2 * i], row["excluding_10_best_days_pct"], 2)
            compare(table, f"without best days, {period}, t", without_best[2 * i + 1], row["excluding_10_best_days_t"],
                    1 if strategy == "CFJ2" else 0)
    for period, trades, days in ((OLD, 3872, 1159), (NEW, 4549, 1357)):
        compare("Table 3", f"trades, {period}", trades, signals[period, "N3", "own"]["trades"])
        compare("Table 3", f"days, {period}", days, signals[period, "N3", "own"]["days"])

    experiments = read("experiments.csv")
    tests = [r for r in experiments if r["kind"] in ("signal", "one-time")]
    compare("Table 7", "registered experiments", 166, len(experiments))
    compare("Table 7", "total tested", 115, len(tests))
    compare("Table 7", "total rejected", 84, sum(r["outcome"] == "rejected" for r in tests))
    for category, (tested, rejected) in TABLE_7.items():
        rows = [r for r in tests if r["category"] == category]
        compare("Table 7", f"{category}, tested", tested, len(rows))
        compare("Table 7", f"{category}, rejected", rejected, sum(r["outcome"] == "rejected" for r in rows))

    accounts = {(r["portfolio"], r["capital"], r["cost_view"]): r for r in read("portfolio.csv")}
    for (name, view), values in TABLE_9.items():
        for capital, printed in zip(("1000", "5000"), values):
            compare("Table 9", f"{name}, {view}, ${capital}", printed, accounts[name, capital, view]["profit_per_year"])
    for name, values in TABLE_11.items():
        for capital, printed in zip(CAPITAL, values):
            compare("Table 11", f"{name}, ${capital}", printed, accounts[name, capital, "standardized"]["profit_per_year"])
    for (name, capital), (ratio, drawdown) in TABLE_12.items():
        row = accounts[name, capital, "standardized"]
        compare("Table 12", f"{name}, ${capital}, Sharpe", ratio, row["sharpe"], 2)
        compare("Table 12", f"{name}, ${capital}, drawdown", drawdown, row["max_drawdown_pct"])
    for capital, values in TABLE_13.items():
        row = accounts["All four", capital, "standardized"]
        for column, printed in zip(("difference_to_n3", "difference_low", "difference_high"), values):
            compare("Table 13", f"${capital}, {column}", printed, row[column])

    funds = read("benchmarks.csv")
    spy = {r["year"]: float(r["price_return_pct"]) for r in funds if r["fund"] == "SPY"}
    account = {r["year"]: float(r["return_pct"]) for r in read("yearly.csv")
               if r["portfolio"] == "All four" and r["capital"] == "5000"}
    compare("Section 7.3", "average SPY return", 14, statistics.mean(spy.values()))
    compare("Section 7.3", "periods above SPY", 8, sum(account[y] > spy[y] for y in spy))
    compare("Section 7.3", "SPY drawdown", 34, max(float(r["max_drawdown_pct"]) for r in funds if r["fund"] == "SPY"))

    for table, count in passed.items():
        print(f"{table:12} {count:3d} values agree")
    print(f"{'Total':12} {sum(passed.values()):3d} agree, {len(failed)} differ")
    for line in failed:
        print("  " + line)
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
