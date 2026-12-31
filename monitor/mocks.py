"""Local stand-ins for the broker and for SEC EDGAR, used by the demonstration and the tests. No outside network."""
from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .clock import iso, now_utc

KEY = "PKTESTKEY"


class _Server:
    def _start(self, handler):
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def drop(self):
        """Close the connection without any answer."""
        self.close_connection = True
        self.connection.close()


class MockBroker(_Server):
    """Behaves like the documented order API. `faults` holds one failure for each of the next orders:

    "lost_after_accept"   the order is created, but the connection drops before the answer
    "error_after_accept"  the order is created, but the answer is a server error
    "lost_before_accept"  the connection drops and no order exists
    "refuse"              the order is refused
    """

    def __init__(self):
        self.by_id, self.by_client_id, self.faults = {}, {}, []
        self.posts, self.position, self.ignore_cancel = 0, 0.0, False
        mock = self

        class Handler(_Handler):
            def do_GET(self):
                url = urlparse(self.path)
                if url.path.startswith("/v2/positions/"):
                    if not mock.position:
                        return self.reply(404, {"message": "position does not exist"})
                    return self.reply(200, {"qty": str(mock.position)})
                if url.path == "/v2/orders:by_client_order_id":
                    order = mock.by_client_id.get(parse_qs(url.query)["client_order_id"][0])
                else:
                    order = mock.by_id.get(url.path.rsplit("/", 1)[1])
                return self.reply(200, order) if order else self.reply(404, {"message": "order not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                mock.posts += 1
                fault = mock.faults.pop(0) if mock.faults else None
                if fault == "lost_before_accept":
                    return self.drop()
                if fault == "refuse":
                    return self.reply(422, {"message": "insufficient buying power"})
                if body["client_order_id"] in mock.by_client_id:
                    return self.reply(422, {"message": "client_order_id must be unique"})
                order = {**body, "id": str(uuid.uuid4()), "status": "new", "filled_qty": "0"}
                mock.by_id[order["id"]] = mock.by_client_id[order["client_order_id"]] = order
                if fault == "lost_after_accept":
                    return self.drop()
                if fault == "error_after_accept":
                    return self.reply(500, {"message": "internal error"})
                return self.reply(200, order)

            def do_DELETE(self):
                order = mock.by_id.get(self.path.rsplit("/", 1)[1])
                if order and not mock.ignore_cancel and order["status"] != "filled":
                    order["status"] = "canceled"
                return self.reply(204)

        self._start(Handler)

    def fill(self, client_id, qty):
        order = self.by_client_id[client_id]
        order["filled_qty"] = str(float(order["filled_qty"]) + qty)
        order["status"] = "filled" if float(order["filled_qty"]) >= float(order["qty"]) else "partially_filled"
        self.position += qty if order["side"] == "buy" else -qty


class MockEdgar(_Server):
    """Serves one invented filing through the same addresses and formats as SEC EDGAR."""

    CIK, ACCESSION = "0000000001", "0000000001-26-000001"
    TEXT = ("<html><body><p>Item 1.01 Entry into a Material Definitive Agreement.</p><p>On December 1, 2026, Example "
            "Company, Inc. entered into an agreement with Sample Lender, N.A. This filing is invented.</p></body></html>")

    def __init__(self):
        self.requests, self.published = [], False
        mock = self
        folder = f"/Archives/edgar/data/1/{self.ACCESSION.replace('-', '')}/"

        class Handler(_Handler):
            def do_GET(self):
                path = urlparse(self.path).path
                mock.requests.append(path)
                if path == f"/submissions/CIK{mock.CIK}.json":
                    return self.reply(200, mock._submissions())
                if path == folder + f"{mock.ACCESSION}-index.htm":
                    row = (f'<tr><td>1</td><td>8-K</td><td><a href="{folder}main.htm">main.htm</a></td>'
                           "<td>8-K</td></tr>")
                    return self.reply(200, f"<table>{row}</table>".encode(), "text/html")
                if path == folder + "main.htm":
                    return self.reply(200, mock.TEXT.encode(), "text/html")
                return self.reply(404)

        self._start(Handler)

    def publish(self):
        self.published = True

    def _submissions(self):
        columns = {"accessionNumber": self.ACCESSION, "form": "8-K", "acceptanceDateTime": iso(now_utc()),
                   "primaryDocument": "main.htm", "primaryDocDescription": "8-K", "items": "1.01",
                   "filingDate": now_utc().date().isoformat()}
        return {"filings": {"recent": {name: [value] if self.published else [] for name, value in columns.items()}}}
