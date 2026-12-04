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
is never used. The ld+json fallback is F05c.

Everything in the page is untrusted: only the fields above are read, each
type-checked, and error messages never include text the store sent.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from tracker.adapters.base import ParseError, VariantMissing
from tracker.config import MAX_TARGET_PRICE, Store
from tracker.http import Fetcher
from tracker.models import Item, Observation

log = logging.getLogger(__name__)

ACCEPT_HTML = "text/html"
_NEXT_DATA_OPEN = '<script id="__NEXT_DATA__" type="application/json">'
_SCRIPT_CLOSE = "</script>"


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
        product_data = _product_data(_next_data(page, url), url)

        product = _as_dict(product_data.get("product"), url, "product")
        if product.get("handle") != item.handle:
            raise ParseError(f"{url}: page data is for a different product")
        if item.colour is not None and _text(product, "colour", url) != item.colour:
            raise VariantMissing(f"{url}: product is not in colour {item.colour}")
        size = _pick_size(product, item, url)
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
        # has a known home, so its absence means the page shape changed (F05c falls back).
        variants = product_data.get("variants")
        if not isinstance(variants, list):
            raise ParseError(f"{url}: 'variants' is missing")
        own = [v for v in variants if isinstance(v, dict) and v.get("handle") == item.handle]
        if len(own) != 1:
            raise ParseError(f"{url}: no single colour entry for the viewed product")
        currency = own[0].get("currencyCode")
        if not isinstance(currency, str):
            raise ParseError(f"{url}: currency is missing")
        if currency != self.config.currency:
            raise ParseError(f"{url}: price currency is not {self.config.currency}")


def _next_data(page: str, url: str) -> dict[str, Any]:
    """The parsed `__NEXT_DATA__` JSON, with decimals as Decimal, never float."""
    start = page.find(_NEXT_DATA_OPEN)
    if start == -1:
        raise ParseError(f"{url}: page has no __NEXT_DATA__")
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
    props = _as_dict(data.get("props"), url, "props")
    page_props = _as_dict(props.get("pageProps"), url, "pageProps")
    return _as_dict(page_props.get("productData"), url, "productData")


def _pick_size(product: dict[str, Any], item: Item, url: str) -> dict[str, Any]:
    sizes = product.get("availableSizes")
    if not isinstance(sizes, list) or not sizes:
        raise ParseError(f"{url}: 'availableSizes' is missing")
    entries = [_as_dict(s, url, "size") for s in sizes]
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
        raise ParseError(f"{url}: product field {key!r} is not a price like 15.20")
    return int(amount * 100)


def _text(entry: dict[str, Any], key: str, url: str) -> str:
    """A text field, trimmed and casefolded. Missing or not text means the page changed
    (ParseError), so a renamed field is never mistaken for a watchlist problem."""
    value = entry.get(key)
    if not isinstance(value, str):
        raise ParseError(f"{url}: {key!r} is missing or not text")
    return value.strip().casefold()


def _as_dict(value: Any, url: str, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ParseError(f"{url}: expected a {what} object")
    return value
