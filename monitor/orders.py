"""Order handling that stays consistent when a connection, the broker or this process fails.

This is a condensed version, written for this repository, of the order path in the original monitor. It keeps the
safety mechanisms and leaves out everything that decides what to trade. All limits have to be supplied by the
caller; there are no defaults, and the values in the demonstration and tests are arbitrary.

  1. The intent is written to disk before the order is sent.
  2. One event can create at most one order, because the client order id is derived from the event.
  3. An uncertain order is looked up by that id and never sent again.
  4. The broker's position has to match the recorded fills. Otherwise new purchases stop.
  5. A cancellation counts only after the broker confirms it.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .broker import ACCEPTED, NOT_ACCEPTED, round_limit
from .clock import iso, now_utc

FINAL = {"filled", "canceled", "expired", "rejected", "refused", "never_sent"}


@dataclass(frozen=True)
class Limits:
    max_order_usd: float
    max_position_usd: float
    max_orders_per_day: int


class OrderManager:
    def __init__(self, broker, symbol: str, limits: Limits, folder: str | Path, lookup_pauses=(0.5, 1.5, 3, 5, 10)):
        self.broker, self.symbol, self.limits = broker, symbol, limits
        self.lookup_pauses = lookup_pauses
        self.stop_file = Path(folder) / "STOP"
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(Path(folder) / "orders.sqlite"), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS orders(client_id TEXT PRIMARY KEY, event_id TEXT, side TEXT, qty INTEGER,
              limit_price REAL, status TEXT, broker_id TEXT, filled REAL DEFAULT 0, created_utc TEXT, note TEXT);
            CREATE TABLE IF NOT EXISTS halt(reason TEXT, created_utc TEXT);
        """)
        self.reconciled = False

    # ---------------------------------------------------------------- state
    def halt(self, reason: str):
        """Stop new purchases until a person has looked at the problem and called resume()."""
        with self.lock:
            self.db.execute("INSERT INTO halt VALUES(?,?)", (reason, iso(now_utc())))

    def halted(self) -> str | None:
        if self.stop_file.exists():
            return "stop file present"
        row = self.db.execute("SELECT reason FROM halt ORDER BY rowid DESC LIMIT 1").fetchone()
        return row["reason"] if row else None

    def resume(self) -> bool:
        with self.lock:
            self.db.execute("DELETE FROM halt")
        return self.reconcile()

    def order(self, client_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM orders WHERE client_id=?", (client_id,)).fetchone()
        return dict(row) if row else None

    def _open_orders(self) -> list[dict]:
        marks = ",".join("?" * len(FINAL))
        return [dict(r) for r in self.db.execute(f"SELECT * FROM orders WHERE status NOT IN ({marks})", tuple(FINAL))]

    def _update(self, client_id, **values):
        columns = ", ".join(f"{name}=?" for name in values)
        with self.lock:
            self.db.execute(f"UPDATE orders SET {columns} WHERE client_id=?", (*values.values(), client_id))

    def _apply(self, client_id, order: dict):
        self._update(client_id, status=order["status"], broker_id=order["id"], filled=float(order["filled_qty"] or 0))

    def recorded_position(self) -> float:
        row = self.db.execute("SELECT COALESCE(SUM(CASE side WHEN 'buy' THEN filled ELSE -filled END), 0) FROM orders")
        return row.fetchone()[0]

    # ---------------------------------------------------------------- buying
    def objections(self, qty: int, limit_price: float) -> list[str]:
        """Every reason not to buy. All of them are reported, not only the first."""
        reasons = []
        if self.halted():
            reasons.append(f"halted: {self.halted()}")
        if not self.reconciled:
            reasons.append("position not reconciled with the broker")
        open_orders = self._open_orders()
        if any(o["status"] in ("intent", "unknown") for o in open_orders):
            reasons.append("an earlier order is still uncertain")
        if qty < 1:
            reasons.append("order is smaller than one share")
        value = qty * limit_price
        if value > self.limits.max_order_usd:
            reasons.append("order value above the limit")
        pending = sum(o["qty"] - o["filled"] for o in open_orders if o["side"] == "buy")
        if (self.recorded_position() + pending) * limit_price + value > self.limits.max_position_usd:
            reasons.append("position value would exceed the limit")
        today = now_utc().date().isoformat()
        sent = self.db.execute("SELECT COUNT(*) FROM orders WHERE side='buy' AND created_utc>=?", (today,)).fetchone()[0]
        if sent >= self.limits.max_orders_per_day:
            reasons.append("daily order limit reached")
        return reasons

    def buy(self, event_id: str, qty: int, limit_price: float) -> tuple[str | None, list[str]]:
        """Send one limit order for an event. Returns (client order id, objections)."""
        limit_price = round_limit(limit_price, "buy")
        client_id = "demo-" + hashlib.sha256(f"{self.symbol}|buy|{event_id}".encode()).hexdigest()[:24]
        with self.lock:
            if self.order(client_id):
                return None, ["this event already created an order"]
            reasons = self.objections(qty, limit_price)
            if reasons:
                return None, reasons
            self.db.execute("INSERT INTO orders(client_id,event_id,side,qty,limit_price,status,created_utc)"
                            " VALUES(?,?,?,?,?,?,?)",
                            (client_id, event_id, "buy", qty, limit_price, "intent", iso(now_utc())))
            result = self.broker.submit_limit(self.symbol, "buy", qty, limit_price, client_id)
        if result.outcome == ACCEPTED:
            self._apply(client_id, result.data)
        elif result.outcome == NOT_ACCEPTED:
            self._update(client_id, status="refused", note=f"{result.status} {result.error}")
        else:
            self._update(client_id, status="unknown", note=result.error)
            self._look_up(client_id)
        return client_id, []

    def _look_up(self, client_id: str):
        """Find out what happened to an uncertain order. It is never sent a second time."""
        result = None
        for pause in self.lookup_pauses:
            time.sleep(pause)
            result = self.broker.order_by_client_id(client_id)
            if result.outcome == ACCEPTED:
                self._apply(client_id, result.data)
                return
        if result is not None and result.status == 404:
            self._update(client_id, status="never_sent", note="the broker has no such order")
        else:
            self.halt(f"order {client_id} is still uncertain")

    # ---------------------------------------------------------------- cancel, restart, reconcile
    def cancel(self, client_id: str) -> bool:
        """Cancel an order. If the broker does not confirm, stop buying, since the order may still be live."""
        order = self.order(client_id)
        if order is None or order["status"] in FINAL:
            return True
        self.broker.cancel(order["broker_id"])
        for pause in self.lookup_pauses:
            result = self.broker.order(order["broker_id"])
            if result.outcome == ACCEPTED:
                self._apply(client_id, result.data)
                if result.data["status"] in FINAL:
                    return True
            time.sleep(pause)
        self.halt(f"cancellation of {client_id} was not confirmed")
        return False

    def recover(self):
        """After a restart, resolve every order that was not finished."""
        for order in self._open_orders():
            result = self.broker.order_by_client_id(order["client_id"])
            if result.outcome == ACCEPTED:
                self._apply(order["client_id"], result.data)
            elif result.status == 404 and order["status"] in ("intent", "unknown"):
                self._update(order["client_id"], status="never_sent", note="absent at the broker after a restart")
        return self.reconcile()

    def reconcile(self) -> bool:
        """Compare the broker's position with the recorded fills."""
        held = None
        for _ in range(2):                          # a fill can arrive between the two queries, so check twice
            for order in self._open_orders():
                if order["broker_id"]:
                    result = self.broker.order(order["broker_id"])
                    if result.outcome == ACCEPTED:
                        self._apply(order["client_id"], result.data)
            held = self.broker.position(self.symbol)
            self.reconciled = held is not None and abs(held - self.recorded_position()) < 1e-6
            if self.reconciled:
                return True
        if held is not None and not self.halted():
            self.halt(f"broker holds {held:g} shares, records show {self.recorded_position():g}")
        return False

    def close(self):
        self.db.close()
