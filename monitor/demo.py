"""Follows one invented filing from publication to a paper order, using local servers only.

    python3 -m monitor.demo

The rule that turns the filing into an order is a placeholder: it reacts to a single phrase and buys one share. The
rules and limits of the original monitor are not part of this repository.
"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path

from .broker import PaperBroker
from .feeds import SecFeeds
from .filing_text import find_8k_items, split_sentences
from .http_client import HttpClient, RateLimiter
from .journal import Journal
from .mocks import KEY, MockBroker, MockEdgar
from .orders import Limits, OrderManager


def placeholder_rule(sentences) -> bool:
    return any("entered into an agreement" in sentence for sentence in sentences)


def main():
    edgar, market = MockEdgar(), MockBroker()
    with tempfile.TemporaryDirectory() as folder:
        http = HttpClient("filing-monitor-demo", host_limits={"127.0.0.1": RateLimiter(20)})
        feeds = SecFeeds(http, edgar.CIK, www_base=edgar.url, data_base=edgar.url)
        journal = Journal(Path(folder) / "journal.sqlite")
        orders = OrderManager(PaperBroker(market.url, KEY, "secret", allow_mock=True), "DEMO",
                              Limits(max_order_usd=100, max_position_usd=100, max_orders_per_day=1), folder,
                              lookup_pauses=(0.05, 0.1))
        orders.reconcile()
        market.faults.append("lost_after_accept")       # the broker's answer to the order will be lost

        published = None
        for poll in range(1, 6):
            items, _ = feeds.poll_submissions(conditional=False)
            new = [item for item in items if journal.first_time(item)]
            print(f"poll {poll}: {len(items)} filing(s) listed, {len(new)} new")
            for item in new:
                documents = feeds.fetch_filing_docs(item.item_id, form=item.form, primary_url=item.url)
                text = "\n".join(d["text"] for d in documents)
                sentences = journal.new_sentences(split_sentences(text), item.item_id)
                print(f"  {item.form} with items {find_8k_items(text)}, {len(sentences)} new sentences")
                if placeholder_rule(sentences):
                    client_id, objections = orders.buy(item.item_id, qty=1, limit_price=10.00)
                    print(f"  order finished {1000 * (time.monotonic() - published):.0f} ms after publication")
                    print(f"  status: {orders.order(client_id)['status']}, orders sent: {market.posts}")
                    print(f"  same event again: {orders.buy(item.item_id, qty=1, limit_price=10.00)[1]}")
                    market.fill(client_id, 1)
                    print(f"  after the fill, records match the broker: {orders.reconcile()}")
                journal.finish(item)
            if poll == 2:
                edgar.publish()
                published = time.monotonic()
            time.sleep(0.05)
        journal.close()
        orders.close()
        http.close()
    edgar.close()
    market.close()


if __name__ == "__main__":
    main()
