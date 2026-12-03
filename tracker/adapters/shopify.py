"""Shopify stores (Alphalete): one `/products/<handle>.js` request per item.

The `.js` endpoint has everything in one request: prices in cents,
compare-at prices, option names and per-variant stock. (`.json` has decimal
strings and no stock, so using it would need a second request; the politeness
rule is one request per product per run.) Currency comes from the store's
config; `tests/test_shopify_adapter.py` checks it matches `.json`'s
`price_currency` in the saved fixtures.

Everything in the response is untrusted: only the fields below are read, each
type-checked, and anything unexpected is a ParseError.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from tracker.adapters.base import ParseError, VariantMissing, get, http_client
from tracker.config import Store
from tracker.models import Item, Observation

_OPTION_NAMES = {"size": ("size",), "colour": ("colour", "color")}


@dataclass
class ShopifyAdapter:
    """Reads one Shopify store. A new Shopify store needs only a stores.yaml entry."""

    config: Store
    client: httpx.Client = field(default_factory=http_client)
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    @property
    def store(self) -> str:
        return self.config.name

    def fetch(self, item: Item) -> Observation:
        if item.id is None or item.store != self.store:
            raise ValueError(f"{self.store}: needs a saved {self.store} item, got {item!r}")
        # Built from the allowlisted domain and the validated handle, never item.url.
        url = f"https://{self.config.domain}/products/{item.handle}.js"
        product = _as_dict(get(self.client, url).json(), url, "product")
        if product.get("handle") != item.handle:
            raise ParseError(f"{url}: response is for a different product")
        variant = _pick_variant(product, item, url)
        price = _cents(variant, "price", url)
        compare_at = _cents(variant, "compare_at_price", url, optional=True)
        in_stock = variant.get("available")
        if not isinstance(in_stock, bool):
            raise ParseError(f"{url}: variant field 'available' is missing or not true/false")
        return Observation(
            item_id=item.id,
            observed_at=self.now(),
            price_cents=price,
            # Shopify repeats the price as compare-at when nothing is on sale; keep it
            # only when it's a real "was" price, so compare_at_cents means "shown as a sale".
            compare_at_cents=compare_at if compare_at is not None and compare_at > price else None,
            currency=self.config.currency,
            in_stock=in_stock,
            source_url=url,
        )


def _pick_variant(product: dict[str, Any], item: Item, url: str) -> dict[str, Any]:
    options = product.get("options")
    variants = product.get("variants")
    if not isinstance(options, list) or not isinstance(variants, list) or not variants:
        raise ParseError(f"{url}: 'options' or 'variants' is missing")
    names = [str(_as_dict(o, url, "option").get("name", "")).casefold() for o in options]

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


def _cents(variant: dict[str, Any], key: str, url: str, optional: bool = False) -> int | None:
    value = variant.get(key)
    if value is None and optional:
        return None
    # bool is an int subclass in Python; a price of True is a broken response.
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ParseError(f"{url}: variant field {key!r} is not a whole number of cents")
    return value


def _as_dict(value: Any, url: str, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ParseError(f"{url}: expected a {what} object")
    return value
