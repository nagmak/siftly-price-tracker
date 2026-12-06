"""Shopify stores (Alphalete): one `/products/<handle>.json` request per item.

`.json` has decimal prices, compare-at prices, option names and the product's
tags. It has no per-variant stock field, but Alphalete tags each product with
`inventory-instock:<size>` for every size in stock, so stock comes from those
tags (tests check they agree with `.js`'s `available` in the saved fixtures).
When stock can't be read that way (no such tags, or options beyond Size, which
a size tag can't tell apart), the price is still recorded with
`in_stock = None` (unknown) and a warning is logged. There is never a second
request: the politeness rule is one request per product per run.

Everything in the response is untrusted: only the fields below are read, each
type-checked, and a price that can't be read is a ParseError.
"""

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

_OPTION_NAMES = {"size": ("size",), "colour": ("colour", "color")}
_INSTOCK_TAG = "inventory-instock:"


@dataclass
class ShopifyAdapter:
    """Reads one Shopify store. A new Shopify store needs only a stores.yaml entry."""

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
        url = f"https://{self.config.domain}/products/{item.handle}.json"
        body = _as_dict(self.fetcher.get(url).json(), url, "response")
        product = _as_dict(body.get("product"), url, "product")
        if product.get("handle") != item.handle:
            raise ParseError(f"{url}: response is for a different product")
        names = _option_names(product, url)
        variant = _pick_variant(product, names, item, url)
        currency = variant.get("price_currency")
        if currency is not None and currency != self.config.currency:
            raise ParseError(f"{url}: price currency is not {self.config.currency}")
        price = _cents(variant, "price", url)
        # null means "no sale"; a missing key means the response changed, so it must not
        # silently read as "no sale".
        if "compare_at_price" not in variant:
            raise ParseError(f"{url}: variant field 'compare_at_price' is missing")
        compare_at = _cents(variant, "compare_at_price", url, optional=True)
        return Observation(
            item_id=item.id,
            observed_at=self.now(),
            price_cents=price,
            # Shopify repeats the price as compare-at when nothing is on sale; keep it
            # only when it's a real "was" price, so compare_at_cents means "shown as a sale".
            compare_at_cents=compare_at if compare_at is not None and compare_at > price else None,
            currency=self.config.currency,
            in_stock=_in_stock(product, names, variant, url),
            source_url=url,
        )


def _option_names(product: dict[str, Any], url: str) -> list[str]:
    options = product.get("options")
    if not isinstance(options, list):
        raise ParseError(f"{url}: 'options' is missing")
    return [str(_as_dict(o, url, "option").get("name", "")).casefold() for o in options]


def _pick_variant(
    product: dict[str, Any], names: list[str], item: Item, url: str
) -> dict[str, Any]:
    variants = product.get("variants")
    if not isinstance(variants, list) or not variants:
        raise ParseError(f"{url}: 'variants' is missing")

    wanted: dict[str, str] = {}  # optionN key -> casefolded value
    for attr, value in (("size", item.size), ("colour", item.colour)):
        if value is None:
            continue
        index = next((i for i, n in enumerate(names) if n in _OPTION_NAMES[attr]), None)
        if index is None:
            raise VariantMissing(f"{url}: product has no {attr} option, but the item sets one")
        wanted[f"option{index + 1}"] = value  # already casefolded by the watchlist loader

    matches = [
        v
        for v in (_as_dict(v, url, "variant") for v in variants)
        if all(str(v.get(key) or "").casefold() == value for key, value in wanted.items())
    ]
    if len(matches) == 1:
        return matches[0]
    watched = ", ".join(f"{a} {v}" for a, v in (("size", item.size), ("colour", item.colour)) if v)
    if not matches:
        raise VariantMissing(f"{url}: no variant with {watched or 'no size or colour'}")
    raise VariantMissing(
        f"{url}: {len(matches)} variants match {watched or 'no size or colour'}; "
        "set size and/or colour in the watchlist"
    )


def _in_stock(
    product: dict[str, Any], names: list[str], variant: dict[str, Any], url: str
) -> bool | None:
    """True/False from the inventory-instock tags, or None (unknown) with a warning."""
    if names != ["size"]:
        log.warning("%s: stock unknown: product has options other than Size", url)
        return None
    tags = product.get("tags")
    if isinstance(tags, str):  # Shopify's .json joins tags with ", "
        tags = tags.split(",")
    if not isinstance(tags, list):
        tags = []
    in_stock_sizes = {
        t.strip()[len(_INSTOCK_TAG) :].strip().casefold()
        for t in tags
        if isinstance(t, str) and t.strip().casefold().startswith(_INSTOCK_TAG)
    }
    if not in_stock_sizes:
        log.warning("%s: stock unknown: no inventory-instock tags", url)
        return None
    # Tags list only the sizes in stock, so a size that isn't tagged is sold out.
    return str(variant.get("option1") or "").casefold() in in_stock_sizes


def _cents(variant: dict[str, Any], key: str, url: str, optional: bool = False) -> int | None:
    """A decimal price string like "60.00" as integer cents."""
    value = variant.get(key)
    if value is None and optional:
        return None
    try:
        # str only: a JSON number would arrive as a float, which money never is.
        amount = Decimal(value) if isinstance(value, str) else None
        # Finite, whole cents, and small enough for the database's integer column.
        valid = (
            amount is not None
            and amount.is_finite()
            and 0 <= amount <= MAX_TARGET_PRICE
            and amount == round(amount, 2)
        )
    except InvalidOperation:  # e.g. "1e30": too many digits to round
        valid = False
    if not valid:
        raise ParseError(f"{url}: variant field {key!r} is not a price like 60.00")
    return int(amount * 100)


def _as_dict(value: Any, url: str, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ParseError(f"{url}: expected a {what} object")
    return value
