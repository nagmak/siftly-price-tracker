"""Gymshark (ca.gymshark.com): one HTML product page per item, read from `__NEXT_DATA__`.

Gymshark's Shopify `.json` feed returns 403, so the adapter fetches the product
page and reads the Next.js page data embedded in it:

    <script id="__NEXT_DATA__" type="application/json">{...}</script>
    props.pageProps.productData.product        the viewed product (matched by handle)
        .price, .compareAtPrice                 decimal numbers (compareAtPrice null = no sale)
        .colour                                 one colour per handle
        .availableSizes[].size / .inStock       the watched size and its stock
    props.pageProps.productData.variants[]      the product's colours, each with its own
        .handle, .currencyCode                  handle; the viewed one carries the currency

The page also holds other products' prices (other colours, recommendations, "get
the look"), so nothing is read outside the viewed product and its own variant
entry. `availableSizes[].price` is truncated to whole dollars (15 for 15.20) and
is never used.

Fallback, with a warning, only when the viewed product can't be reached: no
`__NEXT_DATA__`, or `props` / `pageProps` / `productData` / `product` absent or
null. Anything else that is missing or wrong while `product` is there (a bad
price, a missing `compareAtPrice` key, another product's handle, no `variants`,
no currency or another one, a renamed size key, a non-object `product`) stays a
ParseError: the fallback has no compare-at price, so falling back while a valid
`compareAtPrice` sits in the page would quietly read a sale as "no sale".

    <meta name="twitter:label1" content="Price">    must be "Price"
    <meta name="twitter:data1" content="$15.20">    the price ("$72" for whole dollars)
    <script type="application/ld+json">             one ProductGroup, its url ending
        .color                                      in /products/<handle>
        .hasVariant[].size                          the watched size
        .hasVariant[].offers.priceCurrency          currency
        .hasVariant[].offers.availability           .../InStock or .../OutOfStock

ld+json's `offers.price` is truncated to whole dollars too and is never used. The
fallback's `compare_at_cents` is always None.

Everything in the page is untrusted: only the fields above are read, each
type-checked, and error messages never include text the store sent.
"""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from tracker.adapters.base import ParseError, VariantMissing
from tracker.config import MAX_TARGET_PRICE, Store
from tracker.http import Fetcher
from tracker.models import Item, Observation

log = logging.getLogger(__name__)

ACCEPT_HTML = "text/html"
_NEXT_DATA_OPEN = '<script id="__NEXT_DATA__" type="application/json">'
_SCRIPT_CLOSE = "</script>"
# "$15.20", "$72", "$1,234.00", "$1234.00". ASCII digits only (\d would accept others).
_META_PRICE = re.compile(r"\$((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{2})?)")


class _ShapeChanged(ParseError):
    """The `__NEXT_DATA__` structure is gone: read the meta-tag and ld+json fallback."""


@dataclass
class GymsharkAdapter:
    """Reads ca.gymshark.com product pages. Satisfies `StoreAdapter`."""

    config: Store
    fetcher: Fetcher
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    @property
    def store(self) -> str:
        return self.config.name

    def fetch(self, item: Item) -> Observation:
        if item.id is None or item.store != self.store:
            raise ValueError(f"{self.store}: needs a saved {self.store} item, got {item!r}")
        # Built from the allowlisted domain and the validated handle, never item.url.
        url = f"https://{self.config.domain}/products/{item.handle}"
        page = self.fetcher.get(url, accept=ACCEPT_HTML).text()
        try:
            return self._from_next_data(page, item, url)
        except _ShapeChanged as exc:
            log.warning("%s; reading the meta-tag and ld+json fallback (no compare-at)", exc)
            return self._from_fallback(page, item, url)

    def _from_next_data(self, page: str, item: Item, url: str) -> Observation:
        product_data = _product_data(_next_data(page, url), url)

        product = _as_dict(product_data.get("product"), url, "product", fall_back_if_missing=True)
        if product.get("handle") != item.handle:
            raise ParseError(f"{url}: page data is for a different product")
        if item.colour is not None and _text(product, "colour", url) != item.colour:
            raise VariantMissing(f"{url}: product is not in colour {item.colour}")
        size = _pick_size(_entries(product, "availableSizes", url), item, url)
        self._check_currency(product_data, item, url)

        price = _cents(product.get("price"), "price", url)
        # null means "no sale"; a missing key means the page changed, so it must not
        # silently read as "no sale".
        if "compareAtPrice" not in product:
            raise ParseError(f"{url}: 'compareAtPrice' is missing")
        compare_at = _cents(product["compareAtPrice"], "compareAtPrice", url, optional=True)
        return Observation(
            item_id=item.id,
            observed_at=self.now(),
            price_cents=price,
            # Keep compare-at only when it's a real "was" price, so it means "shown as a sale".
            compare_at_cents=compare_at if compare_at is not None and compare_at > price else None,
            currency=self.config.currency,
            in_stock=_in_stock(size, url),
            source_url=url,
        )

    def _check_currency(self, product_data: dict[str, Any], item: Item, url: str) -> None:
        # Stricter than Shopify, where a missing currency is accepted: here the currency
        # has a known home, so its absence means the page shape changed. No fallback: the
        # product's compareAtPrice is still here, and the fallback would drop it.
        variants = product_data.get("variants")
        if not isinstance(variants, list):
            raise ParseError(f"{url}: 'variants' is missing")
        own = [v for v in variants if isinstance(v, dict) and v.get("handle") == item.handle]
        if len(own) != 1:
            raise ParseError(f"{url}: {len(own)} colour entries for the viewed product")
        currency = own[0].get("currencyCode")
        if not isinstance(currency, str):
            raise ParseError(f"{url}: currency is missing")
        self._check_currency_is_ours(currency, url)

    def _check_currency_is_ours(self, currency: str, url: str) -> None:
        if currency != self.config.currency:
            raise ParseError(f"{url}: price currency is not {self.config.currency}")

    def _from_fallback(self, page: str, item: Item, url: str) -> Observation:
        head = _PageReader.read(page)
        price = _meta_price(head.metas, url)
        group = _product_group(head.ld_json, item, url)
        if item.colour is not None and _text(group, "color", url) != item.colour:
            raise VariantMissing(f"{url}: product is not in colour {item.colour}")
        size = _pick_size(_entries(group, "hasVariant", url), item, url)
        offers = _as_dict(size.get("offers"), url, "offers")
        currency = offers.get("priceCurrency")
        if not isinstance(currency, str):
            raise ParseError(f"{url}: ld+json currency is missing")
        self._check_currency_is_ours(currency, url)
        return Observation(
            item_id=item.id,
            observed_at=self.now(),
            price_cents=price,
            compare_at_cents=None,  # neither the meta tag nor ld+json has one
            currency=self.config.currency,
            in_stock=_availability(offers, url),
            source_url=url,
        )


class _PageReader(HTMLParser):
    """Collects `<meta name=... content=...>` values and ld+json script bodies."""

    def __init__(self) -> None:
        super().__init__()
        self.metas: dict[str, list[str]] = {}
        self.ld_json: list[str] = []
        self._in_ld_json = False

    @classmethod
    def read(cls, page: str) -> "_PageReader":
        reader = cls()
        reader.feed(page)
        reader.close()
        return reader

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "meta" and values.get("name") is not None:
            self.metas.setdefault(values["name"], []).append(values.get("content") or "")
        elif tag == "script" and (values.get("type") or "").strip().lower() == (
            "application/ld+json"
        ):
            self._in_ld_json = True
            self.ld_json.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_ld_json = False

    def handle_data(self, data: str) -> None:
        if self._in_ld_json:
            self.ld_json[-1] += data


def _meta_price(metas: dict[str, list[str]], url: str) -> int:
    if metas.get("twitter:label1") != ["Price"]:
        raise ParseError(f"{url}: no single twitter:label1 meta tag saying Price")
    contents = metas.get("twitter:data1", [])
    if len(contents) != 1:
        raise ParseError(f"{url}: no single twitter:data1 meta tag")
    match = _META_PRICE.fullmatch(contents[0].strip())
    if match is None:
        raise ParseError(f"{url}: 'twitter:data1' is not a price like $15.20")
    return _cents(Decimal(match[1].replace(",", "")), "twitter:data1", url)


def _product_group(scripts: list[str], item: Item, url: str) -> dict[str, Any]:
    """The one ld+json ProductGroup, checked to be the viewed product."""
    groups = []
    for script in scripts:
        try:
            data = json.loads(script, parse_float=Decimal, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            continue  # an unrelated broken block shouldn't sink the fallback
        for entry in data if isinstance(data, list) else [data]:
            if isinstance(entry, dict) and entry.get("@type") == "ProductGroup":
                groups.append(entry)
    if len(groups) != 1:
        raise ParseError(f"{url}: no single ld+json ProductGroup")
    group_url = groups[0].get("url")
    if not isinstance(group_url, str) or urlsplit(group_url).path.rstrip("/") != (
        f"/products/{item.handle}"
    ):
        raise ParseError(f"{url}: ld+json is for a different product")
    return groups[0]


def _availability(offers: dict[str, Any], url: str) -> bool | None:
    value = offers.get("availability")
    stock = value.rsplit("/", 1)[-1] if isinstance(value, str) else None
    if stock == "InStock":
        return True
    if stock == "OutOfStock":
        return False
    log.warning("%s: stock unknown: ld+json availability not recognised", url)
    return None


def _next_data(page: str, url: str) -> dict[str, Any]:
    """The parsed `__NEXT_DATA__` JSON, with decimals as Decimal, never float."""
    start = page.find(_NEXT_DATA_OPEN)
    if start == -1:
        raise _ShapeChanged(f"{url}: page has no __NEXT_DATA__")
    if page.find(_NEXT_DATA_OPEN, start + 1) != -1:
        raise ParseError(f"{url}: page has more than one __NEXT_DATA__")
    start += len(_NEXT_DATA_OPEN)
    # Safe: Next.js escapes "<" inside the JSON, so the first </script> ends it.
    end = page.find(_SCRIPT_CLOSE, start)
    if end == -1:
        raise ParseError(f"{url}: __NEXT_DATA__ is not closed")
    try:
        data = json.loads(page[start:end], parse_float=Decimal, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:  # bad JSON, NaN/Infinity, nesting too deep
        raise ParseError(f"{url}: __NEXT_DATA__ is not valid JSON") from exc
    return _as_dict(data, url, "__NEXT_DATA__")


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not allowed")


def _product_data(data: dict[str, Any], url: str) -> dict[str, Any]:
    props = _as_dict(data.get("props"), url, "props", fall_back_if_missing=True)
    page_props = _as_dict(props.get("pageProps"), url, "pageProps", fall_back_if_missing=True)
    return _as_dict(page_props.get("productData"), url, "productData", fall_back_if_missing=True)


def _entries(container: dict[str, Any], key: str, url: str) -> list[dict[str, Any]]:
    """A non-empty list of objects, e.g. the sizes."""
    values = container.get(key)
    if not isinstance(values, list) or not values:
        raise ParseError(f"{url}: {key!r} is missing")
    return [_as_dict(v, url, "size") for v in values]


def _pick_size(entries: list[dict[str, Any]], item: Item, url: str) -> dict[str, Any]:
    if item.size is None:
        if len(entries) == 1:  # one-size products (e.g. straps)
            return entries[0]
        raise VariantMissing(f"{url}: product has {len(entries)} sizes; set size in the watchlist")
    matches = [s for s in entries if _text(s, "size", url) == item.size]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise VariantMissing(f"{url}: no size {item.size}")
    raise VariantMissing(f"{url}: {len(matches)} entries for size {item.size}")


def _in_stock(size: dict[str, Any], url: str) -> bool | None:
    in_stock = size.get("inStock")
    if isinstance(in_stock, bool):
        return in_stock
    log.warning("%s: stock unknown: size has no inStock flag", url)
    return None


def _cents(value: Any, key: str, url: str, optional: bool = False) -> int | None:
    """A JSON number like 15.2 or 72 (parsed as Decimal or int) as integer cents."""
    if value is None and optional:
        return None
    try:
        # bool is an int subclass; floats can't occur (parse_float=Decimal) but are refused too.
        amount = (
            Decimal(value)
            if isinstance(value, int | Decimal) and not isinstance(value, bool)
            else None
        )
        # Finite, whole cents, and small enough for the database's integer column.
        valid = (
            amount is not None
            and amount.is_finite()
            and 0 <= amount <= MAX_TARGET_PRICE
            and amount == round(amount, 2)
        )
    except InvalidOperation:  # e.g. 1e30: too many digits to round
        valid = False
    if not valid:
        raise ParseError(f"{url}: {key!r} is not a price like 15.20")
    return int(amount * 100)


def _text(entry: dict[str, Any], key: str, url: str) -> str:
    """A text field, trimmed and casefolded. Missing or not text means the page changed
    (ParseError), so a renamed field is never mistaken for a watchlist problem."""
    value = entry.get(key)
    if not isinstance(value, str):
        raise ParseError(f"{url}: {key!r} is missing or not text")
    return value.strip().casefold()


def _as_dict(value: Any, url: str, what: str, fall_back_if_missing: bool = False) -> dict[str, Any]:
    """`value` as an object. Absent or null is `_ShapeChanged` when `fall_back_if_missing`."""
    if value is None and fall_back_if_missing:
        raise _ShapeChanged(f"{url}: {what!r} is missing")
    if not isinstance(value, dict):
        raise ParseError(f"{url}: expected a {what} object")
    return value
