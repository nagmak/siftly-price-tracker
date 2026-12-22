"""tracker/run.py: the fetch-and-record loop, against saved store responses (no network).

Database tests use Supabase local through `db_conn` (rolled back after each test),
so `DbRecorder` gets a no-op commit.
"""

from collections import Counter
from pathlib import Path
from typing import Any, get_args

import psycopg
import pytest

from tracker import db
from tracker.adapters.base import AdapterError, Blocked, NotFound, RateLimited
from tracker.config import Store
from tracker.http import ACCEPT_JSON, Fetched
from tracker.models import Item
from tracker.run import (
    ADAPTERS,
    MAX_ERROR_CHARS,
    NO_ITEMS_HINT,
    DbRecorder,
    DryRunRecorder,
    RunReport,
    StoreReport,
    build_adapters,
    run,
)

FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "fixtures"
STORES = {
    "gymshark": Store(
        name="gymshark",
        adapter="gymshark",
        domain="ca.gymshark.com",
        currency="CAD",
        delay_seconds=5,
    ),
    "alphalete": Store(
        name="alphalete",
        adapter="shopify",
        domain="alphaleteathletics.ca",
        currency="CAD",
        delay_seconds=15,
    ),
}
LIGHT_HOLD = "gymshark-light-hold-shorts-gs-black"
VITAL = "gymshark-vital-seamless-leggings-logo-black-marl-aw24"
SOL_FLOW = "womens-sol-flow-bra-lt-khaki"


def gs_url(handle: str) -> str:
    return f"https://ca.gymshark.com/products/{handle}"


def al_url(handle: str) -> str:
    return f"https://alphaleteathletics.ca/products/{handle}.json"


# Alphalete items are read from page 1 of the store-wide feed (ShopifyFeedAdapter).
AL_FEED = "https://alphaleteathletics.ca/products.json?limit=250&page=1"

PAGES: dict[str, bytes] = {
    gs_url(LIGHT_HOLD): (FIXTURES / "gymshark" / f"{LIGHT_HOLD}.html").read_bytes(),
    gs_url(VITAL): (FIXTURES / "gymshark" / f"{VITAL}.html").read_bytes(),
    al_url(SOL_FLOW): (FIXTURES / "alphalete" / f"{SOL_FLOW}.json").read_bytes(),
    AL_FEED: (FIXTURES / "alphalete" / "products-page1-trimmed.json").read_bytes(),
}


class FakeFetcher:
    """Serves saved pages by URL, or raises the error set for a URL. Any other URL
    fails the test, so nothing can reach the network."""

    def __init__(self, errors: dict[str, BaseException] | None = None) -> None:
        self.errors = errors or {}
        self.requests: list[str] = []

    def get(self, url: str, accept: str = ACCEPT_JSON) -> Fetched:
        self.requests.append(url)
        if url in self.errors:
            raise self.errors[url]
        if url not in PAGES:
            raise AssertionError(f"unexpected request: {url}")
        return Fetched(url=url, body=PAGES[url])


def watched(store: str, handle: str, size: str, **extra: Any) -> Item:
    url = (
        gs_url(handle)
        if store == "gymshark"
        else f"https://alphaleteathletics.ca/products/{handle}"
    )
    return Item(store=store, handle=handle, url=url, size=size, **extra)


WATCHLIST = [
    watched("gymshark", LIGHT_HOLD, "s"),  # on sale: 15.20, was 38.00
    watched("gymshark", VITAL, "xs"),  # full price 72.00
    watched("alphalete", SOL_FLOW, "s"),  # 60.00, in stock
    watched("alphalete", SOL_FLOW, "m"),  # 60.00, sold out
]


def saved_items(conn: psycopg.Connection, items: list[Item] = WATCHLIST) -> list[Item]:
    """Upsert `items` and return the active ones as the database has them (with ids)."""
    for item in items:
        db.upsert_item(conn, item)
    return db.list_active_items(conn)


def do_run(
    conn: psycopg.Connection, fetcher: FakeFetcher, items: list[Item] | None = None
) -> tuple[RunReport, int]:
    recorder = DbRecorder(conn, commit=lambda: None)
    items = saved_items(conn) if items is None else items
    report = run(items, build_adapters(STORES, fetcher), recorder)
    assert recorder.run_id is not None
    return report, recorder.run_id


def run_row(conn: psycopg.Connection, run_id: int) -> tuple[str, str | None, bool]:
    row = conn.execute(
        "SELECT status, error, finished_at IS NOT NULL FROM runs WHERE id = %s", (run_id,)
    ).fetchone()
    assert row is not None
    return row


def observations(conn: psycopg.Connection, run_id: int) -> list[tuple[str, str | None, int]]:
    return conn.execute(
        "SELECT i.handle, i.size, o.price_cents FROM observations o JOIN items i"
        " ON i.id = o.item_id WHERE o.run_id = %s ORDER BY i.handle, i.size",
        (run_id,),
    ).fetchall()


# --- database-backed runs -------------------------------------------------------


def test_full_run_records_one_observation_per_active_item(db_conn: psycopg.Connection) -> None:
    inactive = watched("gymshark", LIGHT_HOLD, "m")
    db.deactivate_items(db_conn, [db.upsert_item(db_conn, inactive)])
    fetcher = FakeFetcher()

    report, run_id = do_run(db_conn, fetcher)

    assert observations(db_conn, run_id) == [
        (LIGHT_HOLD, "s", 1520),
        (VITAL, "xs", 7200),
        (SOL_FLOW, "m", 6000),
        (SOL_FLOW, "s", 6000),
    ]
    assert run_row(db_conn, run_id) == ("succeeded", None, True)
    assert report.status == "succeeded"
    # The inactive item is never fetched; both Alphalete sizes come from one feed page.
    assert len(fetcher.requests) == 3


def test_failing_store_is_recorded_while_others_succeed(db_conn: psycopg.Connection) -> None:
    fetcher = FakeFetcher({gs_url(LIGHT_HOLD): Blocked("403"), gs_url(VITAL): Blocked("403")})

    report, run_id = do_run(db_conn, fetcher)

    assert [h for h, _, _ in observations(db_conn, run_id)] == [SOL_FLOW, SOL_FLOW]
    assert run_row(db_conn, run_id) == (
        "partial",
        "gymshark: 0 observed, 2 Blocked",
        True,
    )
    assert report.status == "partial"


def test_a_429_skips_the_rest_of_that_store_without_requests(db_conn: psycopg.Connection) -> None:
    fetcher = FakeFetcher({AL_FEED: RateLimited("429", retry_after=60)})

    _, run_id = do_run(db_conn, fetcher)

    assert fetcher.requests.count(AL_FEED) == 1  # the second size isn't requested
    assert [h for h, _, _ in observations(db_conn, run_id)] == [LIGHT_HOLD, VITAL]
    assert run_row(db_conn, run_id) == (
        "partial",
        "alphalete: 0 observed, rate limited (429, retry after 60 s), 1 skipped",
        True,
    )


def test_nothing_read_is_a_failed_run(db_conn: psycopg.Connection) -> None:
    fetcher = FakeFetcher({url: NotFound("gone") for url in PAGES})
    report, run_id = do_run(db_conn, fetcher)
    assert report.status == "failed"
    assert run_row(db_conn, run_id)[0] == "failed"


def test_unexpected_error_closes_the_run_as_failed_and_keeps_earlier_observations(
    db_conn: psycopg.Connection,
) -> None:
    fetcher = FakeFetcher({AL_FEED: ValueError("a bug")})
    recorder = DbRecorder(db_conn, commit=lambda: None)
    with pytest.raises(ValueError, match="a bug"):
        run(saved_items(db_conn), build_adapters(STORES, fetcher), recorder)
    assert recorder.run_id is not None
    assert run_row(db_conn, recorder.run_id) == ("failed", "stopped by ValueError", True)
    assert [h for h, _, _ in observations(db_conn, recorder.run_id)] == [LIGHT_HOLD]


def test_item_of_a_store_missing_from_stores_yaml_is_not_fetched(
    db_conn: psycopg.Connection,
) -> None:
    extra = watched("gymshark", LIGHT_HOLD, "s").model_copy(
        update={"store": "lululemon", "url": "https://shop.lululemon.com/p/x"}
    )
    fetcher = FakeFetcher()
    _, run_id = do_run(db_conn, fetcher, saved_items(db_conn, [*WATCHLIST, extra]))
    assert len(fetcher.requests) == 3  # both Alphalete sizes come from one feed page
    assert run_row(db_conn, run_id)[:2] == ("partial", "lululemon: 0 observed, 1 UnknownStore")


# --- without a database -----------------------------------------------------------


def numbered(items: list[Item]) -> list[Item]:
    return [item.model_copy(update={"id": n}) for n, item in enumerate(items, start=1)]


def test_dry_run_prints_and_writes_nothing() -> None:
    lines: list[str] = []
    report = run(
        numbered(WATCHLIST), build_adapters(STORES, FakeFetcher()), DryRunRecorder(lines.append)
    )
    assert report.status == "succeeded"
    assert lines == [
        "dry run: nothing is written to the database",
        f"  gymshark {LIGHT_HOLD} (size s): 15.20 CAD, was 38.00, in stock",
        f"  alphalete {SOL_FLOW} (size s): 60.00 CAD, in stock",
        f"  gymshark {VITAL} (size xs): 72.00 CAD, in stock",
        f"  alphalete {SOL_FLOW} (size m): 60.00 CAD, sold out",
    ]


def test_stores_take_turns_so_their_delays_overlap() -> None:
    fetcher = FakeFetcher()
    run(numbered(WATCHLIST), build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None))
    # The second Alphalete size is already in the feed page: no request.
    assert fetcher.requests == [gs_url(LIGHT_HOLD), AL_FEED, gs_url(VITAL)]


def test_take_turns_keeps_every_item_once_with_uneven_stores() -> None:
    fetcher = FakeFetcher()
    items = numbered([*WATCHLIST[:2], WATCHLIST[2]])  # two gymshark, one alphalete
    run(items, build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None))
    assert fetcher.requests == [gs_url(LIGHT_HOLD), AL_FEED, gs_url(VITAL)]


def test_run_with_no_items_succeeds() -> None:
    report = run([], build_adapters(STORES, FakeFetcher()), DryRunRecorder(lambda _: None))
    assert (report.status, report.problems(), report.summary()) == (
        "succeeded",
        None,
        [
            "run succeeded: 0 observed",
            NO_ITEMS_HINT,
        ],
    )


def test_error_summary_is_bounded() -> None:
    report = RunReport(
        {f"store-{n}": StoreReport(failures=Counter(ParseError=1)) for n in range(200)}
    )
    assert len(report.problems() or "") == MAX_ERROR_CHARS


def test_every_adapter_name_stores_yaml_allows_has_a_class() -> None:
    assert set(ADAPTERS) == set(get_args(Store.model_fields["adapter"].annotation))


def test_adapter_errors_are_all_caught_per_item() -> None:
    # Every AdapterError subclass is isolated to its item; only other exceptions stop a run.
    # RateLimited (a Blocked subclass) has its own tests above.
    for error in AdapterError.__subclasses__():
        fetcher = FakeFetcher({gs_url(LIGHT_HOLD): error("x")})
        report = run(
            numbered(WATCHLIST[:1]), build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None)
        )
        assert report.status == "failed"
        assert report.stores["gymshark"].failures == {error.__name__: 1}


def test_a_run_that_only_hit_429s_is_partial_not_failed() -> None:
    fetcher = FakeFetcher({AL_FEED: RateLimited("429")})
    items = numbered([i for i in WATCHLIST if i.store == "alphalete"])
    report = run(items, build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None))
    assert (report.observed, report.status) == (0, "partial")
    assert report.problems() == "alphalete: 0 observed, rate limited (429), 1 skipped"
    assert NO_ITEMS_HINT not in report.summary()  # the hint is only for "no items at all"
