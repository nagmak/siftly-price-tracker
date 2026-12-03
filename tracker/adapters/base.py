"""What every store adapter shares: the interface, the typed errors and the HTTP client.

Adapters are deterministic code (.claude/rules/adapters.md): fetch one product,
parse only the fields Siftly needs, and return an `Observation`, or raise one of
the errors below. Retries, politeness delays and the domain allowlist are the
run loop's job (F06).
"""

from typing import Protocol, runtime_checkable

import httpx

from tracker.models import Item, Observation

USER_AGENT = "Mozilla/5.0"
TIMEOUT_SECONDS = 15.0


class AdapterError(Exception):
    """Base class: a product couldn't be read. The message says which and why."""


class NotFound(AdapterError):
    """404, or a redirect (the product moved or was removed; update the watchlist)."""


class Blocked(AdapterError):
    """403 or 429: the store refused us. Retrying now won't help."""


class Unavailable(AdapterError):
    """5xx, a timeout or a connection error: temporary, so F06 retries it."""


class VariantMissing(AdapterError):
    """The product exists but has no variant with the watched size and colour."""


class ParseError(AdapterError):
    """The response doesn't have the shape we expect (a field missing or renamed)."""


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


def get(client: httpx.Client, url: str) -> httpx.Response:
    """GET `url` and return a 2xx response, or raise the matching AdapterError."""
    try:
        response = client.get(url)
    except httpx.TimeoutException as exc:
        raise Unavailable(f"{url}: timed out") from exc
    except httpx.TransportError as exc:
        raise Unavailable(f"{url}: connection failed ({type(exc).__name__})") from exc

    status = response.status_code
    if response.is_success:
        return response
    if response.is_redirect:
        where = response.headers.get("location", "?")
        raise NotFound(f"{url}: redirected to {where} (not followed)")
    if status == 404:
        raise NotFound(f"{url}: 404 not found")
    if status in (403, 429):
        raise Blocked(f"{url}: {status} refused by the store")
    if status >= 500:
        raise Unavailable(f"{url}: {status} server error")
    raise AdapterError(f"{url}: unexpected status {status}")
