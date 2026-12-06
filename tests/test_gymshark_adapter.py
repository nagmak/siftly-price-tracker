"""tracker/adapters/gymshark.py against saved ca.gymshark.com pages (fake Fetcher, no network)."""

import copy
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache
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
from tracker.adapters.gymshark import ACCEPT_HTML, GymsharkAdapter
from tracker.config import Store
from tracker.http import ACCEPT_JSON, Fetched
from tracker.models import Item

FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "fixtures" / "gymshark"
LIGHT_HOLD = "gymshark-light-hold-shorts-gs-black"
VITAL = "gymshark-vital-seamless-leggings-logo-black-marl-aw24"
LIFT = "gymshark-lift-seamless-shorts-shorts"
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
GYMSHARK = Store(
    name="gymshark", adapter="gymshark", domain="ca.gymshark.com", currency="CAD", delay_seconds=5
)
OPEN = '<script id="__NEXT_DATA__" type="application/json">'


@cache
def page(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


def split_page(name: str) -> tuple[str, dict[str, Any], str]:
    """The page around __NEXT_DATA__, and the parsed data (floats are fine for test edits)."""
    html = page(name)
    start = html.index(OPEN) + len(OPEN)
    end = html.index("</script>", start)
    return html[:start], json.loads(html[start:end]), html[end:]


def edited_page(name: str, edit: Callable[[dict[str, Any]], None]) -> str:
    """The page with __NEXT_DATA__ changed by `edit`, escaped the way Next.js does."""
    before, data, after = split_page(name)
    data = copy.deepcopy(data)
    edit(data)
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    for char, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        raw = raw.replace(char, escaped)
    return before + raw + after


def product_data(data: dict[str, Any]) -> dict[str, Any]:
    return data["props"]["pageProps"]["productData"]


def product(data: dict[str, Any]) -> dict[str, Any]:
    return product_data(data)["product"]


class FakeFetcher:
    """Serves one HTML page (or raises one error) for every URL and records each request."""

    def __init__(self, html: str = "", error: AdapterError | None = None) -> None:
        self.html, self.error = html, error
        self.requests: list[tuple[str, str]] = []

    def get(self, url: str, accept: str = ACCEPT_JSON) -> Fetched:
        self.requests.append((url, accept))
        if self.error is not None:
            raise self.error
        return Fetched(url=url, body=self.html.encode())


def adapter_serving(html: str) -> tuple[GymsharkAdapter, FakeFetcher]:
    fetcher = FakeFetcher(html)
    return GymsharkAdapter(GYMSHARK, fetcher=fetcher, now=lambda: NOW), fetcher


def item(handle: str = LIGHT_HOLD, **overrides: Any) -> Item:
    fields = {
        "id": 3,
        "store": "gymshark",
        "handle": handle,
        "url": f"https://ca.gymshark.com/products/{handle}",
        "size": "s",
    }
    return Item(**(fields | overrides))


def fetch(html: str, **overrides: Any) -> Any:
    handle = overrides.pop("handle", LIGHT_HOLD)
    adapter, _ = adapter_serving(html)
    return adapter.fetch(item(handle, **overrides))


# --- the fixture cases --------------------------------------------------------


@pytest.mark.parametrize(
    ("handle", "size", "price", "compare_at", "in_stock"),
    [
        (LIGHT_HOLD, "s", 1520, 3800, True),  # on sale: 15.20, was 38.00
        (LIGHT_HOLD, "xxs", 1520, 3800, False),  # first size, sold out
        (LIFT, "m", 3250, 6500, True),  # on sale with cents: 32.50, was 65.00
        (LIFT, "xxs", 3250, 6500, False),
        (VITAL, "xs", 7200, None, True),  # full price: compareAtPrice null
        (VITAL, "l", 7200, None, False),
    ],
)
def test_reads_price_compare_at_stock_and_currency(
    handle: str, size: str, price: int, compare_at: int | None, in_stock: bool
) -> None:
    adapter, fetcher = adapter_serving(page(handle))
    obs = adapter.fetch(item(handle, size=size))
    assert obs.item_id == 3
    assert obs.observed_at == NOW
    assert (obs.price_cents, obs.compare_at_cents) == (price, compare_at)
    assert obs.currency == "CAD"
    assert obs.in_stock is in_stock
    assert fetcher.requests == [(f"https://ca.gymshark.com/products/{handle}", ACCEPT_HTML)]
    assert str(obs.source_url) == f"https://ca.gymshark.com/products/{handle}"


def test_ignores_prices_of_other_colours_and_recommended_products() -> None:
    def reprice_everything_else(data: dict[str, Any]) -> None:
        pd = product_data(data)
        others = [v for v in pd["variants"] if v["handle"] != LIGHT_HOLD]
        others += [p for group in pd["recommendations"].values() for p in group or []]
        others += pd["getTheLookProducts"] or []
        assert len(others) > 20  # the fixture really has other products' prices
        for other in others:
            other["price"], other["compareAtPrice"] = 1.11, 99.99
        for size in product(data)["availableSizes"]:
            size["price"] = 1  # per-size prices are truncated and never read

    obs = fetch(edited_page(LIGHT_HOLD, reprice_everything_else))
    assert (obs.price_cents, obs.compare_at_cents) == (1520, 3800)


def test_page_for_a_different_product_is_a_parse_error() -> None:
    def swap_in_a_recommendation(data: dict[str, Any]) -> None:
        recommended = product_data(data)["recommendations"]["youMightLike"][0]
        product(data).update(handle=recommended["handle"], price=recommended["price"])

    with pytest.raises(ParseError, match="different product"):
        fetch(edited_page(LIGHT_HOLD, swap_in_a_recommendation))


def test_colour_is_matched_case_insensitively() -> None:
    assert fetch(page(VITAL), handle=VITAL, size="xs", colour="black marl").price_cents == 7200


def test_compare_at_equal_to_price_means_not_on_sale() -> None:
    def same(data: dict[str, Any]) -> None:
        product(data)["compareAtPrice"] = product(data)["price"]

    assert fetch(edited_page(LIGHT_HOLD, same)).compare_at_cents is None


def test_one_size_product_needs_no_size() -> None:
    def one_size(data: dict[str, Any]) -> None:
        product(data)["availableSizes"] = product(data)["availableSizes"][2:3]

    assert fetch(edited_page(LIGHT_HOLD, one_size), size=None).in_stock is True


def test_missing_stock_flag_records_the_price_with_unknown_stock(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def no_flag(data: dict[str, Any]) -> None:
        for size in product(data)["availableSizes"]:
            del size["inStock"]

    with caplog.at_level(logging.WARNING, logger="tracker.adapters.gymshark"):
        obs = fetch(edited_page(LIGHT_HOLD, no_flag))
    assert (obs.price_cents, obs.in_stock) == (1520, None)
    assert "stock unknown" in caplog.text


def test_request_is_built_from_the_store_domain_and_handle_not_item_url() -> None:
    adapter, fetcher = adapter_serving(page(LIGHT_HOLD))
    adapter.fetch(item(url=f"https://ca.gymshark.com/products/{LIGHT_HOLD}?ref=elsewhere"))
    assert fetcher.requests == [(f"https://ca.gymshark.com/products/{LIGHT_HOLD}", ACCEPT_HTML)]


def test_satisfies_the_store_adapter_protocol() -> None:
    adapter, _ = adapter_serving("")
    assert isinstance(adapter, StoreAdapter)
    assert adapter.store == "gymshark"


# --- errors -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"size": "xxxl"}, "no size xxxl"),
        ({"size": None}, "set size"),
        ({"colour": "white"}, "not in colour white"),
    ],
)
def test_variant_problems_raise_variant_missing(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(VariantMissing, match=message):
        fetch(page(LIGHT_HOLD), **overrides)


def test_duplicate_size_entries_raise_variant_missing() -> None:
    def duplicate(data: dict[str, Any]) -> None:
        sizes = product(data)["availableSizes"]
        sizes.append(copy.deepcopy(sizes[2]))

    with pytest.raises(VariantMissing, match="2 entries for size s"):
        fetch(edited_page(LIGHT_HOLD, duplicate))


def _set_price(value: Any) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        product(data)["price"] = value

    return edit


def _drop(*path: str) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        node = data
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return edit


def _set_field(key: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        product(data)[key] = value

    return edit


def _rename_size_key(data: dict[str, Any]) -> None:
    for size in product(data)["availableSizes"]:
        size["sizeName"] = size.pop("size")


def _set_own_currency(value: Any) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        for variant in product_data(data)["variants"]:
            if variant["handle"] == LIGHT_HOLD:
                variant["currencyCode"] = value

    return edit


def _set_field_of_product_data(key: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        product_data(data)[key] = value

    return edit


PRODUCT = ("props", "pageProps", "productData", "product")


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_set_price("15.20"), "'price' is not a price"),  # a string, not a number
        (_set_price(True), "'price' is not a price"),  # bool is an int subclass
        (_set_price(None), "'price' is not a price"),
        (_set_price(-1), "'price' is not a price"),
        (_set_price(15.205), "'price' is not a price"),  # not whole cents
        (_set_price(10**9), "'price' is not a price"),  # over the database's limit
        (_set_price(1e30), "'price' is not a price"),
        (_drop(*PRODUCT, "price"), "'price' is not a price"),
        # A renamed compareAtPrice must not read as "no sale"; only null means that.
        (_drop(*PRODUCT, "compareAtPrice"), "'compareAtPrice' is missing"),
        (_set_field("compareAtPrice", "38"), "'compareAtPrice' is not a price"),
        # A renamed or retyped size/colour is a page change, not a watchlist problem.
        (_rename_size_key, "'size' is missing or not text"),
        (_drop(*PRODUCT, "availableSizes"), "'availableSizes' is missing"),
        (_set_own_currency("USD"), "currency is not CAD"),
        # Missing while `product` (and its compareAtPrice) is intact: no fallback, which
        # would drop the compare-at and read a sale as "no sale".
        (_drop("props", "pageProps", "productData", "variants"), "'variants' is missing"),
        (_set_field_of_product_data("variants", []), "0 colour entries"),
        (_set_own_currency(None), "currency is missing"),
        (_set_field_of_product_data("product", "x"), "expected a product object"),
    ],
)
def test_unreadable_page_data_raises_parse_error(
    edit: Callable[[dict[str, Any]], None], message: str
) -> None:
    with pytest.raises(ParseError, match=message):
        fetch(edited_page(LIGHT_HOLD, edit))


@pytest.mark.parametrize(
    ("swap", "message"),
    [
        (lambda raw: raw.replace('"price":15.2,', '"price":NaN,', 1), "not valid JSON"),
        (lambda raw: raw[:-10], "not valid JSON"),
        (lambda raw: raw + "</script>" + OPEN + "{}", "more than one __NEXT_DATA__"),
    ],
)
def test_malformed_next_data_raises_parse_error(swap: Callable[[str], str], message: str) -> None:
    before, _, after = split_page(LIGHT_HOLD)
    raw = page(LIGHT_HOLD)[len(before) : len(page(LIGHT_HOLD)) - len(after)]
    assert '"price":15.2,' in raw
    with pytest.raises(ParseError, match=message):
        fetch(before + swap(raw) + after)


def test_missing_colour_field_is_a_parse_error_when_the_item_sets_a_colour() -> None:
    page_without_colour = edited_page(LIGHT_HOLD, _drop(*PRODUCT, "colour"))
    with pytest.raises(ParseError, match="'colour' is missing or not text"):
        fetch(page_without_colour, colour="black")
    assert fetch(page_without_colour).price_cents == 1520  # not needed without a colour


def test_duplicate_colour_entries_raise_parse_error() -> None:
    def duplicate(data: dict[str, Any]) -> None:
        variants = product_data(data)["variants"]
        variants.extend(copy.deepcopy([v for v in variants if v["handle"] == LIGHT_HOLD]))

    with pytest.raises(ParseError, match="2 colour entries"):
        fetch(edited_page(LIGHT_HOLD, duplicate))


def test_unclosed_next_data_raises_parse_error() -> None:
    with pytest.raises(ParseError, match="not closed"):
        fetch(OPEN + '{"props": {}}')


def test_fetcher_errors_pass_through() -> None:
    fetcher = FakeFetcher(error=NotFound("gone"))
    with pytest.raises(NotFound):
        GymsharkAdapter(GYMSHARK, fetcher=fetcher).fetch(item())


@pytest.mark.parametrize("overrides", [{"id": None}, {"store": "alphalete"}])
def test_unsaved_or_other_store_item_is_a_programming_error(overrides: dict[str, Any]) -> None:
    adapter, fetcher = adapter_serving(page(LIGHT_HOLD))
    with pytest.raises(ValueError, match="needs a saved gymshark item"):
        adapter.fetch(item(**overrides))
    assert fetcher.requests == []


# --- the meta-tag and ld+json fallback (F05c) -----------------------------------

LD_OPEN = '<script type="application/ld+json">'
FALLBACK_WARNING = "reading the meta-tag and ld+json fallback"


def without_next_data(name: str) -> str:
    """The page with the whole __NEXT_DATA__ script element removed, as F05a did."""
    before, _, after = split_page(name)
    return before[: before.rindex(OPEN)] + after[len("</script>") :]


def replaced(html: str, old: str, new: str) -> str:
    assert html.count(old) == 1, old
    return html.replace(old, new)


def with_ld_json(html: str, edit: Callable[[dict[str, Any]], None]) -> str:
    """`html` with its ld+json ProductGroup changed by `edit`."""
    start = html.index(LD_OPEN) + len(LD_OPEN)
    end = html.index("</script>", start)
    data = json.loads(html[start:end])
    edit(data)
    raw = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    return html[:start] + raw + html[end:]


def _ld_size(size: str, **offers: Any) -> Callable[[dict[str, Any]], None]:
    def edit(data: dict[str, Any]) -> None:
        for variant in data["hasVariant"]:
            if variant["size"] == size:
                variant["offers"].update(offers)

    return edit


def test_saved_page_without_next_data_falls_back(caplog: pytest.LogCaptureFixture) -> None:
    # The F05 acceptance case: 1520 from the meta tag, no compare-at, CAD, stock from ld+json.
    with caplog.at_level(logging.WARNING, logger="tracker.adapters.gymshark"):
        obs = fetch(page(f"{LIGHT_HOLD}-no-next-data"))
        sold_out = fetch(page(f"{LIGHT_HOLD}-no-next-data"), size="xxs")
    assert (obs.price_cents, obs.compare_at_cents, obs.currency, obs.in_stock) == (
        1520,
        None,
        "CAD",
        True,
    )
    assert sold_out.in_stock is False
    assert "page has no __NEXT_DATA__" in caplog.text
    assert FALLBACK_WARNING in caplog.text


def test_saved_fallback_fixture_matches_the_original_minus_next_data() -> None:
    assert page(f"{LIGHT_HOLD}-no-next-data") == without_next_data(LIGHT_HOLD)


@pytest.mark.parametrize(
    ("handle", "size", "price", "in_stock"),
    [
        (LIGHT_HOLD, "m", 1520, True),
        (LIGHT_HOLD, "xl", 1520, False),
        (LIFT, "m", 3250, True),  # "$32.50"
        (LIFT, "xxs", 3250, False),
        (VITAL, "xs", 7200, True),  # "$72": whole dollars drop the cents
        (VITAL, "l", 7200, False),
    ],
)
def test_fallback_reads_every_fixture_like_next_data_minus_compare_at(
    handle: str, size: str, price: int, in_stock: bool
) -> None:
    obs = fetch(without_next_data(handle), handle=handle, size=size)
    assert (obs.price_cents, obs.compare_at_cents, obs.currency, obs.in_stock) == (
        price,
        None,
        "CAD",
        in_stock,
    )
    assert str(obs.source_url) == f"https://ca.gymshark.com/products/{handle}"


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (_drop(*PRODUCT), "'product' is missing"),
        (_set_field_of_product_data("product", None), "'product' is missing"),
        (_drop("props", "pageProps", "productData"), "'productData' is missing"),
        (_drop("props", "pageProps"), "'pageProps' is missing"),
    ],
)
def test_unreachable_product_falls_back_with_a_warning(
    edit: Callable[[dict[str, Any]], None], reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="tracker.adapters.gymshark"):
        obs = fetch(edited_page(LIGHT_HOLD, edit))
    assert (obs.price_cents, obs.compare_at_cents, obs.in_stock) == (1520, None, True)
    assert reason in caplog.text
    assert FALLBACK_WARNING in caplog.text


@pytest.mark.parametrize(
    ("content", "cents"),
    [("$1,234.00", 123400), ("$1234.00", 123400), ("$72", 7200), ("$0.99", 99)],
)
def test_meta_price_formats(content: str, cents: int) -> None:
    html = replaced(without_next_data(LIGHT_HOLD), 'content="$15.20"', f'content="{content}"')
    assert fetch(html).price_cents == cents


@pytest.mark.parametrize(
    "content",
    [
        "15.20",  # no $
        "$15.2",  # one decimal
        "$15.205",
        "$1,23.00",  # bad grouping
        "CA$15.20",
        "$-1",
        "",
        "$15.20 CAD",
        "$١٥",  # non-ASCII digits
        "$99,999,999.00",  # over the database's limit
    ],
)
def test_unreadable_meta_price_is_a_parse_error(content: str) -> None:
    html = replaced(without_next_data(LIGHT_HOLD), 'content="$15.20"', f'content="{content}"')
    with pytest.raises(ParseError, match="twitter:data1"):
        fetch(html)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('content="Price"', 'content="Brand"', "twitter:label1"),
        ('name="twitter:label1"', 'name="twitter:other"', "twitter:label1"),
        ('name="twitter:data1"', 'name="twitter:other"', "no single twitter:data1"),
        (
            '<meta name="twitter:data1"',
            '<meta name="twitter:data1" content="$1.00"/><meta name="twitter:data1"',
            "no single twitter:data1",
        ),
    ],
)
def test_missing_or_ambiguous_meta_price_is_a_parse_error(old: str, new: str, message: str) -> None:
    with pytest.raises(ParseError, match=message):
        fetch(replaced(without_next_data(LIGHT_HOLD), old, new))


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_ld_size("s", priceCurrency="USD"), "currency is not CAD"),
        (_ld_size("s", priceCurrency=None), "ld\\+json currency is missing"),
        (
            lambda data: data.update(url="https://ca.gymshark.com/products/something-else"),
            "ld\\+json is for a different product",
        ),
        (lambda data: data.pop("url"), "ld\\+json is for a different product"),
        (lambda data: data.update({"@type": "Product"}), "no single ld\\+json ProductGroup"),
        (lambda data: data.pop("hasVariant"), "'hasVariant' is missing"),
        (lambda data: data["hasVariant"][2].pop("offers"), "expected a offers object"),
    ],
)
def test_unreadable_ld_json_is_a_parse_error(
    edit: Callable[[dict[str, Any]], None], message: str
) -> None:
    with pytest.raises(ParseError, match=message):
        fetch(with_ld_json(without_next_data(LIGHT_HOLD), edit))


def test_two_product_groups_are_a_parse_error() -> None:
    html = without_next_data(LIGHT_HOLD)
    start = html.index(LD_OPEN)
    block = html[start : html.index("</script>", start) + len("</script>")]
    with pytest.raises(ParseError, match="no single ld\\+json ProductGroup"):
        fetch(html.replace(block, block + block))


def test_unrelated_broken_ld_json_block_is_skipped() -> None:
    html = replaced(without_next_data(LIGHT_HOLD), LD_OPEN, LD_OPEN + "{oops</script>" + LD_OPEN)
    assert fetch(html).price_cents == 1520


@pytest.mark.parametrize(
    ("overrides", "message"),
    [({"size": "xxxl"}, "no size xxxl"), ({"colour": "white"}, "not in colour white")],
)
def test_fallback_variant_problems_raise_variant_missing(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(VariantMissing, match=message):
        fetch(without_next_data(LIGHT_HOLD), **overrides)


def test_fallback_matches_colour_case_insensitively() -> None:
    html = with_ld_json(without_next_data(LIGHT_HOLD), lambda data: data.update(color=" Black "))
    assert fetch(html, colour="black").price_cents == 1520


@pytest.mark.parametrize("availability", ["https://schema.org/PreOrder", None, 1])
def test_unrecognised_availability_records_unknown_stock(
    availability: Any, caplog: pytest.LogCaptureFixture
) -> None:
    html = with_ld_json(without_next_data(LIGHT_HOLD), _ld_size("s", availability=availability))
    with caplog.at_level(logging.WARNING, logger="tracker.adapters.gymshark"):
        obs = fetch(html)
    assert (obs.price_cents, obs.in_stock) == (1520, None)
    assert "stock unknown" in caplog.text


def test_fallback_never_reads_the_truncated_ld_json_price() -> None:
    html = with_ld_json(without_next_data(LIGHT_HOLD), _ld_size("s", price=1))
    assert fetch(html).price_cents == 1520
