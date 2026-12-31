"""Polite HTTP client: per-host rate limiting, conditional GET caching, exponential backoff, gzip, and
persistent (keep-alive) connections per host with automatic reconnect of stale connections."""
from __future__ import annotations

import email.utils
import gzip
import http.client
import socket
import ssl
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field

log = logging.getLogger("monitor.http")


class RateLimiter:
    """Simple token bucket shared across threads."""

    def __init__(self, rate_per_sec: float, burst: float | None = None):
        self.rate = rate_per_sec
        self.capacity = burst if burst is not None else max(1.0, rate_per_sec)
        self.tokens = self.capacity
        self.last = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self):
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
                self.last = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate
            time.sleep(wait)


@dataclass
class Response:
    url: str
    status: int
    body: bytes
    headers: dict
    elapsed: float
    not_modified: bool = False
    server_date: float | None = None  # epoch seconds from Date header

    def text(self, encoding: str | None = None) -> str:
        enc = encoding
        if not enc:
            ct = self.headers.get("content-type", "")
            if "charset=" in ct:
                enc = ct.split("charset=")[-1].split(";")[0].strip()
        try:
            return self.body.decode(enc or "utf-8", errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class HTTPError(Exception):
    def __init__(self, url, status, msg=""):
        super().__init__(f"HTTP {status} for {url} {msg}")
        self.status = status
        self.url = url


@dataclass
class _CacheEntry:
    etag: str | None = None
    last_modified: str | None = None
    body: bytes = b""
    headers: dict = field(default_factory=dict)


# Errors that mean "the kept-alive connection was already closed by the server" (safe to retry a GET once)
_STALE = (http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionResetError, BrokenPipeError,
          ConnectionAbortedError, ssl.SSLEOFError, http.client.CannotSendRequest, http.client.ResponseNotReady)


class _Pool:
    """Idle keep-alive connections per (scheme, host, port). A connection is used by one request at a time."""

    def __init__(self, max_idle_per_host: int = 4, max_idle_s: float = 15.0):
        self.max_idle, self.max_idle_s = max_idle_per_host, max_idle_s
        self.idle: dict[tuple, list] = {}
        self.lock = threading.Lock()
        self.ctx = ssl.create_default_context()

    def take(self, key, timeout):
        now = time.monotonic()
        with self.lock:
            lst = self.idle.get(key) or []
            while lst:
                c, t_idle = lst.pop()
                if now - t_idle <= self.max_idle_s:
                    c.timeout = timeout
                    if c.sock is not None:
                        c.sock.settimeout(timeout)
                    return c, True
                c.close()                     # idle too long: the server has probably dropped it
        scheme, host, port = key
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout, context=self.ctx), False
        return http.client.HTTPConnection(host, port, timeout=timeout), False

    def give(self, key, c):
        with self.lock:
            lst = self.idle.setdefault(key, [])
            if len(lst) < self.max_idle:
                lst.append((c, time.monotonic()))
                return
        c.close()


class HttpClient:
    def __init__(self, default_ua: str, host_limits: dict[str, RateLimiter] | None = None,
                 host_ua: dict[str, str] | None = None, timeout: float = 10.0):
        self.default_ua = default_ua
        self.host_limits = host_limits or {}
        self.host_ua = host_ua or {}
        self.timeout = timeout
        self._cache: dict[str, _CacheEntry] = {}
        self._cache_lock = threading.Lock()
        self._backoff_until: dict[str, float] = {}
        self._fail_count: dict[str, int] = {}
        self._pool = _Pool()
        self.stats = {"requests": 0, "reused": 0, "stale_retries": 0}

    def _fetch(self, url, headers, timeout, max_bytes, lim):
        """One GET over a pooled connection; follows redirects (like urllib). Returns (status, headers, raw).
        A stale kept-alive connection is replaced and the GET retried ONCE (rate limiter acquired again)."""
        for _hop in range(6):
            u = urllib.parse.urlsplit(url)
            key = (u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80))
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            for attempt in (0, 1):
                c, reused = self._pool.take(key, timeout)
                self.stats["requests"] += 1
                self.stats["reused"] += int(reused)
                try:
                    c.request("GET", path, headers=headers)
                    r = c.getresponse()
                    raw = r.read(max_bytes + 1)
                except _STALE:
                    c.close()
                    if reused and attempt == 0:
                        self.stats["stale_retries"] += 1
                        if lim:
                            lim.acquire()
                        continue
                    raise
                except BaseException:
                    c.close()
                    raise
                hdrs = {k.lower(): v for k, v in r.getheaders()}
                if len(raw) > max_bytes or r.will_close or not r.isclosed():
                    c.close()                 # truncated / server closing / unread body: never reuse
                else:
                    self._pool.give(key, c)
                break
            if r.status in (301, 302, 303, 307, 308) and hdrs.get("location"):
                url = urllib.parse.urljoin(url, hdrs["location"])
                headers = {k: v for k, v in headers.items() if k.lower() != "host"}
                if (urllib.parse.urlsplit(url).hostname or "").endswith("sec.gov"):
                    headers["Host"] = urllib.parse.urlsplit(url).hostname
                continue
            return r.status, hdrs, raw[:max_bytes + 1]
        raise http.client.HTTPException(f"too many redirects for {url}")

    def close(self):
        """Close all idle connections."""
        with self._pool.lock:
            for connections in self._pool.idle.values():
                for connection, _ in connections:
                    connection.close()
            self._pool.idle.clear()

    def _host_key(self, host: str) -> str:
        for suffix in self.host_limits:
            if host == suffix or host.endswith("." + suffix):
                return suffix
        return host

    def get(self, url: str, conditional: bool = True, timeout: float | None = None,
            extra_headers: dict | None = None, max_bytes: int = 30_000_000) -> Response:
        host = urllib.parse.urlparse(url).hostname or ""
        hk = self._host_key(host)
        bo = self._backoff_until.get(hk, 0)
        if bo > time.monotonic():
            raise HTTPError(url, 0, f"host {hk} in backoff for {bo - time.monotonic():.1f}s")
        lim = self.host_limits.get(hk)
        if lim:
            lim.acquire()
        ua = self.host_ua.get(hk, self.default_ua)
        headers = {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}
        if hk == "sec.gov":
            headers["Host"] = host
        if extra_headers:
            headers.update(extra_headers)
        ce = None
        if conditional:
            with self._cache_lock:
                ce = self._cache.get(url)
            if ce:
                if ce.etag:
                    headers["If-None-Match"] = ce.etag
                if ce.last_modified:
                    headers["If-Modified-Since"] = ce.last_modified
        t0 = time.monotonic()
        try:
            status, hdrs, raw = self._fetch(url, headers, timeout or self.timeout, max_bytes, lim)
        except Exception as e:  # network errors, timeouts
            self._fail(hk, -1, None)
            raise HTTPError(url, -1, repr(e)) from None
        if status == 304 and ce is not None:
            self._ok(hk)
            return Response(url, 304, ce.body, ce.headers, time.monotonic() - t0, True,
                            _parse_date(hdrs.get("date")))
        if status >= 300:                     # includes a 304 without a cached copy
            self._fail(hk, status, hdrs.get("retry-after"))
            raise HTTPError(url, status) from None
        elapsed = time.monotonic() - t0
        enc = hdrs.get("content-encoding", "")
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            raw = zlib.decompress(raw)
        self._ok(hk)
        if conditional and (hdrs.get("etag") or hdrs.get("last-modified")):
            with self._cache_lock:
                self._cache[url] = _CacheEntry(hdrs.get("etag"), hdrs.get("last-modified"), raw, hdrs)
        return Response(url, status, raw, hdrs, elapsed, False, _parse_date(hdrs.get("date")))

    def _ok(self, hk):
        self._fail_count[hk] = 0

    def _fail(self, hk, code, retry_after):
        n = self._fail_count.get(hk, 0) + 1
        self._fail_count[hk] = n
        if code in (403, 429) or code >= 500 or code == -1:
            delay = min(300.0, 2.0 ** min(n, 8))
            if code == -1:
                # Isolated timeouts/resets are normal on a busy server and must not freeze every request to
                # the host (filing documents included). Back off briefly only after 3 in a row.
                if n < 3:
                    return
                delay = min(30.0, delay)
            if code == 429 or code == 403:
                delay = max(delay, 60.0 if code == 403 else 10.0)
            if retry_after:
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    pass
            if n >= 2 or code in (403, 429):
                self._backoff_until[hk] = time.monotonic() + delay
                log.warning("backing off host %s for %.0fs after HTTP %s (fail #%d)", hk, delay, code, n)


def _parse_date(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).timestamp()
    except Exception:
        return None
