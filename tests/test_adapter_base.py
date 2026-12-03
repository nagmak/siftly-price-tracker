"""tracker/adapters/base.py: the adapter interface and the typed errors.

HTTP behaviour (status codes, retries, the body cap) is tested in test_http.py.
"""

from datetime import UTC, datetime

from tracker.adapters.base import (
    AdapterError,
    Blocked,
    NotFound,
    ParseError,
    RateLimited,
    StoreAdapter,
    Unavailable,
    VariantMissing,
)
from tracker.models import Item, Observation


def test_every_error_is_an_adapter_error_and_rate_limited_is_blocked() -> None:
    for error in (NotFound, Blocked, RateLimited, Unavailable, VariantMissing, ParseError):
        assert issubclass(error, AdapterError)
    assert issubclass(RateLimited, Blocked)
    assert RateLimited("x", retry_after=60).retry_after == 60
    assert RateLimited("x").retry_after is None


def test_an_adapter_class_satisfies_the_protocol() -> None:
    class FakeAdapter:
        store = "fake"

        def fetch(self, item: Item) -> Observation:
            return Observation(
                item_id=item.id or 0,
                observed_at=datetime.now(UTC),
                price_cents=100,
                currency="CAD",
                in_stock=True,
                source_url=item.url,
            )

    assert isinstance(FakeAdapter(), StoreAdapter)
    assert not isinstance(object(), StoreAdapter)
