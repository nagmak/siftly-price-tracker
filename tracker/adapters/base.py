"""What every store adapter shares: the interface and the typed errors.

Adapters are deterministic code (.claude/rules/adapters.md): fetch one product
through a `tracker.http.Fetcher`, parse only the fields Siftly needs, and return
an `Observation`, or raise one of the errors below. How requests are made
(curl, the domain allowlist, delays, retries) lives in `tracker/http.py`.

Error messages never include text a store sent (security.md).
"""

from typing import Protocol, runtime_checkable

from tracker.models import Item, Observation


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
    """5xx, a timeout or a connection error: temporary, so tracker/http.py retries it."""


class VariantMissing(AdapterError):
    """The product exists but has no variant with the watched size and colour."""


class ParseError(AdapterError):
    """The response isn't the shape we expect (a price missing or renamed, too big, not JSON)."""


@runtime_checkable
class StoreAdapter(Protocol):
    """One store. `fetch` makes at most one product request per call, except that
    a Shopify store's first fetches of a run may also read its store-wide feed."""

    store: str

    def fetch(self, item: Item) -> Observation: ...
