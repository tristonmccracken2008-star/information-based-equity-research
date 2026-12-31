"""Rebuilds Figures 2 to 7 of the paper from the files in results/. Needs matplotlib.

    python3 -m scripts.make_figures
"""
import collections
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt                             # noqa: E402
from matplotlib.ticker import FuncFormatter                 # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
INK, MUTED, GRID, GRAY = "#191919", "#5f5f5f", "#e6e6e6", "#a8a8a8"
BLUE, ORANGE = "#257de0", "#f47230"
PORTFOLIOS = {                                              # label, color, marker
    "N3": ("N3 insider purchases", BLUE, "o"),
    "CFJ2": ("CFJ2 cash-flow jump", ORANGE, "s"),
    "SDX": ("SDX special dividends", "#00a383", "^"),
    "NIGHT2": ("NIGHT2 overnight", "#d99500", "D"),
    "All four": ("All four", INK, "v"),
}
CAPITAL = ("250", "500", "1000", "2500", "5000", "10000", "25000")
CAPITAL_LABELS = ("$250", "$500", "$1k", "$2.5k", "$5k", "$10k", "$25k")
DOLLARS = FuncFormatter(lambda v, _: f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}")
PERCENT = FuncFormatter(lambda v, _: f"{v:g}%")

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "axes.axisbelow": True, "axes.titlesize": 10, "axes.titlelocation": "left", "legend.frameon": False,
    "savefig.dpi": 150, "savefig.bbox": "tight"})


def read(name):
    with open(ROOT / "results" / name, newline="") as f:
        return list(csv.DictReader(f))


def save(figure, name):
    figure.tight_layout()
    figure.savefig(ROOT / "figures" / name, metadata={"Software": None})
    plt.close(figure)
    print(name)


def shared_legend(figure, axis):
    handles, labels = axis.get_legend_handles_labels()
    figure.legend(handles, labels, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 0), fontsize=9)


def lines(axis, x, values):
    for name, (label, color, marker) in PORTFOLIOS.items():
        axis.plot(x, values(name), color=color, lw=1.8, marker=marker, ms=4.5, label=label)


def rank():
    rows = {(r["period"], r["signals_used"]): float(r["net_excess_pct"]) for r in read("n3_rank.csv")}
    groups = ("best 1", "best 2", "best 4", "best 15", "rank 5 and lower")
    figure, axis = plt.subplots(figsize=(7, 3.8))
    for shift, period, label, color in ((-0.2, "2016-2020", "2016\u20132020", BLUE),
                                        (0.2, "2021-Sep 2026", "2021\u2013Sep. 2026", ORANGE)):
        bars = axis.bar([i + shift for i in range(5)], [rows[period, g] for g in groups], 0.37, color=color, label=label)
        axis.bar_label(bars, fmt="%.2f%%", fontsize=8.5, color=MUTED, padding=2)
    axis.set_xticks(range(5), [g.capitalize() for g in groups])
    axis.set_xlabel("N3 signals used per day")
    axis.set_ylabel("Net benchmark-adjusted return")
    axis.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.1f}%"))
    axis.grid(axis="x", visible=False)
    axis.legend()
    save(figure, "fig2_signal_rank.png")


def outcomes():
    kept = {"passed", "lead", "shadow", "survived"}
    count = collections.defaultdict(collections.Counter)
    for r in read("experiments.csv"):
        if r["kind"] in ("signal", "one-time"):
            group = "rejected" if r["outcome"] == "rejected" else "kept" if r["outcome"] in kept else "unclear"
            count[r["category"]][group] += 1
    order = sorted(count, key=lambda c: sum(count[c].values()))
    figure, axis = plt.subplots(figsize=(7.6, 3.9))
    left = [0] * len(order)
    for group, label, color, text in (("rejected", "Rejected", "#c4c4c4", INK),
                                      ("unclear", "Weakened, unclear or unfinished", ORANGE, INK),
                                      ("kept", "Passed, lead or watched", BLUE, "white")):
        values = [count[c][group] for c in order]
        axis.barh(range(len(order)), values, 0.65, left=left, color=color, edgecolor="white", label=label)
        for i, value in enumerate(values):
            if value:
                axis.text(left[i] + value / 2, i, value, ha="center", va="center", fontsize=8.5, color=text)
        left = [a + b for a, b in zip(left, values)]
    axis.set_yticks(range(len(order)), order)
    axis.set_xlabel("Signals and formal tests")
    axis.grid(axis="y", visible=False)
    axis.legend(loc="lower right", fontsize=8.5)
    save(figure, "fig3_outcomes.png")


def portfolio_figures():
    rows = {(r["capital"], r["portfolio"], r["cost_view"]): r for r in read("portfolio.csv")}

    figure, axes = plt.subplots(1, 2, figsize=(8.6, 3.8))
    views = ("own", "own + 0.10% per side", "own + 0.25% per side", "own + 0.50% per side")
    for axis, capital in zip(axes, ("1000", "5000")):
        lines(axis, (0, 0.10, 0.25, 0.50), lambda n: [float(rows[capital, n, v]["profit_per_year"]) for v in views])
        axis.axhline(0, color=MUTED, lw=0.8)
        axis.set_title(f"${int(capital):,} account")
        axis.set_xticks((0, 0.10, 0.25, 0.50), ("none", "0.10%", "0.25%", "0.50%"))
        axis.set_xlabel("Additional cost per side")
        axis.yaxis.set_major_formatter(DOLLARS)
    axes[0].set_ylabel("Simulated profit per year")
    shared_legend(figure, axes[0])
    save(figure, "fig4_cost_sensitivity.png")

    def by_size(column, scale=lambda value, capital: value):
        return lambda n: [scale(float(rows[c, n, "standardized"][column]), int(c)) for c in CAPITAL]

    figure, axes = plt.subplots(1, 2, figsize=(8.6, 3.8), sharey=True)
    lines(axes[0], range(7), by_size("profit_per_year", lambda value, capital: 100 * value / capital))
    lines(axes[1], range(7), by_size("max_drawdown_pct"))
    for axis, title in zip(axes, ("Annualized return on starting capital", "Maximum within-year drawdown")):
        axis.set_title(title)
        axis.set_ylim(0, 100)
        axis.set_xticks(range(7), CAPITAL_LABELS)
        axis.yaxis.set_major_formatter(PERCENT)
    shared_legend(figure, axes[0])
    save(figure, "fig5_account_size.png")

    figure, axes = plt.subplots(1, 2, figsize=(8.6, 3.8), sharey=True)
    lines(axes[0], range(7), by_size("invested_noon_pct"))
    lines(axes[1], range(7), by_size("invested_overnight_pct"))
    for axis, title in zip(axes, ("Capital invested at noon", "Capital invested overnight")):
        axis.set_title(title)
        axis.set_ylim(-3, 100)
        axis.set_xticks(range(7), CAPITAL_LABELS)
        axis.yaxis.set_major_formatter(PERCENT)
    shared_legend(figure, axes[0])
    save(figure, "fig7_capital_use.png")


def benchmarks():
    funds = {(r["fund"], r["year"]): float(r["price_return_pct"]) for r in read("benchmarks.csv")}
    account = {r["year"]: float(r["return_pct"]) for r in read("yearly.csv")
               if r["capital"] == "5000" and r["portfolio"] == "All four"}
    years = sorted(account)
    figure, axis = plt.subplots(figsize=(8.6, 3.8))
    series = (("All four strategies, $5,000 (simulated)", INK, account),
              ("SPY", GRAY, {y: funds["SPY", y] for y in years}),
              ("IWM", "#9cc3f0", {y: funds["IWM", y] for y in years}))
    for i, (label, color, values) in enumerate(series):
        axis.bar([x + (i - 1) * 0.27 for x in range(len(years))], [values[y] for y in years], 0.25, color=color, label=label)
    axis.axhline(0, color=MUTED, lw=0.8)
    axis.set_xticks(range(len(years)), years[:-1] + ["2026\n(to Sep.)"])
    axis.set_ylabel("Return, excluding dividends")
    axis.yaxis.set_major_formatter(PERCENT)
    axis.grid(axis="x", visible=False)
    axis.legend(fontsize=9)
    save(figure, "fig6_benchmarks.png")


if __name__ == "__main__":
    (ROOT / "figures").mkdir(exist_ok=True)
    rank()
    outcomes()
    portfolio_figures()
    benchmarks()
