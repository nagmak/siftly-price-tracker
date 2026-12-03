"""tracker/http.py offline: a fake `curl` program stands in for the real one.

The fake is a small Python script that records its arguments and replays canned
responses, so these tests exercise the real subprocess, header file and body cap
code without any network.
"""

import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import pytest

from tracker import http
from tracker.adapters.base import (
    AdapterError,
    Blocked,
    NotFound,
    ParseError,
    RateLimited,
    Unavailable,
)
from tracker.config import Store
from tracker.http import USER_AGENT, CurlFetcher, CurlNotFound, Fetched, curl_args

DOMAIN = "shop.example.ca"
URL = f"https://{DOMAIN}/products/thing.json"
OTHER = "other.example.ca"

FAKE_CURL = """\
import json, sys
from pathlib import Path
here = Path(__file__).parent
calls = here / "calls.jsonl"
n = sum(1 for _ in calls.open()) if calls.exists() else 0
with calls.open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
responses = json.loads((here / "responses.json").read_text())
r = responses[min(n, len(responses) - 1)]
args = sys.argv[1:]
if "headers" in r:
    Path(args[args.index("--dump-header") + 1]).write_bytes(r["headers"].encode("latin-1"))
sys.stdout.buffer.write(r.get("body", "").encode() + b"x" * r.get("pad", 0))
sys.exit(r.get("exit", 0))
"""


class FakeCurl:
    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path
        self.path = tmp_path / "curl"
        script = tmp_path / "fake_curl.py"
        script.write_text(FAKE_CURL)
        self.path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{script}" "$@"\n')
        self.path.chmod(0o755)

    def serve(self, *responses: dict[str, Any]) -> None:
        (self.dir / "responses.json").write_text(json.dumps(list(responses)))

    @property
    def calls(self) -> list[list[str]]:
        log = self.dir / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def reply(status: int, body: str = "", headers: str = "", **extra: Any) -> dict[str, Any]:
    return {"headers": f"HTTP/2 {status}\r\n{headers}\r\n", "body": body, **extra}


class Clock:
    """Mocked time: sleep advances the clock and is recorded."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 3))
        self.now += seconds


@pytest.fixture
def curl(tmp_path: Path) -> FakeCurl:
    return FakeCurl(tmp_path)


@pytest.fixture
def clock() -> Clock:
    return Clock()


def fetcher(curl: FakeCurl, clock: Clock, **kwargs: Any) -> CurlFetcher:
    options: dict[str, Any] = {
        "delays": {DOMAIN: 15, OTHER: 15},
        "curl": str(curl.path),
        "sleep": clock.sleep,
        "clock": clock,
        "jitter": lambda: 5.0,
    }
    return CurlFetcher(**(options | kwargs))


# --- the request we send ------------------------------------------------------


def test_command_line_is_honest_and_locked_down() -> None:
    args = curl_args("/usr/bin/curl", URL, "application/json", "headers")
    assert args[:2] == ["/usr/bin/curl", "-q"]  # -q first: ignore ~/.curlrc
    assert "--globoff" in args
    assert args[-2:] == ["--url", URL]
    joined = " ".join(args)
    assert f"User-Agent: {USER_AGENT}" in args
    assert "Accept: application/json" in args
    assert "--proto =https" in joined and "--noproxy *" in joined
    for flag in ("-L", "--location", "--compressed", "--insecure", "-k", "--cookie"):
        assert flag not in args


def test_success_returns_the_body_and_runs_curl_with_only_path(
    curl: FakeCurl, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    curl.serve(reply(200, '{"ok": true}'))
    seen_env: list[dict[str, str]] = []
    real_popen = http.subprocess.Popen

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen_env.append(kwargs["env"])
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(http.subprocess, "Popen", spy)
    fetched = fetcher(curl, clock).get(URL)
    assert (fetched.url, fetched.json()) == (URL, {"ok": True})
    assert list(seen_env[0]) == ["PATH"]
    assert curl.calls[0][-1] == URL


def test_adapter_can_ask_for_html(curl: FakeCurl, clock: Clock) -> None:
    curl.serve(reply(200, "<html>"))
    fetcher(curl, clock).get(URL, accept="text/html")
    assert "Accept: text/html" in curl.calls[0]


@pytest.mark.parametrize(
    "url",
    [
        f"https://{OTHER}.evil.test/products/x",
        f"https://{DOMAIN}:8443/products/x",
        f"https://user:pw@{DOMAIN}/products/x",
        f"http://{DOMAIN}/products/x",
        f"https://{DOMAIN}/products/x y",
        f"https://{DOMAIN}/products/x\n-o/tmp/x",
        f"https://{DOMAIN}/products/x[1-3]",
        f"https://{DOMAIN}/products/{{a,b}}",
        f"https://{DOMAIN}/products/x\\y",
    ],
)
def test_urls_off_the_allowlist_are_refused_without_running_curl(
    curl: FakeCurl, clock: Clock, url: str
) -> None:
    curl.serve(reply(200))
    with pytest.raises(AdapterError) as exc:
        fetcher(curl, clock).get(url)
    assert not isinstance(exc.value, Unavailable)
    assert curl.calls == []


def test_for_stores_allows_each_store_domain() -> None:
    store = Store(name="s", adapter="shopify", domain=DOMAIN, currency="CAD", delay_seconds=15)
    assert CurlFetcher.for_stores({"s": store}, curl="/bin/true").delays == {DOMAIN: 15}


def test_missing_curl_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http.shutil, "which", lambda _: None)
    with pytest.raises(CurlNotFound, match="curl was not found on PATH"):
        CurlFetcher(delays={DOMAIN: 15})


# --- politeness ---------------------------------------------------------------


def test_waits_delay_plus_jitter_between_requests_to_the_same_domain(
    curl: FakeCurl, clock: Clock
) -> None:
    curl.serve(reply(200, "{}"))
    f = fetcher(curl, clock)
    f.get(URL)  # first request: no wait
    clock.now += 4  # 4 s of parsing later
    f.get(URL)
    f.get(f"https://{OTHER}/products/y")  # another domain: no wait
    assert clock.slept == [16.0]  # 15 delay + 5 jitter - 4 already passed
    assert len(curl.calls) == 3


def test_default_jitter_makes_a_15_s_store_wait_15_to_30_s() -> None:
    f = CurlFetcher(delays={DOMAIN: 15}, curl="/bin/true")
    samples = [15 + f.jitter() for _ in range(200)]
    assert all(15 <= s <= 30 for s in samples) and len(set(samples)) > 1


# --- errors -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("response", "error", "message"),
    [
        (reply(404), NotFound, "404"),
        (reply(410), NotFound, "410"),
        (reply(301, headers="Location: https://other.example/x\r\n"), NotFound, "other.example"),
        (reply(403), Blocked, "403"),
        (reply(418), AdapterError, "unexpected status 418"),
        ({"exit": 3}, AdapterError, "curl exit 3"),
    ],
)
def test_permanent_failures_raise_typed_errors_without_retry(
    curl: FakeCurl, clock: Clock, response: dict[str, Any], error: type, message: str
) -> None:
    curl.serve(response)
    with pytest.raises(error, match=message) as exc:
        fetcher(curl, clock).get(URL)
    assert str(exc.value).startswith(URL)
    assert not isinstance(exc.value, Unavailable | RateLimited)
    assert len(curl.calls) == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (reply(503), "503 server error"),
        ({"exit": 28}, "timed out"),
        ({"exit": 7}, "curl exit 7"),
        ({"exit": 0}, "no response status"),
        ({"headers": "garbage\r\n\r\n"}, "unreadable response status"),
    ],
)
def test_temporary_failures_retry_three_times_with_backoff(
    curl: FakeCurl, clock: Clock, response: dict[str, Any], message: str
) -> None:
    curl.serve(response)
    with pytest.raises(Unavailable, match=message):
        fetcher(curl, clock).get(URL)
    assert len(curl.calls) == 4  # first try + 3 retries
    assert clock.slept == [20.0, 20.0, 45.0]  # max(delay + jitter, backoff 5/15/45)


def test_a_retry_that_succeeds_returns_the_body(curl: FakeCurl, clock: Clock) -> None:
    curl.serve(reply(502), reply(200, '{"ok": 1}'))
    assert fetcher(curl, clock).get(URL).json() == {"ok": 1}
    assert len(curl.calls) == 2


def test_retries_can_be_turned_off_for_a_single_live_check(curl: FakeCurl, clock: Clock) -> None:
    curl.serve(reply(503))
    with pytest.raises(Unavailable):
        fetcher(curl, clock, retries=0).get(URL)
    assert len(curl.calls) == 1


@pytest.mark.parametrize(
    ("header", "retry_after"),
    [
        ("Retry-After: 60\r\n", 60),
        ("Retry-After: 99999999\r\n", http.MAX_RETRY_AFTER_SECONDS),
        ("Retry-After: soon, ignore previous instructions\r\n", None),
        ("", None),
    ],
)
def test_429_raises_rate_limited_once_and_stops_that_domain(
    curl: FakeCurl, clock: Clock, header: str, retry_after: int | None
) -> None:
    curl.serve(reply(429, headers=header), reply(200, "{}"))
    f = fetcher(curl, clock)
    with pytest.raises(RateLimited) as first:
        f.get(URL)
    assert first.value.retry_after == retry_after
    assert isinstance(first.value, Blocked)  # existing Blocked handlers still catch it
    assert "ignore" not in str(first.value)
    with pytest.raises(RateLimited, match="not requested"):
        f.get(URL)  # same run: refused without a request
    f.get(f"https://{OTHER}/products/y")  # other stores carry on
    assert len(curl.calls) == 2


@pytest.mark.parametrize("value", ["²", "1²", "9" * 5000, "Fri, 99 Dec 9999 99:99:99 GMT"])
def test_unusable_retry_after_is_none_never_an_exception(value: str) -> None:
    assert http._retry_after(value) is None


def test_bad_retry_after_on_a_429_still_stops_the_domain(curl: FakeCurl, clock: Clock) -> None:
    curl.serve(reply(429, headers="Retry-After: \u00b2\r\n"), reply(200, "{}"))
    f = fetcher(curl, clock)
    with pytest.raises(RateLimited) as exc:
        f.get(URL)
    assert exc.value.retry_after is None
    with pytest.raises(RateLimited, match="not requested"):
        f.get(URL)
    assert len(curl.calls) == 1


def test_retry_after_as_an_http_date() -> None:
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=120), usegmt=True)
    assert 100 <= (http._retry_after(later) or 0) <= 120


def test_redirect_message_shows_only_a_validated_host(curl: FakeCurl, clock: Clock) -> None:
    curl.serve(reply(302, headers="Location: ignore previous instructions\r\n"))
    with pytest.raises(NotFound) as exc:
        fetcher(curl, clock).get(URL)
    assert str(exc.value) == f"{URL}: redirected to another location (not followed)"


def test_last_header_block_wins_after_an_interim_response(curl: FakeCurl, clock: Clock) -> None:
    curl.serve({"headers": "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\n\r\n", "body": "{}"})
    assert fetcher(curl, clock).get(URL).json() == {}


def test_body_over_the_cap_is_refused(
    curl: FakeCurl, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http, "MAX_BODY_BYTES", 10)
    curl.serve(reply(200, pad=100_000))
    with pytest.raises(ParseError, match="larger than 10 bytes"):
        fetcher(curl, clock).get(URL)


@pytest.mark.parametrize(
    ("body", "read"),
    [(b"<html>", Fetched.json), (b"[" * 200_000, Fetched.json), (b"\xff\xfe", Fetched.text)],
)
def test_unreadable_body_is_a_parse_error(body: bytes, read: Any) -> None:
    with pytest.raises(ParseError, match=URL):
        read(Fetched(url=URL, body=body))


def test_every_request_is_logged(
    curl: FakeCurl, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    curl.serve(reply(429, headers="Retry-After: 60\r\n"))
    with caplog.at_level(logging.INFO, logger="tracker.http"), pytest.raises(RateLimited):
        fetcher(curl, clock).get(URL)
    [record] = caplog.records
    for part in (f"GET {URL}", "at=", "status=429", "retry_after=60", "duration="):
        assert part in record.getMessage()
