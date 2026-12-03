"""tracker/adapters/base.py: status codes become typed errors, offline (httpx MockTransport)."""

from datetime import UTC, datetime

import httpx
import pytest

from tests.conftest import SHORTS_URL
from tracker.adapters.base import (
    USER_AGENT,
    AdapterError,
    Blocked,
    NotFound,
    StoreAdapter,
    Unavailable,
    get,
    http_client,
)
from tracker.models import Item, Observation


def client_returning(response: httpx.Response | Exception) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    return http_client(httpx.MockTransport(handler))


def test_success_returns_the_response_and_sends_our_user_agent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    response = get(http_client(httpx.MockTransport(handler)), SHORTS_URL)
    assert response.json() == {"ok": True}
    assert seen[0].headers["user-agent"] == USER_AGENT


@pytest.mark.parametrize(
    ("response", "error", "message"),
    [
        (httpx.Response(404), NotFound, "404"),
        (
            httpx.Response(301, headers={"location": "https://evil.example/x"}),
            NotFound,
            "not followed",
        ),
        (httpx.Response(403), Blocked, "403"),
        (httpx.Response(429), Blocked, "429"),
        (httpx.Response(503), Unavailable, "503"),
        (httpx.ReadTimeout("slow"), Unavailable, "timed out"),
        (httpx.ConnectError("refused"), Unavailable, "ConnectError"),
        (httpx.Response(418), AdapterError, "unexpected status 418"),
    ],
)
def test_failures_raise_typed_errors_naming_the_url(
    response: httpx.Response | Exception, error: type[AdapterError], message: str
) -> None:
    with pytest.raises(error, match=message) as exc:
        get(client_returning(response), SHORTS_URL)
    assert str(exc.value).startswith(SHORTS_URL)


def test_client_ignores_proxy_and_netrc_settings() -> None:
    assert http_client().trust_env is False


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
