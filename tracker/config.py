"""Load and validate config/stores.yaml and config/watchlist.yaml.

Both loaders collect every problem and raise one ConfigError whose lines each
name the file, the entry and what's wrong. YAML is parsed with a SafeLoader that
also rejects duplicate keys, so a config file can't run code or silently
override a value.
"""

import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from tracker.models import Currency, HttpsUrl, Item

CONFIG_DIR_ENV = "SIFTLY_CONFIG_DIR"
STORES_FILE = "stores.yaml"
WATCHLIST_FILE = "watchlist.yaml"
MIN_DELAY_SECONDS = 5  # politeness floor from docs/SPEC.md
MAX_TARGET_PRICE = Decimal("21474836.47")  # Postgres integer max, in dollars

# Used with fullmatch: in Python, "$" also matches before a trailing newline.
_STORE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
_PRODUCT_PATH = re.compile(r"/products/(?P<handle>[a-z0-9][a-z0-9-]*)/?")


class ConfigError(ValueError):
    """A config file is missing or invalid. The message lists every problem."""


class Store(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    adapter: Literal["gymshark", "shopify"]
    domain: str = Field(pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
    currency: Currency
    delay_seconds: float = Field(ge=MIN_DELAY_SECONDS, allow_inf_nan=False)


class _WatchEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    store: str = Field(min_length=1)
    url: HttpsUrl
    size: str | None = Field(default=None, min_length=1)
    colour: str | None = Field(default=None, min_length=1)
    # Upper bound: the cents value must fit the items.target_price_cents integer column.
    target_price: Decimal | None = Field(default=None, gt=0, le=MAX_TARGET_PRICE, decimal_places=2)

    @field_validator("target_price", mode="before")
    @classmethod
    def _exact_decimal(cls, value: Any) -> Any:
        # YAML reads 20.00 as a float; go through str so 19.99 stays 19.99.
        if isinstance(value, bool):
            raise ValueError("must be a price like 20.00")
        return Decimal(str(value)) if isinstance(value, float | int) else value

    @field_validator("size", "colour", mode="before")
    @classmethod
    def _as_text(cls, value: Any) -> Any:
        # YAML reads size: 32 as an int and colour: no as False.
        if isinstance(value, bool):
            raise ValueError("must be text; quote words like 'no' or 'on'")
        return str(value) if isinstance(value, int | float) else value

    @field_validator("size", "colour")
    @classmethod
    def _casefold(cls, value: str | None) -> str | None:
        # Stored folded so the items unique key also treats "S" and "s" as one variant.
        return None if value is None else value.casefold()


def config_dir() -> Path:
    """$SIFTLY_CONFIG_DIR, else ./config in the folder `siftly` runs from (the repo root).

    Not relative to this file: an installed package has no config/ next to it.
    """
    return Path(os.environ.get(CONFIG_DIR_ENV) or "config")


def load_stores(path: Path | None = None) -> dict[str, Store]:
    path = path or config_dir() / STORES_FILE
    data = _read_yaml(path)
    if not isinstance(data, dict) or not data:
        raise ConfigError(f"{path}: expected a mapping of store name -> settings")
    stores: dict[str, Store] = {}
    problems: list[str] = []
    for name, settings in data.items():
        where = f"{path}: store {name!r}"
        if not isinstance(settings, dict):
            problems.append(f"{where}: expected adapter, domain, currency, delay_seconds")
            continue
        # YAML turns bare on/yes/no into booleans and 123 into an int; never str() them.
        if not isinstance(name, str) or not _STORE_NAME.fullmatch(name):
            problems.append(
                f"{where}: name: must be lowercase letters, digits, - or _ "
                "(quote words like 'on' or 'yes')"
            )
            continue
        if "name" in settings:  # the mapping key is the name; don't let it disagree
            problems.append(f"{where}: name: not allowed, the store's key is its name")
            continue
        try:
            stores[name] = Store.model_validate({**settings, "name": name})
        except ValidationError as exc:
            problems.extend(_describe(where, exc))
    _raise_if(problems)
    return stores


def load_watchlist(path: Path | None = None, stores: dict[str, Store] | None = None) -> list[Item]:
    """Validate the watchlist against the stores and return one Item per entry."""
    path = path or config_dir() / WATCHLIST_FILE
    hint = f" (see {STORES_FILE})" if stores is None else ""
    stores = load_stores() if stores is None else stores
    data = _read_yaml(path, hint="copy config/watchlist.example.yaml to start")
    if data is None:  # empty or fully commented out: watch nothing
        data = []
    if not isinstance(data, list):
        raise ConfigError(f"{path}: expected a list of items")

    items: list[Item] = []
    seen: dict[tuple[str, str, str | None, str | None], int] = {}  # variant key -> item
    problems: list[str] = []
    for number, raw in enumerate(data, start=1):
        where = f"{path}: item {number} ({_item_label(raw)})"
        if not isinstance(raw, dict):
            problems.append(f"{where}: expected store, url and optional size/colour/target_price")
            continue
        try:
            entry = _WatchEntry.model_validate(raw)
        except ValidationError as exc:
            problems.extend(_describe(where, exc))
            continue

        store = stores.get(entry.store)
        if store is None:
            problems.append(f"{where}: unknown store {entry.store!r}{hint}")
            continue
        try:
            parts = urlsplit(entry.url)
        except ValueError as exc:  # e.g. an unclosed IPv6 bracket
            problems.append(f"{where}: url: {exc}")
            continue
        # Compare the whole netloc, not just the hostname, so a port or
        # user:password@ can't ride along on an allowlisted domain. Hosts are
        # case-insensitive; ASCII only, as for the path below.
        netloc = parts.netloc.lower() if parts.netloc.isascii() else parts.netloc
        if netloc != store.domain:
            problems.append(
                f"{where}: url host {parts.netloc!r} is not {entry.store}'s domain {store.domain!r}"
            )
            continue
        # Shopify handles are case-insensitive; pasted links can keep capitals.
        # ASCII only, so a lookalike such as the Kelvin sign can't lowercase to "k".
        match = parts.path.isascii() and _PRODUCT_PATH.fullmatch(parts.path.lower())
        if not match or parts.query or parts.fragment:
            problems.append(f"{where}: url must be a product page like /products/<handle>")
            continue

        key = (entry.store, match["handle"], entry.size, entry.colour)
        if key in seen:
            problems.append(f"{where}: same product and variant as item {seen[key]}")
            continue
        seen[key] = number
        items.append(
            Item(
                store=entry.store,
                handle=match["handle"],
                url=entry.url,
                size=entry.size,
                colour=entry.colour,
                target_price_cents=(
                    None if entry.target_price is None else int(entry.target_price * 100)
                ),
            )
        )
    _raise_if(problems)
    return items


def _read_yaml(path: Path, hint: str = "") -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"{path}: not found" + (f" ({hint})" if hint else "")) from None
    except (OSError, UnicodeDecodeError) as exc:  # a directory, no permission, not UTF-8
        raise ConfigError(f"{path}: cannot read: {exc}") from None
    try:
        return yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 (a SafeLoader)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML: {exc}") from None


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects a key repeated in one mapping (safe_load keeps the last)."""


def _construct_unique_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode) -> dict:
    seen = []  # a list, not a set: a list key can't be hashed; construct_mapping reports it
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":  # `<<: *anchor`; explicit keys override
            continue
        key = loader.construct_object(key_node)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                "while reading a mapping",
                node.start_mark,
                f"duplicate key {key!r}",
                key_node.start_mark,
            )
        seen.append(key)
    return loader.construct_mapping(node)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def _item_label(raw: Any) -> str:
    """The item's url for error messages, if it is short, one-line text."""
    if not isinstance(raw, dict):
        return "not a mapping"
    url = raw.get("url")
    if url is None:
        return "no url"
    if isinstance(url, str) and url.isprintable() and len(url) <= 200:
        return url
    return "url not shown"


def _describe(where: str, exc: ValidationError) -> list[str]:
    problems = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err["loc"]) or "entry"
        message = err["msg"]
        if err["type"] == "string_pattern_mismatch" and field == "url":
            message = "must be an https:// URL"
        problems.append(f"{where}: {field}: {message}")
    return problems


def _raise_if(problems: list[str]) -> None:
    if problems:
        raise ConfigError("\n".join(problems))
