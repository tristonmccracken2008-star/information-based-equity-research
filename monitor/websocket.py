"""Minimal RFC 6455 websocket client (stdlib only): TLS, masking, fragmentation, ping/pong, close.

Used for a broker's market-data and order-update streams.
recv() raises socket.timeout without losing partially received bytes, so a caller can poll a stop flag.
"""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlparse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WSClosed(Exception):
    pass


class WebSocket:
    def __init__(self, url: str, timeout: float = 10.0, user_agent: str = "filing-monitor/1.0",
                 extra_headers: dict | None = None):
        u = urlparse(url)
        self.secure = u.scheme == "wss"
        self.host = u.hostname
        self.port = u.port or (443 if self.secure else 80)
        self.path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        raw = socket.create_connection((self.host, self.port), timeout=timeout)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self.secure:
            ctx = ssl.create_default_context()
            raw = ctx.wrap_socket(raw, server_hostname=self.host)
        self.sock = raw
        self._buf = bytearray()
        self._frag_op = None
        self._frag = bytearray()
        self._send_lock = threading.Lock()
        self.last_frame_mono = time.monotonic()
        self.closed = False
        self._handshake(user_agent, extra_headers or {})

    def _handshake(self, ua, extra):
        key = base64.b64encode(os.urandom(16)).decode()
        hdrs = {"Host": f"{self.host}:{self.port}" if self.port not in (80, 443) else self.host,
                "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Key": key,
                "Sec-WebSocket-Version": "13", "User-Agent": ua}
        hdrs.update(extra)
        req = f"GET {self.path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
        self.sock.sendall(req.encode())
        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WSClosed("connection closed during handshake")
            self._buf += chunk
        head, _, rest = bytes(self._buf).partition(b"\r\n\r\n")
        self._buf = bytearray(rest)
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise WSClosed(f"handshake failed: {lines[0]}")
        h = {ln.split(":", 1)[0].strip().lower(): ln.split(":", 1)[1].strip() for ln in lines[1:] if ":" in ln}
        expect = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if h.get("sec-websocket-accept") != expect:
            raise WSClosed("bad Sec-WebSocket-Accept")

    # ------------------------------------------------------------------ send
    def _send_frame(self, opcode: int, payload: bytes):
        n = len(payload)
        hdr = bytearray([0x80 | opcode])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack("!H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack("!Q", n)
        mask = os.urandom(4)
        hdr += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(bytes(hdr) + masked)

    def send_text(self, text: str):
        self._send_frame(0x1, text.encode())

    def ping(self, data: bytes = b""):
        self._send_frame(0x9, data)

    def close(self, code: int = 1000):
        if self.closed:
            return
        self.closed = True
        try:
            self._send_frame(0x8, struct.pack("!H", code))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    # ------------------------------------------------------------------ recv
    def _parse(self):
        b = self._buf
        if len(b) < 2:
            return None
        fin, op = b[0] & 0x80, b[0] & 0x0F
        masked, n = b[1] & 0x80, b[1] & 0x7F
        i = 2
        if n == 126:
            if len(b) < 4:
                return None
            n = struct.unpack("!H", b[2:4])[0]
            i = 4
        elif n == 127:
            if len(b) < 10:
                return None
            n = struct.unpack("!Q", b[2:10])[0]
            i = 10
        mk = b""
        if masked:
            if len(b) < i + 4:
                return None
            mk = bytes(b[i:i + 4])
            i += 4
        if len(b) < i + n:
            return None
        data = bytes(b[i:i + n])
        if masked:
            data = bytes(x ^ mk[j % 4] for j, x in enumerate(data))
        del b[:i + n]
        return bool(fin), op, data

    def recv(self) -> tuple[int, bytes]:
        """Return (opcode, payload) of the next complete data message (text=1, binary=2)."""
        while True:
            fr = self._parse()
            if fr is None:
                chunk = self.sock.recv(65536)  # may raise socket.timeout - buffer is kept
                if not chunk:
                    self.closed = True
                    raise WSClosed("connection closed by peer")
                self._buf += chunk
                continue
            self.last_frame_mono = time.monotonic()
            fin, op, data = fr
            if op == 0x9:
                self._send_frame(0xA, data)
                continue
            if op == 0xA:
                continue
            if op == 0x8:
                self.closed = True
                code = struct.unpack("!H", data[:2])[0] if len(data) >= 2 else 1005
                raise WSClosed(f"closed by server: {code} {data[2:].decode('utf-8', 'replace')}")
            if op in (0x1, 0x2):
                if fin:
                    return op, data
                self._frag_op, self._frag = op, bytearray(data)
                continue
            if op == 0x0:
                self._frag += data
                if fin:
                    out = (self._frag_op, bytes(self._frag))
                    self._frag_op, self._frag = None, bytearray()
                    return out
                continue

    def settimeout(self, t):
        self.sock.settimeout(t)
