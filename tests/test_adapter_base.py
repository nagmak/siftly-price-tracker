"""tracker/adapters/base.py: the typed errors.

HTTP behaviour (status codes, retries, the body cap) is tested in test_http.py; each
adapter's test checks it satisfies `StoreAdapter`.
"""

from tracker.adapters.base import (
    AdapterError,
    Blocked,
    NotFound,
    ParseError,
    RateLimited,
    Unavailable,
    VariantMissing,
)


def test_every_error_is_an_adapter_error_and_rate_limited_is_blocked() -> None:
    for error in (NotFound, Blocked, RateLimited, Unavailable, VariantMissing, ParseError):
        assert issubclass(error, AdapterError)
    assert issubclass(RateLimited, Blocked)
    assert RateLimited("x", retry_after=60).retry_after == 60
    assert RateLimited("x").retry_after is None
