"""All HTTP to stores goes through here. Adapters ask a `Fetcher` for a URL and never
know how the request is made, so tests can swap in a fake.

Why the curl binary: on 2026-12-03 alphaleteathletics.ca refused Python HTTP
clients (429) but answered curl with the same honest headers from the same
machine (docs/SPEC.md, Decisions: Fetching). Siftly identifies itself honestly and
never imitates a browser.

`CurlFetcher` is one run's fetcher. It:
- only requests https URLs on the store domains it was built with;
- waits the store's `delay_seconds` plus random jitter between requests to a
  domain, and makes one request at a time;
- retries timeouts, connection errors and 5xx up to `retries` times with backoff;
  never retries 403, 404 or 429;
- after a 429, refuses every later request to that domain for the rest of the
  run (`RateLimited`, carrying Retry-After when the store sent a usable one);
- logs every request: time, URL, status, Retry-After and duration.

Everything a store sends is untrusted (security.md): the body is capped, curl's
own error text is never read, and only our parsed numbers and a validated host
go into error messages.
"""

import json
import logging
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from tracker.adapters.base import (
    AdapterError,
    Blocked,
    NotFound,
    ParseError,
    RateLimited,
    Unavailable,
)
from tracker.config import Store

log = logging.getLogger(__name__)

USER_AGENT = "price-checker/0.1 (personal use)"
ACCEPT_JSON = "application/json"
TIMEOUT_SECONDS = 15
MAX_BODY_BYTES = 5_000_000
MAX_RETRIES = 3
BACKOFF_SECONDS = (5.0, 15.0, 45.0)  # before retry 1, 2, 3
MAX_JITTER_SECONDS = 15.0  # added to the store's delay_seconds: 15 s becomes 15-30 s
MAX_RETRY_AFTER_SECONDS = 7 * 24 * 3600

_HOST = re.compile(r"[a-z0-9.-]{1,253}")
_STATUS_LINE = re.compile(rb"HTTP/[0-9.]+ ([1-5][0-9]{2})\b")
# Printable ASCII, no spaces or control characters, and none of curl's glob characters.
_SAFE_URL = re.compile(r"https://[!-Z^-z|~]+")
_TIMEOUT_EXIT = 28
# curl exit codes for failures worth retrying: DNS, connect, TLS handshake, send/receive,
# partial body, empty reply, HTTP/2 or HTTP/3 stream errors.
_TRANSIENT_EXITS = frozenset({5, 6, 7, 16, 18, 35, 52, 55, 56, 92, 95})


class CurlNotFound(RuntimeError):
    """The curl program isn't installed or isn't on PATH."""


@dataclass(frozen=True)
class Fetched:
    """A successful (2xx) response body, already size-checked."""

    url: str
    body: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError) as exc:  # bad UTF-8, or nesting too deep
            raise ParseError(f"{self.url}: response is not valid JSON") from exc

    def text(self) -> str:
        try:
            return self.body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ParseError(f"{self.url}: response is not valid UTF-8") from exc


class Fetcher(Protocol):
    """What adapters use to fetch. Raises only AdapterError subclasses."""

    def get(self, url: str, accept: str = ACCEPT_JSON) -> Fetched: ...


@dataclass(frozen=True)
class _Response:
    status: int
    headers: dict[str, str]  # lowercase names; last value wins
    body: bytes


def find_curl() -> str:
    path = shutil.which("curl")
    if path is None:
        raise CurlNotFound(
            "curl was not found on PATH. Siftly fetches with the curl program: "
            "install it (it ships with macOS and Ubuntu) and try again."
        )
    return path


@dataclass
class CurlFetcher:
    """One run's fetcher. `delays` maps each allowed domain to its delay_seconds."""

    delays: Mapping[str, float]
    retries: int = MAX_RETRIES
    curl: str = field(default_factory=find_curl)
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    jitter: Callable[[], float] = field(default=lambda: random.uniform(0, MAX_JITTER_SECONDS))  # noqa: S311 (timing, not security)
    _last_request: dict[str, float] = field(default_factory=dict, init=False)
    _rate_limited: dict[str, int | None] = field(default_factory=dict, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    @classmethod
    def for_stores(cls, stores: Mapping[str, Store], **kwargs: Any) -> "CurlFetcher":
        return cls(delays={s.domain: s.delay_seconds for s in stores.values()}, **kwargs)

    def get(self, url: str, accept: str = ACCEPT_JSON) -> Fetched:
        domain = self._allowed_domain(url)
        with self._lock:  # one request at a time, so never two to the same store at once
            if domain in self._rate_limited:
                raise RateLimited(
                    f"{url}: not requested, {domain} rate-limited this run",
                    retry_after=self._rate_limited[domain],
                )
            attempt = 0
            while True:
                backoff = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS)) - 1] if attempt else 0
                self._wait(domain, at_least=backoff)
                try:
                    return self._attempt(url, accept)
                except RateLimited as exc:
                    self._rate_limited[domain] = exc.retry_after
                    raise
                except Unavailable:
                    if attempt >= self.retries:
                        raise
                    attempt += 1

    def _allowed_domain(self, url: str) -> str:
        if not _SAFE_URL.fullmatch(url):
            raise AdapterError(f"{url!r}: not a fetchable https URL")
        parts = urlsplit(url)
        # The whole netloc must be an allowed domain, so no port or user:password@.
        if parts.netloc not in self.delays:
            raise AdapterError(f"{url}: {parts.netloc!r} is not a store domain in stores.yaml")
        return parts.netloc

    def _wait(self, domain: str, at_least: float) -> None:
        last = self._last_request.get(domain)
        if last is None and not at_least:
            return
        gap = max(self.delays[domain] + self.jitter(), at_least)
        remaining = gap if last is None else last + gap - self.clock()
        if remaining > 0:
            self.sleep(remaining)

    def _attempt(self, url: str, accept: str) -> Fetched:
        started = self.clock()
        at = datetime.now(UTC).isoformat(timespec="seconds")
        status: int | str = "error"
        retry_after: int | None = None
        try:
            response = _run_curl(self.curl, url, accept)
            status = response.status
            retry_after = _retry_after(response.headers.get("retry-after"))
            _raise_for_status(response, url, retry_after)
            return Fetched(url=url, body=response.body)
        finally:
            self._last_request[urlsplit(url).netloc] = self.clock()
            log.info(
                "GET %s at=%s status=%s retry_after=%s duration=%.2fs",
                url,
                at,
                status,
                retry_after,
                self.clock() - started,
            )


def curl_args(curl: str, url: str, accept: str, headers_file: str) -> list[str]:
    """The exact command line. `-q` must come first: it stops curl reading ~/.curlrc."""
    return [
        curl,
        "-q",
        "--silent",
        "--globoff",  # "[1-3]" or "{a,b}" in a URL must never become several requests
        "--proto",
        "=https",
        "--noproxy",
        "*",
        "--connect-timeout",
        "10",
        "--max-time",
        str(TIMEOUT_SECONDS),
        "--header",
        f"User-Agent: {USER_AGENT}",
        "--header",
        f"Accept: {accept}",
        "--dump-header",
        headers_file,
        "--url",  # so the URL can never be read as an option
        url,
    ]


def _run_curl(curl: str, url: str, accept: str) -> _Response:
    with tempfile.TemporaryDirectory(prefix="siftly-curl-") as tmp:
        headers_file = Path(tmp) / "headers"
        args = curl_args(curl, url, accept, str(headers_file))
        try:
            # Argument list and no shell; only PATH in the environment, so proxy
            # variables, HOME (for .curlrc) and other settings can't change the request.
            proc = subprocess.Popen(  # noqa: S603 (fixed program, argument list)
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={"PATH": os.environ.get("PATH", "")},
            )
        except OSError as exc:
            raise CurlNotFound(f"could not run curl at {curl} ({type(exc).__name__})") from exc
        body = _read_capped(proc, url)
        try:
            code = proc.wait(timeout=TIMEOUT_SECONDS + 10)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            raise Unavailable(f"{url}: timed out") from exc
        if code == _TIMEOUT_EXIT:
            raise Unavailable(f"{url}: timed out")
        if code in _TRANSIENT_EXITS:
            raise Unavailable(f"{url}: connection failed (curl exit {code})")
        if code != 0:
            raise AdapterError(f"{url}: request failed (curl exit {code})")
        raw_headers = headers_file.read_bytes() if headers_file.exists() else b""
    status, headers = _parse_headers(raw_headers, url)
    return _Response(status=status, headers=headers, body=body)


def _read_capped(proc: "subprocess.Popen[bytes]", url: str) -> bytes:
    assert proc.stdout is not None  # noqa: S101 (Popen with stdout=PIPE)
    body = bytearray()
    while chunk := proc.stdout.read(65536):
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            proc.kill()
            proc.wait()
            raise ParseError(f"{url}: response is larger than {MAX_BODY_BYTES:,} bytes")
    return bytes(body)


def _parse_headers(raw: bytes, url: str) -> tuple[int, dict[str, str]]:
    """Status and headers of the last response block (curl may write a 1xx block first)."""
    blocks = [b for b in re.split(rb"\r?\n\r?\n", raw) if b.strip()]
    if not blocks:
        raise Unavailable(f"{url}: no response status")
    lines = blocks[-1].splitlines()
    match = _STATUS_LINE.match(lines[0])
    if match is None:
        raise Unavailable(f"{url}: unreadable response status")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, sep, value = line.partition(b":")
        if sep:
            headers[name.strip().decode("latin-1").lower()] = value.strip().decode("latin-1")
    return int(match[1]), headers


def _retry_after(value: str | None) -> int | None:
    """Retry-After as whole seconds (number or HTTP date), clamped; None if absent or unusable."""
    # Store-controlled text: any parse failure means "unusable", never an exception
    # (str.isdigit() accepts "²", which int() rejects; int() also caps digit count).
    if not value:
        return None
    try:
        if re.fullmatch(r"[0-9]{1,10}", value):
            seconds = int(value)
        else:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                return None
            seconds = int((when - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None
    return max(0, min(seconds, MAX_RETRY_AFTER_SECONDS))


def _raise_for_status(response: _Response, url: str, retry_after: int | None) -> None:
    status = response.status
    if 200 <= status < 300:
        return
    if 300 <= status < 400:
        raise NotFound(f"{url}: redirected to {_safe_host(response)} (not followed)")
    if status in (404, 410):
        raise NotFound(f"{url}: {status} not found")
    if status == 429:
        wait = "" if retry_after is None else f", retry after {retry_after} s"
        raise RateLimited(f"{url}: 429 rate limited{wait}", retry_after=retry_after)
    if status == 403:
        raise Blocked(f"{url}: 403 refused by the store")
    if status >= 500:
        raise Unavailable(f"{url}: {status} server error")
    raise AdapterError(f"{url}: unexpected status {status}")


def _safe_host(response: _Response) -> str:
    """The redirect target's host if it looks like one; Location is store-controlled text."""
    try:
        host = urlsplit(response.headers.get("location", "")).hostname or ""
    except ValueError:
        host = ""
    return host if _HOST.fullmatch(host) else "another location"
