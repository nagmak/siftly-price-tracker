"""tracker/adapters/shopify.py against saved Alphalete responses (fake Fetcher, no network)."""

import copy
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tracker.adapters.base import (
    AdapterError,
    NotFound,
    ParseError,
    StoreAdapter,
    VariantMissing,
)
from tracker.adapters.shopify import ShopifyAdapter
from tracker.config import Store
from tracker.http import ACCEPT_JSON, Fetched
from tracker.models import Item

FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "fixtures" / "alphalete"
HANDLE = "womens-sol-flow-bra-lt-khaki"
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
ALPHALETE = Store(
    name="alphalete",
    adapter="shopify",
    domain="alphaleteathletics.ca",
    currency="CAD",
    delay_seconds=15,
)
JSON_URL = f"https://alphaleteathletics.ca/products/{HANDLE}.json"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class FakeFetcher:
    """Serves one body (or raises one error) for every URL and records each request."""

    def __init__(self, body: Any = None, error: AdapterError | None = None) -> None:
        self.body, self.error = body, error
        self.requests: list[tuple[str, str]] = []

    def get(self, url: str, accept: str = ACCEPT_JSON) -> Fetched:
        self.requests.append((url, accept))
        if self.error is not None:
            raise self.error
        return Fetched(url=url, body=json.dumps(self.body).encode())


def adapter_serving(body: Any) -> tuple[ShopifyAdapter, FakeFetcher]:
    fetcher = FakeFetcher(body)
    return ShopifyAdapter(ALPHALETE, fetcher=fetcher, now=lambda: NOW), fetcher


def item(**overrides: Any) -> Item:
    fields = {
        "id": 7,
        "store": "alphalete",
        "handle": HANDLE,
        "url": f"https://alphaleteathletics.ca/products/{HANDLE}",
        "size": "s",
    }
    return Item(**(fields | overrides))


def real_json() -> dict[str, Any]:
    return fixture(f"{HANDLE}.json")


# --- the fixture cases --------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture_name", "size", "price", "compare_at", "in_stock"),
    [
        (f"{HANDLE}.json", "s", 6000, None, True),  # full price: compare-at == price
        (f"{HANDLE}.json", "m", 6000, None, False),  # sold out: no inventory-instock:m tag
        (f"{HANDLE}-on-sale-synthetic.json", "s", 4500, 6000, True),  # on sale
    ],
)
def test_reads_price_compare_at_stock_and_currency(
    fixture_name: str, size: str, price: int, compare_at: int | None, in_stock: bool
) -> None:
    adapter, fetcher = adapter_serving(fixture(fixture_name))
    obs = adapter.fetch(item(size=size))
    assert (obs.item_id, obs.price_cents, obs.compare_at_cents, obs.in_stock) == (
        7,
        price,
        compare_at,
        in_stock,
    )
    assert (obs.currency, obs.observed_at, obs.source_url) == ("CAD", NOW, JSON_URL)
    assert fetcher.requests == [(JSON_URL, ACCEPT_JSON)]  # exactly one request


def test_stock_tags_agree_with_the_js_endpoint_for_every_size() -> None:
    """Why the tags are trusted: in the real capture, the in-stock tags name exactly
    the sizes that `.js` marks available."""
    available = {
        v["option1"].casefold(): v["available"] for v in fixture(f"{HANDLE}.js")["variants"]
    }
    for size, expected in available.items():
        adapter, _ = adapter_serving(real_json())
        assert adapter.fetch(item(size=size)).in_stock is expected, size


def test_json_prices_agree_with_the_js_endpoint() -> None:
    js = {v["id"]: v for v in fixture(f"{HANDLE}.js")["variants"]}
    for v in real_json()["product"]["variants"]:
        adapter, _ = adapter_serving(real_json())
        obs = adapter.fetch(item(size=v["option1"].casefold()))
        assert obs.price_cents == js[v["id"]]["price"]


def test_missing_stock_tags_record_the_price_with_unknown_stock(
    caplog: pytest.LogCaptureFixture,
) -> None:
    body = real_json()
    body["product"]["tags"] = ", ".join(
        t for t in body["product"]["tags"].split(", ") if not t.startswith("inventory-instock:")
    )
    adapter, fetcher = adapter_serving(body)
    with caplog.at_level(logging.WARNING, logger="tracker.adapters.shopify"):
        obs = adapter.fetch(item())
    assert (obs.price_cents, obs.in_stock) == (6000, None)
    assert len(fetcher.requests) == 1  # no second request to find stock
    assert f"{JSON_URL}: stock unknown: no inventory-instock tags" in caplog.text


def multi_option_product() -> dict[str, Any]:
    body = real_json()
    product = body["product"]
    product["options"] = [{"name": "Color"}, {"name": "SIZE"}]
    for v in product["variants"]:
        v["option1"], v["option2"] = "Lt Khaki", v["option1"]
    product["variants"][2]["option1"] = "Black"  # S in black
    product["variants"][2]["price"] = "55.00"
    return body


def test_multi_option_product_matches_case_insensitively_with_unknown_stock(
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, _ = adapter_serving(multi_option_product())
    with caplog.at_level(logging.WARNING, logger="tracker.adapters.shopify"):
        obs = adapter.fetch(item(size="s", colour="black"))
    assert (obs.price_cents, obs.in_stock) == (5500, None)
    assert "stock unknown: product has options other than Size" in caplog.text


def test_request_is_built_from_the_store_domain_and_handle_not_item_url() -> None:
    adapter, fetcher = adapter_serving(real_json())
    adapter.fetch(item(url=f"https://alphaleteathletics.ca/products/{HANDLE.upper()}"))
    assert fetcher.requests == [(JSON_URL, ACCEPT_JSON)]


def test_satisfies_the_store_adapter_protocol() -> None:
    adapter, _ = adapter_serving({})
    assert isinstance(adapter, StoreAdapter) and adapter.store == "alphalete"


# --- variant matching ---------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"size": "xxxl"}, "no variant with size xxxl"),
        ({"colour": "black"}, "no colour option"),
        ({"size": None}, "7 variants match no size or colour"),
    ],
)
def test_variant_problems_raise_variant_missing(overrides: dict[str, Any], message: str) -> None:
    adapter, _ = adapter_serving(real_json())
    with pytest.raises(VariantMissing, match=message):
        adapter.fetch(item(**overrides))


# --- broken responses ---------------------------------------------------------


def _with_variant_field(key: str, value: Any) -> dict[str, Any]:
    body = real_json()
    for v in body["product"]["variants"]:
        v[key] = value
    return body


def _without_variant_field(key: str) -> dict[str, Any]:
    body = real_json()
    for v in body["product"]["variants"]:
        del v[key]
    return body


def _without_product_field(key: str) -> dict[str, Any]:
    body = copy.deepcopy(real_json())
    del body["product"][key]
    return body


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (["not", "an", "object"], "expected a response object"),
        ({"products": []}, "expected a product object"),
        (_without_product_field("options"), "'options' is missing"),
        (_without_product_field("variants"), "'variants' is missing"),
        ({"product": {**real_json()["product"], "handle": "other"}}, "different product"),
        (_with_variant_field("price", 60.0), "'price' is not a price"),
        (_with_variant_field("price", "60.005"), "'price' is not a price"),
        (_with_variant_field("price", "-1.00"), "'price' is not a price"),
        (_with_variant_field("price", "NaN"), "'price' is not a price"),
        (_with_variant_field("price", "sixty"), "'price' is not a price"),
        (_with_variant_field("price", None), "'price' is not a price"),
        (_with_variant_field("price", "1e30"), "'price' is not a price"),
        (_with_variant_field("price", "99999999999.00"), "'price' is not a price"),
        (_with_variant_field("compare_at_price", 60), "'compare_at_price' is not a price"),
        # A dropped key is a changed response, not "no sale" (only null means that).
        (_without_variant_field("compare_at_price"), "'compare_at_price' is missing"),
        (_with_variant_field("price_currency", "USD"), "price currency is not CAD"),
    ],
)
def test_unreadable_prices_and_shapes_raise_parse_error(body: Any, message: str) -> None:
    adapter, _ = adapter_serving(body)
    with pytest.raises(ParseError, match=message):
        adapter.fetch(item())


def test_null_compare_at_means_not_on_sale() -> None:
    adapter, _ = adapter_serving(_with_variant_field("compare_at_price", None))
    assert adapter.fetch(item()).compare_at_cents is None


def test_fetcher_errors_pass_through() -> None:
    fetcher = FakeFetcher(error=NotFound(f"{JSON_URL}: 404 not found"))
    with pytest.raises(NotFound, match="404"):
        ShopifyAdapter(ALPHALETE, fetcher=fetcher).fetch(item())


@pytest.mark.parametrize("overrides", [{"id": None}, {"store": "gymshark"}])
def test_unsaved_or_other_store_item_is_a_programming_error(overrides: dict[str, Any]) -> None:
    adapter, fetcher = adapter_serving(real_json())
    with pytest.raises(ValueError, match="needs a saved alphalete item"):
        adapter.fetch(item(**overrides))
    assert fetcher.requests == []
