# Filing monitor

Selected code from a system I built to follow SEC filings about one pending merger, the proposed acquisition of GoPro, and to prepare orders when a filing changes the outlook for the deal. At the time of writing, the original system has not placed a real-money order.

The rules that interpret a filing, the price and position limits, and the live configuration are not included. The code here covers the parts that do not depend on them: finding a filing quickly, processing it once, and keeping orders consistent when something fails.

| File | Purpose |
|---|---|
| [`http_client.py`](http_client.py) | Reuses connections, limits the request rate per site, caches unchanged pages and backs off after errors |
| [`feeds.py`](feeds.py) | Reads EDGAR's filing feeds and downloads a filing's documents in parallel |
| [`filing_text.py`](filing_text.py) | Converts filings to text and sentences |
| [`journal.py`](journal.py) | Records what has been seen, so nothing is processed twice or lost after a restart |
| [`websocket.py`](websocket.py) | WebSocket client for streaming data, using the standard library |
| [`broker.py`](broker.py) | Client for paper orders; refuses the live trading address |
| [`orders.py`](orders.py) | Order handling with limits, recovery and reconciliation |
| [`mocks.py`](mocks.py), [`demo.py`](demo.py) | Local stand-ins for EDGAR and the broker, and a demonstration |

`http_client.py`, `feeds.py`, `filing_text.py` and `websocket.py` are taken from the original system with small edits. `journal.py`, `broker.py` and `orders.py` are condensed versions written for this repository.

## Order handling

The main difficulty is that a connection can fail after an order was sent and before the answer arrives. Sending the order again could buy twice. Assuming that it failed could leave an unknown position.

1. The order is written to disk before it is sent.
2. Its identifier is derived from the filing, so one filing can create at most one order.
3. If the outcome is uncertain, the order is looked up by its identifier and never sent again.
4. The broker's position is compared with the recorded fills. If they differ, new purchases stop until a person has checked.
5. A cancellation counts only once the broker confirms it.

The tests in [`tests/test_monitor.py`](../tests/test_monitor.py) cause these failures on purpose.

## Demonstration

```bash
python3 -m monitor.demo
```

This publishes an invented filing on a local server and follows it to a mock order. The broker's answer is deliberately lost, and the order is then found by its identifier. The rule in the demonstration is a placeholder.

To use `SecFeeds` with the real EDGAR service, supply your own contact details in the user agent and stay within the SEC's [access guidelines](https://www.sec.gov/about/developer-resources).
