"""What every store adapter shares: the interface, the typed errors and the HTTP client.

Adapters are deterministic code (.claude/rules/adapters.md): fetch one product,
parse only the fields Siftly needs, and return an `Observation`, or raise one of
the errors below. Retries, politeness delays and the domain allowlist are the
run loop's job (F06).

Everything a store sends is untrusted (security.md): `get()` caps the body size,
and error messages never include text from the response.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

import httpx

from tracker.models import Item, Observation

USER_AGENT = "Mozilla/5.0"
TIMEOUT_SECONDS = 15.0
MAX_BODY_BYTES = 5_000_000  # decoded size; a product page or .json is far smaller

_HOST = re.compile(r"[a-z0-9.-]{1,253}")


class AdapterError(Exception):
    """Base class: a product couldn't be read. Not retried unless it's `Unavailable`."""


class NotFound(AdapterError):
    """404, 410, or a redirect (the product moved or was removed; update the watchlist)."""


class Blocked(AdapterError):
    """403 or 429: the store refused us. Retrying now won't help."""


class RateLimited(Blocked):
    """429: the store asked us to slow down. Stop requesting it for the rest of the run."""

    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after  # seconds, parsed by us; None if not sent or unusable


class Unavailable(AdapterError):
    """5xx, a timeout, a connection error or a broken body: temporary, so F06 retries it."""


class VariantMissing(AdapterError):
    """The product exists but has no variant with the watched size and colour."""


class ParseError(AdapterError):
    """The response isn't the shape we expect (a field missing or renamed, too big, not JSON)."""


@dataclass(frozen=True)
class Fetched:
    """A successful (2xx) response body, already size-checked."""

    url: str
    body: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError as exc:  # also covers bad UTF-8
            raise ParseError(f"{self.url}: response is not valid JSON") from exc

    def text(self) -> str:
        try:
            return self.body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ParseError(f"{self.url}: response is not valid UTF-8") from exc


@runtime_checkable
class StoreAdapter(Protocol):
    """One store. `fetch` makes at most one product request per call."""

    store: str

    def fetch(self, item: Item) -> Observation: ...


def http_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """The client every adapter uses. `transport` lets tests serve fixtures offline.

    Redirects are not followed, so a redirect can't take a request off the
    store's allowlisted domain. `trust_env=False` ignores proxy settings and
    ~/.netrc, so no local credentials are ever sent to a store.
    """
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    )


def get(client: httpx.Client, url: str) -> Fetched:
    """GET `url`: return its body (at most MAX_BODY_BYTES), or raise an AdapterError.

    No httpx exception escapes, so a caller only ever handles AdapterError.
    """
    try:
        with client.stream("GET", url) as response:
            _raise_for_status(response, url)
            return Fetched(url=url, body=_read_capped(response, url))
    except AdapterError:
        raise
    except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
        raise AdapterError(f"{url}: not a fetchable URL ({type(exc).__name__})") from exc
    except httpx.TimeoutException as exc:
        raise Unavailable(f"{url}: timed out") from exc
    except (httpx.TransportError, httpx.DecodingError) as exc:
        raise Unavailable(f"{url}: connection or body failed ({type(exc).__name__})") from exc
    except httpx.HTTPError as exc:
        raise AdapterError(f"{url}: request failed ({type(exc).__name__})") from exc


def _raise_for_status(response: httpx.Response, url: str) -> None:
    status = response.status_code
    if response.is_success:
        return
    if response.is_redirect:
        raise NotFound(f"{url}: redirected to {_safe_host(response)} (not followed)")
    if status in (404, 410):
        raise NotFound(f"{url}: {status} not found")
    if status in (403, 429):
        raise Blocked(f"{url}: {status} refused by the store")
    if status >= 500:
        raise Unavailable(f"{url}: {status} server error")
    raise AdapterError(f"{url}: unexpected status {status}")


def _safe_host(response: httpx.Response) -> str:
    """The redirect target's host if it looks like one, else a placeholder.

    The Location header is store-controlled text, so only a validated hostname
    goes into the error message (never a path, query or free text).
    """
    try:
        host = urlsplit(response.headers.get("location", "")).hostname or ""
    except ValueError:
        host = ""
    return host if _HOST.fullmatch(host) else "another location"


def _read_capped(response: httpx.Response, url: str) -> bytes:
    body = bytearray()
    for chunk in response.iter_bytes():  # decoded bytes, so gzip bombs count too
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise ParseError(f"{url}: response is larger than {MAX_BODY_BYTES:,} bytes")
    return bytes(body)
