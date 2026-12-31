"""Failure tests for the monitor. Everything runs against local servers."""
import base64
import hashlib
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from monitor.broker import LiveTradingRefused, PaperBroker, round_limit
from monitor.clock import now_utc
from monitor.feeds import Item, SecFeeds
from monitor.filing_text import html_to_text, split_sentences
from monitor.http_client import HttpClient, HTTPError, RateLimiter
from monitor.journal import Journal
from monitor.mocks import KEY, MockBroker, MockEdgar
from monitor.orders import Limits, OrderManager
from monitor.websocket import GUID, WebSocket


class Orders(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.market = MockBroker()
        self.orders = self.start()

    def start(self, **limits):
        values = {"max_order_usd": 100, "max_position_usd": 150, "max_orders_per_day": 5, **limits}
        broker = PaperBroker(self.market.url, KEY, "secret", allow_mock=True)
        manager = OrderManager(broker, "DEMO", Limits(**values), self.folder.name, lookup_pauses=(0.01, 0.01))
        manager.recover()
        self.addCleanup(manager.close)
        self.addCleanup(broker.close)
        return manager

    def tearDown(self):
        self.market.close()
        self.folder.cleanup()

    def test_lost_answer_is_looked_up_and_not_sent_again(self):
        for fault in ("lost_after_accept", "error_after_accept"):
            with self.subTest(fault):
                before = self.market.posts
                self.market.faults = [fault]
                client_id, _ = self.orders.buy(fault, 1, 10)
                self.assertEqual(self.orders.order(client_id)["status"], "new")
                self.assertEqual(self.market.posts, before + 1)

    def test_order_that_never_arrived_is_recorded_as_such(self):
        self.market.faults = ["lost_before_accept"]
        client_id, _ = self.orders.buy("event", 1, 10)
        self.assertEqual(self.orders.order(client_id)["status"], "never_sent")
        self.assertEqual(self.market.by_id, {})

    def test_one_event_creates_one_order_even_after_a_restart(self):
        self.orders.buy("event", 1, 10)
        self.assertIsNone(self.orders.buy("event", 1, 10)[0])
        self.assertIsNone(self.start().buy("event", 1, 10)[0])
        self.assertEqual(self.market.posts, 1)

    def test_stop_between_writing_and_sending(self):
        self.orders.broker.submit_limit = lambda *a: (_ for _ in ()).throw(KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            self.orders.buy("event", 1, 10)
        restarted = self.start()
        self.assertEqual(restarted.db.execute("SELECT status FROM orders").fetchone()[0], "never_sent")
        self.assertTrue(restarted.reconciled)

    def test_fill_while_the_process_was_down(self):
        client_id, _ = self.orders.buy("event", 3, 10)
        self.market.fill(client_id, 3)
        restarted = self.start()
        self.assertEqual(restarted.recorded_position(), 3)
        self.assertTrue(restarted.reconciled)

    def test_unexplained_position_stops_purchases_until_resolved(self):
        self.market.position = 7
        self.assertFalse(self.orders.reconcile())
        self.assertIsNone(self.orders.buy("event", 1, 10)[0])
        self.market.position = 0
        self.assertTrue(self.orders.resume())
        self.assertIsNotNone(self.orders.buy("event", 1, 10)[0])

    def test_limits_are_all_reported(self):
        self.assertEqual(len(self.orders.buy("large", 20, 10)[1]), 2)
        self.orders.buy("first", 9, 10)
        self.assertEqual(self.orders.buy("second", 9, 10)[1], ["position value would exceed the limit"])
        self.assertEqual(self.start(max_orders_per_day=1).buy("third", 1, 10)[1], ["daily order limit reached"])

    def test_stop_file_and_refused_order(self):
        self.market.faults = ["refuse"]
        client_id, _ = self.orders.buy("refused", 1, 10)
        self.assertEqual(self.orders.order(client_id)["status"], "refused")
        (Path(self.folder.name) / "STOP").touch()
        self.assertEqual(self.orders.buy("later", 1, 10)[1], ["halted: stop file present"])

    def test_cancellation_must_be_confirmed(self):
        first, _ = self.orders.buy("first", 1, 10)
        self.assertTrue(self.orders.cancel(first))
        second, _ = self.orders.buy("second", 1, 10)
        self.market.ignore_cancel = True
        self.assertFalse(self.orders.cancel(second))
        self.assertIn("not confirmed", self.orders.halted())

    def test_live_trading_is_refused(self):
        for url, key in (("https://api.alpaca.markets", "PKX"), ("https://paper-api.alpaca.markets", "AKX"),
                         ("http://127.0.0.1:1", "PKX")):
            with self.assertRaises(LiveTradingRefused):
                PaperBroker(url, key, "secret")

    def test_limit_prices_round_against_the_trader(self):
        self.assertEqual((round_limit(10.129, "buy"), round_limit(10.121, "sell")), (10.12, 10.13))
        self.assertEqual((round_limit(0.12349, "buy"), round_limit(10.12, "buy")), (0.1234, 10.12))


class Feeds(unittest.TestCase):
    def test_filing_is_found_once_and_downloaded(self):
        edgar = MockEdgar()
        self.addCleanup(edgar.close)
        client = HttpClient("test")
        self.addCleanup(client.close)
        feeds = SecFeeds(client, edgar.CIK, www_base=edgar.url, data_base=edgar.url)
        journal = Journal(":memory:")
        self.addCleanup(journal.close)
        self.assertEqual(feeds.poll_submissions(conditional=False)[0], [])
        edgar.publish()
        item = feeds.poll_submissions(conditional=False)[0][0]
        self.assertTrue(journal.first_time(item))
        self.assertFalse(journal.first_time(item))
        documents = feeds.fetch_filing_docs(item.item_id, form="8-K", primary_url=item.url)
        self.assertIn("Material Definitive Agreement", documents[0]["text"])
        self.assertEqual(sum(path.endswith("main.htm") for path in edgar.requests), 1)

    def test_journal_remembers_sentences_and_unfinished_items(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "journal.sqlite"
            item = Item("sec", "1", "test", "8-K", "", "", None, now_utc(), "official")
            journal = Journal(path)
            journal.first_time(item)
            self.assertEqual(journal.new_sentences(["The deal closed.", "the  deal CLOSED."], "1"), ["The deal closed."])
            journal.close()
            journal = Journal(path)
            self.assertEqual([row["item_id"] for row in journal.unfinished()], ["1"])
            self.assertEqual(journal.new_sentences(["The deal closed."], "2"), [])
            journal.finish(item)
            self.assertEqual(journal.unfinished(), [])
            self.assertEqual([journal.source_failed("sec", "timeout") for _ in range(2)], [1, 2])
            journal.source_ok("sec")
            self.assertEqual(journal.source_failed("sec", "timeout"), 1)
            journal.close()

    def test_text_extraction(self):
        self.assertEqual(html_to_text("<style>x</style><p>A&amp;B</p><div style='display:none'>hidden</div>"), "A&B")
        self.assertEqual(len(split_sentences("Example Company, Inc. signed the agreement. The lender agreed to extend it.")), 2)


class Http(unittest.TestCase):
    def setUp(self):
        self.sockets, self.addresses = [], set()
        test = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                test.sockets.append(self.connection)
                test.addresses.add(self.client_address)
                known = self.headers.get("If-None-Match") == '"v1"'
                status = 404 if self.path == "/missing" else 304 if known else 200
                body = b"hello" if status == 200 else b""
                self.send_response(status)
                self.send_header("ETag", '"v1"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.client = HttpClient("test")
        self.addCleanup(self.client.close)

    def test_connection_is_reused_and_replaced_when_stale(self):
        for _ in range(3):
            self.client.get(self.url + "/", conditional=False)
        self.assertEqual(len(self.addresses), 1)
        for s in self.sockets:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        time.sleep(0.05)
        self.assertEqual(self.client.get(self.url + "/", conditional=False).body, b"hello")
        self.assertEqual(self.client.stats["stale_retries"], 1)

    def test_unchanged_page_comes_from_the_cache(self):
        self.client.get(self.url + "/")
        response = self.client.get(self.url + "/")
        self.assertTrue(response.not_modified)
        self.assertEqual(response.body, b"hello")
        with self.assertRaises(HTTPError):
            self.client.get(self.url + "/missing", conditional=False)

    def test_one_rate_limit_covers_every_sec_host(self):
        client = HttpClient("test", host_limits={"sec.gov": RateLimiter(5)})
        self.assertEqual({client._host_key(h) for h in ("www.sec.gov", "data.sec.gov", "efts.sec.gov")}, {"sec.gov"})
        limiter = RateLimiter(50, burst=1)
        started = time.monotonic()
        for _ in range(6):
            limiter.acquire()
        self.assertGreaterEqual(time.monotonic() - started, 0.09)


class WebSockets(unittest.TestCase):
    def test_handshake_ping_fragments_and_split_delivery(self):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        received = []

        def serve():
            connection, _ = listener.accept()
            with connection:
                request = connection.recv(4096).decode()
                key = next(line.split(": ")[1] for line in request.split("\r\n") if line.startswith("Sec-WebSocket-Key"))
                accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
                connection.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
                connection.sendall(b"\x89\x02hi" + b"\x01\x03abc")      # a ping, then the first fragment
                time.sleep(0.05)
                connection.sendall(b"\x80\x03d")                        # the last fragment arrives in two parts
                time.sleep(0.05)
                connection.sendall(b"ef")
                received.append(connection.recv(4096))

        thread = threading.Thread(target=serve)
        thread.start()
        client = WebSocket(f"ws://127.0.0.1:{listener.getsockname()[1]}/")
        self.assertEqual(client.recv(), (0x1, b"abcdef"))
        thread.join(2)
        client.close()
        self.assertEqual(received[0][0], 0x8A)                          # the ping was answered with a pong


if __name__ == "__main__":
    unittest.main()
