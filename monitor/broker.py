"""Paper-trading client for Alpaca's order API.

  * Only the paper host, or a local mock in tests, is accepted. The live trading host is refused.
  * A POST or DELETE is never repeated. If the outcome is uncertain (timeout, dropped connection, server error),
    the result is UNKNOWN and has to be resolved by looking up the client order id.
"""
from __future__ import annotations

import http.client
import json
import math
import os
import select
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote, urlparse

PAPER_HOST = "paper-api.alpaca.markets"
ACCEPTED, NOT_ACCEPTED, UNKNOWN = "ACCEPTED", "NOT_ACCEPTED", "UNKNOWN"


class LiveTradingRefused(RuntimeError):
    pass


@dataclass
class Result:
    outcome: str
    status: int | None = None
    data: object = None
    error: str | None = None
    ms: float | None = None


def check_target(base_url: str, key_id: str, allow_mock: bool):
    url = urlparse(base_url)
    if url.scheme == "https" and url.hostname == PAPER_HOST:
        if not key_id.startswith("PK"):             # Alpaca paper keys start with PK
            raise LiveTradingRefused("not a paper-trading key")
        return
    if allow_mock and url.hostname == "127.0.0.1":
        return
    raise LiveTradingRefused(f"host {url.hostname!r} is not allowed")


class _Connection:
    """One keep-alive connection, replaced when the server has closed it."""

    def __init__(self, url, timeout, max_idle_s=45.0):
        self.url, self.timeout, self.max_idle_s = url, timeout, max_idle_s
        self.http = None
        self.last_used = 0.0

    def _usable(self):
        if self.http is None or self.http.sock is None or time.monotonic() - self.last_used > self.max_idle_s:
            return False
        readable, _, _ = select.select([self.http.sock], [], [], 0)
        return not readable                         # an idle socket with data waiting has been closed

    def open(self):
        if self._usable():
            return
        self.close()
        if self.url.scheme == "https":
            self.http = http.client.HTTPSConnection(self.url.hostname, self.url.port, timeout=self.timeout,
                                                    context=ssl.create_default_context())
        else:
            self.http = http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=self.timeout)
        self.http.connect()                         # if this raises, nothing has been sent
        self.http.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def close(self):
        if self.http is not None:
            self.http.close()
            self.http = None


class PaperBroker:
    def __init__(self, base_url=f"https://{PAPER_HOST}", key_id=None, secret=None, allow_mock=False, timeout=4.0):
        key_id = key_id or os.environ.get("ALPACA_PAPER_KEY_ID", "")
        secret = secret or os.environ.get("ALPACA_PAPER_SECRET_KEY", "")
        check_target(base_url, key_id, allow_mock)
        url = urlparse(base_url)
        self.orders, self.queries = _Connection(url, timeout), _Connection(url, timeout)
        self.order_lock, self.query_lock = threading.Lock(), threading.Lock()
        self.headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret, "Accept": "application/json",
                        "Content-Type": "application/json", "User-Agent": "filing-monitor-paper/1.0"}

    def _request(self, method, path, body=None) -> Result:
        reading = method == "GET"
        connection, lock = (self.queries, self.query_lock) if reading else (self.orders, self.order_lock)
        payload = json.dumps(body).encode() if body is not None else None
        with lock:
            for attempt in (1, 2):
                try:
                    connection.open()
                except OSError as error:
                    connection.close()
                    return Result(NOT_ACCEPTED, error=f"connection failed: {error}")
                started = time.monotonic()
                try:
                    connection.http.request(method, path, body=payload, headers=self.headers)
                    response = connection.http.getresponse()
                    raw = response.read()
                    connection.last_used = time.monotonic()
                    break
                except (OSError, http.client.HTTPException) as error:
                    connection.close()
                    if not reading:
                        return Result(UNKNOWN, error=f"no response: {error!r}")
                    if attempt == 2:                # reading is harmless to repeat, but only once
                        return Result(NOT_ACCEPTED, error=f"query failed twice: {error!r}")
        ms = round((time.monotonic() - started) * 1000, 1)
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = None
        if 200 <= response.status < 300:
            if method == "POST" and not (isinstance(data, dict) and data.get("id")):
                return Result(UNKNOWN, response.status, data, "accepted without an order id", ms)
            return Result(ACCEPTED, response.status, data, None, ms)
        message = data.get("message") if isinstance(data, dict) else raw[:200].decode("utf-8", "replace")
        outcome = UNKNOWN if response.status >= 500 and not reading else NOT_ACCEPTED
        return Result(outcome, response.status, data, message, ms)

    def submit_limit(self, symbol, side, qty, limit_price, client_order_id) -> Result:
        return self._request("POST", "/v2/orders", {
            "symbol": symbol, "side": side, "type": "limit", "qty": str(qty), "time_in_force": "day",
            "limit_price": f"{limit_price:.4f}" if limit_price < 1 else f"{limit_price:.2f}",
            "client_order_id": client_order_id})

    def cancel(self, order_id) -> Result:
        return self._request("DELETE", f"/v2/orders/{order_id}")

    def order(self, order_id) -> Result:
        return self._request("GET", f"/v2/orders/{order_id}")

    def order_by_client_id(self, client_order_id) -> Result:
        return self._request("GET", f"/v2/orders:by_client_order_id?client_order_id={quote(client_order_id)}")

    def position(self, symbol) -> float | None:
        """Shares held, or None if the broker could not be reached."""
        result = self._request("GET", f"/v2/positions/{symbol}")
        if result.status == 404:
            return 0.0
        return float(result.data["qty"]) if result.outcome == ACCEPTED else None

    def close(self):
        self.orders.close()
        self.queries.close()


def round_limit(price: float, side: str) -> float:
    """Round to a valid price increment, in the direction that is less favorable for getting filled."""
    step = 0.0001 if price < 1 else 0.01
    steps = price / step
    return round((math.floor(steps + 1e-9) if side == "buy" else math.ceil(steps - 1e-9)) * step, 4)
