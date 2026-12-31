"""Shared-account simulator described in Section 7.1 of the paper.

Strategies only supply signals. One allocator decides which signals receive money, using whole shares,
a fixed number of slots, no borrowing and no short selling. Cash from a sale becomes available in the
next session, so orders in the same auction can never fund one another.

This module contains no strategy rules, no price data, and no broker or network code.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PRICE_BUFFER = 1.03             # room for the price to move between sizing and the auction
MIN_ORDER_USD = 20.0


@dataclass(frozen=True)
class Signal:
    strategy: str
    symbol: str
    entry_day: str
    entry_auction: str          # "open" or "close"
    exit_day: str
    exit_auction: str
    reference_price: float      # last price known when the order is sized
    rank: tuple                 # lower values are preferred within a strategy
    max_usd: float              # liquidity limit for one order
    entry_price: float          # used by the simulator only, not by the allocator
    exit_price: float
    entry_cost: float           # proportional cost per side
    exit_cost: float
    limit_price: float | None = None
    marks: dict = field(default_factory=dict, compare=False, hash=False)   # closing price by day


@dataclass
class Position:
    signal: Signal
    shares: int
    cost: float


class Ledger:
    """Cash account with next-session settlement."""

    def __init__(self, cash: float):
        self.available = float(cash)
        self.unsettled = 0.0

    def new_session(self):
        self.available += self.unsettled
        self.unsettled = 0.0

    def buy(self, usd: float):
        if usd > self.available + 1e-6:
            raise ValueError("purchase exceeds available cash")
        self.available -= usd

    def sell(self, usd: float):
        self.unsettled += usd

    @property
    def total(self) -> float:
        return self.available + self.unsettled


def slot_cap(share: float, slots: int) -> int:
    return slots if share >= 1 else int(share * slots + 0.5)


def allocate(signals, held, cash, slot_usd, slots, caps, priority):
    """Choose orders for one auction. Returns [(signal, shares)].

    caps: strategy -> largest share of the slots it may use. priority: strategy -> order of preference.
    """
    orders, used = [], len(held)
    symbols = {p.signal.symbol for p in held}
    per_strategy = {}
    for p in held:
        per_strategy[p.signal.strategy] = per_strategy.get(p.signal.strategy, 0) + 1
    for s in sorted(signals, key=lambda s: (priority[s.strategy], s.rank, s.symbol)):
        if used >= slots or cash < MIN_ORDER_USD:
            break
        if s.symbol in symbols or per_strategy.get(s.strategy, 0) >= slot_cap(caps.get(s.strategy, 0.0), slots):
            continue
        shares = int(min(slot_usd, s.max_usd, cash) / PRICE_BUFFER / s.reference_price)
        if shares < 1:
            continue
        orders.append((s, shares))
        symbols.add(s.symbol)
        used += 1
        per_strategy[s.strategy] = per_strategy.get(s.strategy, 0) + 1
        cash -= shares * s.reference_price * PRICE_BUFFER
    return orders


def simulate(signals, days, capital, slots, caps, priority, extra_cost=0.0):
    """Run one account over `days`. `extra_cost` is added to every side, as in Section 6.2."""
    ledger, held, trades, equity, profit = Ledger(capital), [], [], [], []
    by_auction = {}
    for s in signals:
        by_auction.setdefault((s.entry_day, s.entry_auction), []).append(s)
    previous = float(capital)

    def buy(day, auction):
        bought = []
        candidates = by_auction.get((day, auction), ())
        for s, shares in allocate(candidates, held, ledger.available, capital / slots, slots, caps, priority):
            if s.limit_price is not None and s.entry_price > s.limit_price:
                continue                                    # a limit order above its price does not fill
            unit = s.entry_price * (1 + s.entry_cost + extra_cost)
            while shares and shares * unit > ledger.available:
                shares -= 1
            if shares:
                ledger.buy(shares * unit)
                bought.append(Position(s, shares, shares * unit))
        return bought

    def sell(day, auction):
        remaining = []
        for p in held:
            s = p.signal
            if (s.exit_day, s.exit_auction) != (day, auction):
                remaining.append(p)
                continue
            proceeds = p.shares * s.exit_price * (1 - s.exit_cost - extra_cost)
            ledger.sell(proceeds)
            trades.append({"strategy": s.strategy, "symbol": s.symbol, "entry": s.entry_day, "exit": day,
                           "cost": p.cost, "profit": proceeds - p.cost})
        held[:] = remaining

    for day in days:
        ledger.new_session()
        for auction in ("open", "close"):
            bought = buy(day, auction)                      # decided before this auction's sales
            sell(day, auction)
            held.extend(bought)
        value = ledger.total + sum(p.shares * p.signal.marks.get(day, p.cost / p.shares) for p in held)
        equity.append(value)
        profit.append(value - previous)
        previous = value
    return {"days": list(days), "equity": equity, "daily_profit": profit, "trades": trades, "capital": capital}
