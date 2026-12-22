"""ShopifyFeedAdapter (tracker/adapters/shopify.py): watched items read from the
store-wide feed, against a saved Alphalete feed page (fake Fetcher, no network)."""

import json
import logging
from typing import Any

import pytest

from tests.test_shopify_adapter import (
    ALPHALETE,
    HANDLE,
    JSON_URL,
    NOW,
    fixture,
    item,
    real_json,
)
from tracker.adapters.base import (
    AdapterError,
    Blocked,
    NotFound,
    ParseError,
    RateLimited,
    Unavailable,
    VariantMissing,
)
from tracker.adapters.shopify import (
    FEED_PAGE_SIZE,
    MAX_FEED_PAGES,
    ShopifyAdapter,
    ShopifyFeedAdapter,
)
from tracker.http import ACCEPT_JSON, Fetched


def feed_url(page: int) -> str:
    return f"https://alphaleteathletics.ca/products.json?limit=250&page={page}"


def feed_page() -> dict[str, Any]:
    """Page 1 as captured on 2026-12-22, trimmed to 3 products (fewer than 250, so
    it reads as the last page)."""
    return fixture("products-page1-trimmed.json")


def full_page(page: int, extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """A full page (250 products, so more may follow) of products nobody watches."""
    filler = [{"handle": f"filler-{page}-{n}"} for n in range(FEED_PAGE_SIZE - len(extra or []))]
    return {"products": [*(extra or []), *filler]}


class FakeFetcher:
    """Serves a body or raises an error per URL; any other URL fails the test."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.requests: list[str] = []

    def get(self, url: str, accept: str = ACCEPT_JSON) -> Fetched:
        self.requests.append(url)
        if url not in self.responses:
            raise AssertionError(f"unexpected request: {url}")
        response = self.responses[url]
        if isinstance(response, BaseException):
            raise response
        return Fetched(url=url, body=json.dumps(response).encode())


def feed_adapter(responses: dict[str, Any]) -> tuple[ShopifyFeedAdapter, FakeFetcher]:
    fetcher = FakeFetcher(responses)
    return ShopifyFeedAdapter(ALPHALETE, fetcher=fetcher, now=lambda: NOW), fetcher


def product_in(page: dict[str, Any], handle: str = HANDLE) -> dict[str, Any]:
    return next(p for p in page["products"] if p["handle"] == handle)


# --- reading from the feed ------------------------------------------------------


def test_two_sizes_cost_one_request_and_match_the_per_item_adapter() -> None:
    adapter, fetcher = feed_adapter({feed_url(1): feed_page()})
    js_stock = {
        v["option1"].casefold(): v["available"] for v in fixture(f"{HANDLE}.js")["variants"]
    }

    for size, item_id in (("s", 7), ("m", 8)):
        watched = item(id=item_id, size=size)
        from_feed = adapter.fetch(watched)
        per_item = ShopifyAdapter(ALPHALETE, FakeFetcher({JSON_URL: real_json()}), lambda: NOW)
        expected = per_item.fetch(watched)
        assert (from_feed.price_cents, from_feed.compare_at_cents, from_feed.currency) == (
            expected.price_cents,
            expected.compare_at_cents,
            expected.currency,
        )
        assert from_feed.in_stock is js_stock[size]  # s in stock, m sold out
        assert from_feed.source_url == feed_url(1)

    assert fetcher.requests == [feed_url(1)]


def test_a_sale_in_the_feed_keeps_the_compare_at_price() -> None:
    page = feed_page()
    for variant in product_in(page)["variants"]:
        variant["price"] = "45.00"  # compare_at_price stays 60.00
    adapter, _ = feed_adapter({feed_url(1): page})
    obs = adapter.fetch(item())
    assert (obs.price_cents, obs.compare_at_cents) == (4500, 6000)


def test_reads_further_pages_only_until_the_item_is_found() -> None:
    page2 = full_page(2, extra=[product_in(feed_page())])
    adapter, fetcher = feed_adapter({feed_url(1): full_page(1), feed_url(2): page2})

    assert adapter.fetch(item()).source_url == feed_url(2)
    adapter.fetch(item(id=8, size="m"))  # already read: no request

    assert fetcher.requests == [feed_url(1), feed_url(2)]  # page 3 is never asked for


def test_an_item_the_feed_does_not_list_falls_back_to_one_product_request() -> None:
    page = feed_page()
    page["products"].remove(product_in(page))
    adapter, fetcher = feed_adapter({feed_url(1): page, JSON_URL: real_json()})

    obs = adapter.fetch(item())

    assert fetcher.requests == [feed_url(1), JSON_URL]
    assert (obs.price_cents, obs.in_stock, obs.source_url) == (6000, True, JSON_URL)


def test_paging_stops_at_the_cap_then_falls_back(caplog: pytest.LogCaptureFixture) -> None:
    pages = {feed_url(n): full_page(n) for n in range(1, MAX_FEED_PAGES + 2)}
    adapter, fetcher = feed_adapter(pages | {JSON_URL: real_json()})

    with caplog.at_level(logging.WARNING):
        adapter.fetch(item())
        adapter.fetch(item(id=8, size="m"))  # the feed isn't read again

    feed_requests = [feed_url(n) for n in range(1, MAX_FEED_PAGES + 1)]
    assert fetcher.requests == [*feed_requests, JSON_URL, JSON_URL]
    assert f"feed read stopped at {MAX_FEED_PAGES} pages" in caplog.text


def test_missing_available_flag_is_unknown_stock(caplog: pytest.LogCaptureFixture) -> None:
    page = feed_page()
    for variant in product_in(page)["variants"]:
        variant["available"] = "true"  # not a real boolean
    adapter, _ = feed_adapter({feed_url(1): page})
    with caplog.at_level(logging.WARNING):
        assert adapter.fetch(item()).in_stock is None
    assert "stock unknown" in caplog.text


def test_feed_products_are_checked_like_per_item_ones() -> None:
    page = feed_page()
    del product_in(page)["variants"][2]["compare_at_price"]  # size S
    adapter, fetcher = feed_adapter({feed_url(1): page})
    with pytest.raises(ParseError, match="compare_at_price"):
        adapter.fetch(item())
    with pytest.raises(VariantMissing):
        adapter.fetch(item(id=8, size="xxxl"))
    assert fetcher.requests == [feed_url(1)]  # a problem with one product is not a feed error


# --- a broken feed ------------------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        {"products": "not a list"},
        ["not", "an", "object"],
        {"products": [product_in(feed_page()), "not a product"]},  # valid entry first
        Blocked("403"),
        Unavailable("503"),
        RateLimited("429", retry_after=60),
    ],
)
def test_a_broken_feed_page_fails_every_item_with_one_request(response: Any) -> None:
    adapter, fetcher = feed_adapter({feed_url(1): response})
    with pytest.raises(AdapterError) as first:
        adapter.fetch(item())
    with pytest.raises(AdapterError) as second:
        adapter.fetch(item(id=8, size="m"))
    assert second.value is first.value  # the same error, not a new request
    assert fetcher.requests == [feed_url(1)]


def test_a_missing_feed_counts_as_a_store_error_not_a_watchlist_one() -> None:
    adapter, _ = feed_adapter({feed_url(1): NotFound("404")})
    with pytest.raises(ParseError, match="store feed not found"):
        adapter.fetch(item())


def test_a_later_broken_page_keeps_the_items_already_read() -> None:
    later = "womens-on-a-later-page"
    adapter, fetcher = feed_adapter(
        {feed_url(1): full_page(1, extra=[product_in(feed_page())]), feed_url(2): Blocked("403")}
    )
    adapter.fetch(item())  # on page 1
    with pytest.raises(Blocked):
        adapter.fetch(
            item(id=9, handle=later, url=f"https://alphaleteathletics.ca/products/{later}")
        )
    adapter.fetch(item(id=8, size="m"))  # still served from page 1
    assert fetcher.requests == [feed_url(1), feed_url(2)]


def test_unsaved_or_other_store_item_is_a_programming_error() -> None:
    adapter, fetcher = feed_adapter({})
    with pytest.raises(ValueError, match="needs a saved alphalete item"):
        adapter.fetch(item(id=None))
    assert fetcher.requests == []
