"""tracker/adapters/shopify.py against the saved Alphalete responses (no network)."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from tracker.adapters.base import NotFound, ParseError, StoreAdapter, VariantMissing, http_client
from tracker.adapters.shopify import ShopifyAdapter
from tracker.config import Store
from tracker.models import Item

FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "fixtures" / "alphalete"
HANDLE = "womens-sol-flow-bra-lt-khaki"
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
ALPHALETE = Store(
    name="alphalete",
    adapter="shopify",
    domain="alphaleteathletics.ca",
    currency="CAD",
    delay_seconds=5,
)
JS_URL = f"https://alphaleteathletics.ca/products/{HANDLE}.js"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def adapter_serving(body: Any, status: int = 200) -> tuple[ShopifyAdapter, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, json=body)

    client = http_client(httpx.MockTransport(handler))
    return ShopifyAdapter(ALPHALETE, client=client, now=lambda: NOW), requests


def item(**overrides: Any) -> Item:
    fields = {
        "id": 7,
        "store": "alphalete",
        "handle": HANDLE,
        "url": f"https://alphaleteathletics.ca/products/{HANDLE}",
        "size": "s",
    }
    return Item(**(fields | overrides))


# --- the three fixture cases ------------------------------------------------


@pytest.mark.parametrize(
    ("fixture_name", "size", "price", "compare_at", "in_stock"),
    [
        (f"{HANDLE}.js", "s", 6000, None, True),  # full price: compare-at == price
        (f"{HANDLE}.js", "m", 6000, None, False),  # sold-out size
        (f"{HANDLE}-on-sale-synthetic.js", "s", 4500, 6000, True),  # on sale
    ],
)
def test_reads_price_compare_at_stock_and_currency(
    fixture_name: str, size: str, price: int, compare_at: int | None, in_stock: bool
) -> None:
    adapter, requests = adapter_serving(fixture(fixture_name))
    obs = adapter.fetch(item(size=size))
    assert (obs.item_id, obs.price_cents, obs.compare_at_cents, obs.in_stock) == (
        7,
        price,
        compare_at,
        in_stock,
    )
    assert (obs.currency, obs.observed_at, obs.source_url) == ("CAD", NOW, JS_URL)
    assert [str(r.url) for r in requests] == [JS_URL]  # exactly one request


def test_request_is_built_from_the_store_domain_and_handle_not_item_url() -> None:
    adapter, requests = adapter_serving(fixture(f"{HANDLE}.js"))
    adapter.fetch(item(url=f"https://alphaleteathletics.ca/products/{HANDLE.upper()}"))
    assert [str(r.url) for r in requests] == [JS_URL]


def test_js_prices_and_store_currency_match_the_json_endpoint() -> None:
    """Why .js alone is enough: in the real capture, its cents equal .json's
    decimal prices, and the store's configured currency is what .json reports."""
    js = {v["id"]: v for v in fixture(f"{HANDLE}.js")["variants"]}
    for v in fixture(f"{HANDLE}.json")["product"]["variants"]:
        assert js[v["id"]]["price"] == int(Decimal(v["price"]) * 100)
        assert js[v["id"]]["compare_at_price"] == int(Decimal(v["compare_at_price"]) * 100)
        assert v["price_currency"] == ALPHALETE.currency


def test_satisfies_the_store_adapter_protocol() -> None:
    adapter, _ = adapter_serving({})
    assert isinstance(adapter, StoreAdapter) and adapter.store == "alphalete"


# --- variant matching -------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"size": "xxxl"}, "no variant with size xxxl"),
        ({"colour": "black"}, "no colour option"),
        ({"size": None}, "7 variants match no size or colour"),
    ],
)
def test_variant_problems_raise_variant_missing(overrides: dict[str, Any], message: str) -> None:
    adapter, _ = adapter_serving(fixture(f"{HANDLE}.js"))
    with pytest.raises(VariantMissing, match=message):
        adapter.fetch(item(**overrides))


def test_matches_size_and_colour_options_case_insensitively() -> None:
    product = fixture(f"{HANDLE}.js")
    product["options"] = [{"name": "Color"}, {"name": "SIZE"}]
    for v in product["variants"]:
        v["option1"], v["option2"] = "Lt Khaki", v["option1"]
    product["variants"][2]["option1"] = "Black"  # S in black
    adapter, _ = adapter_serving(product)
    obs = adapter.fetch(item(size="s", colour="black"))
    assert obs.price_cents == product["variants"][2]["price"]


# --- broken responses -------------------------------------------------------


def _with_variant_field(key: str, value: Any) -> dict[str, Any]:
    product = fixture(f"{HANDLE}.js")
    for v in product["variants"]:
        v[key] = value
    return product


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (["not", "an", "object"], "expected a product object"),
        ({"handle": HANDLE}, "'options' or 'variants' is missing"),
        ({**fixture(f"{HANDLE}.js"), "handle": "other-product"}, "different product"),
        (_with_variant_field("price", "60.00"), "'price' is not a whole number"),
        (_with_variant_field("price", True), "'price' is not a whole number"),
        (_with_variant_field("price", -1), "'price' is not a whole number"),
        (_with_variant_field("compare_at_price", 60.5), "'compare_at_price' is not a whole"),
        (_with_variant_field("available", "yes"), "'available' is missing or not true/false"),
    ],
)
def test_unexpected_shapes_raise_parse_error(body: Any, message: str) -> None:
    adapter, _ = adapter_serving(body)
    with pytest.raises(ParseError, match=message):
        adapter.fetch(item())


def test_missing_product_is_not_found() -> None:
    adapter, _ = adapter_serving({}, status=404)
    with pytest.raises(NotFound, match="404"):
        adapter.fetch(item())


@pytest.mark.parametrize("overrides", [{"id": None}, {"store": "gymshark"}])
def test_unsaved_or_other_store_item_is_a_programming_error(overrides: dict[str, Any]) -> None:
    adapter, requests = adapter_serving(fixture(f"{HANDLE}.js"))
    with pytest.raises(ValueError, match="needs a saved alphalete item"):
        adapter.fetch(item(**overrides))
    assert requests == []
