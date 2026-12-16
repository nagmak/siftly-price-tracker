"""F06b: store health across runs, the 429 wait, and the stale-run sweep.

Uses the fake fetcher and saved pages from tests/test_run.py; database tests run
against Supabase local through `db_conn` (rolled back after each test).
"""

import logging
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from tests.test_run import (
    LIGHT_HOLD,
    SOL_FLOW,
    STORES,
    VITAL,
    WATCHLIST,
    FakeFetcher,
    al_url,
    gs_url,
    numbered,
    saved_items,
)
from tracker import db
from tracker.adapters.base import (
    AdapterError,
    Blocked,
    NotFound,
    ParseError,
    RateLimited,
    Unavailable,
    VariantMissing,
)
from tracker.models import StoreHealth
from tracker.run import DbRecorder, DryRunRecorder, StoreReport, build_adapters, next_health, run

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
GYMSHARK_URLS = [gs_url(LIGHT_HOLD), gs_url(VITAL)]


def gymshark_report(error: AdapterError) -> StoreReport:
    """The gymshark StoreReport of a run where every gymshark page raises `error`."""
    fetcher = FakeFetcher(dict.fromkeys(GYMSHARK_URLS, error))
    report = run(
        numbered(WATCHLIST), build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None)
    )
    return report.stores["gymshark"]


# --- what counts as a failed run (pure) -------------------------------------------


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (Blocked("403"), "failure"),
        (Unavailable("503"), "failure"),
        (ParseError("changed"), "failure"),
        (NotFound("gone"), "neutral"),  # a watchlist problem, not the store's
        (VariantMissing("no size"), "neutral"),
        (RateLimited("429", retry_after=60), "neutral"),  # a 429 is never a failure
    ],
)
def test_store_side_errors_fail_a_run_watchlist_errors_dont(
    error: AdapterError, outcome: str
) -> None:
    assert gymshark_report(error).outcome == outcome


def test_a_store_side_error_then_a_429_still_fails_the_run() -> None:
    # The owner's rule as written (2026-12-14): nothing read + a store-side error = failed,
    # even when a 429 follows; the 429 also sets the wait.
    fetcher = FakeFetcher(
        {gs_url(LIGHT_HOLD): Unavailable("503"), gs_url(VITAL): RateLimited("429", retry_after=60)}
    )
    report = run(
        numbered(WATCHLIST), build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None)
    )
    gymshark = report.stores["gymshark"]
    assert (gymshark.outcome, gymshark.rate_limited) == ("failure", True)


def test_any_observation_makes_the_run_a_success() -> None:
    fetcher = FakeFetcher({gs_url(LIGHT_HOLD): Blocked("403")})  # Vital still reads
    report = run(
        numbered(WATCHLIST), build_adapters(STORES, fetcher), DryRunRecorder(lambda _: None)
    )
    assert report.stores["gymshark"].outcome == "success"


# --- next_health (pure) -----------------------------------------------------------


def health(**fields: object) -> StoreHealth:
    return StoreHealth(store="gymshark", **fields)  # type: ignore[arg-type]


def failed() -> StoreReport:
    return StoreReport(store_side_errors=1)


def test_three_failed_runs_in_a_row_mark_the_store_unhealthy() -> None:
    h = None
    for n in range(1, 5):  # run n happens n hours after NOW
        h = next_health(h, "gymshark", failed(), NOW + timedelta(hours=n))
        since = NOW + timedelta(hours=3) if n >= 3 else None  # kept from the 3rd run on
        assert (h.consecutive_failures, h.unhealthy_since) == (n, since)


def test_a_success_clears_unhealthy() -> None:
    old = health(consecutive_failures=5, unhealthy_since=NOW)
    new = next_health(old, "gymshark", StoreReport(observed=1), NOW)
    assert (new.consecutive_failures, new.unhealthy_since) == (0, None)


def test_neutral_runs_change_nothing() -> None:
    old = health(consecutive_failures=2)
    assert next_health(old, "gymshark", StoreReport(), NOW) == old


@pytest.mark.parametrize(
    ("retry_after", "until"),
    [
        (60, NOW + timedelta(seconds=60)),
        (10 * 24 * 3600, NOW + timedelta(hours=24)),  # capped at 24 h
        (None, None),  # a 429 without Retry-After asks for no particular wait
    ],
)
def test_a_429_remembers_how_long_to_wait(retry_after: int | None, until: datetime | None) -> None:
    report = StoreReport(rate_limited=True, retry_after=retry_after)
    assert next_health(None, "gymshark", report, NOW).rate_limited_until == until


# --- through the database -----------------------------------------------------------


def db_run(
    conn: psycopg.Connection,
    fetcher: FakeFetcher,
    now: datetime = NOW,
    waiting: dict[str, datetime] | None = None,
    items: list | None = None,
) -> None:
    recorder = DbRecorder(conn, commit=lambda: None, now=lambda: now)
    items = saved_items(conn) if items is None else items
    run(items, build_adapters(STORES, fetcher), recorder, waiting)


def health_rows(conn: psycopg.Connection) -> dict[str, tuple]:
    rows = conn.execute(
        "SELECT store, consecutive_failures, unhealthy_since, rate_limited_until FROM store_health"
    ).fetchall()
    return {store: rest for store, *rest in rows}


def test_health_is_saved_after_each_run_and_warns_when_unhealthy(
    db_conn: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = dict.fromkeys(GYMSHARK_URLS, Blocked("403"))
    with caplog.at_level(logging.WARNING, logger="tracker.run"):
        for n in range(3):
            db_run(db_conn, FakeFetcher(blocked), now=NOW + timedelta(hours=n))
    assert health_rows(db_conn) == {
        "gymshark": [3, NOW + timedelta(hours=2), None],
        "alphalete": [0, None, None],
    }
    assert "gymshark: unhealthy since 2026-12-15 14:00 UTC (3 failed runs in a row)" in caplog.text

    db_run(db_conn, FakeFetcher(), now=NOW + timedelta(hours=3))  # unhealthy is still fetched
    assert health_rows(db_conn)["gymshark"] == [0, None, None]


def test_a_429_makes_later_runs_skip_the_store_until_it_passes(
    db_conn: psycopg.Connection,
) -> None:
    db_run(db_conn, FakeFetcher({al_url(SOL_FLOW): RateLimited("429", retry_after=600)}))
    until = NOW + timedelta(seconds=600)
    assert health_rows(db_conn)["alphalete"] == [0, None, until]

    # Five minutes later: alphalete is skipped without a request.
    soon = NOW + timedelta(minutes=5)
    waiting = db.rate_limited_stores(db_conn, soon)
    assert waiting == {"alphalete": until}
    fetcher = FakeFetcher()
    recorder = DbRecorder(db_conn, commit=lambda: None, now=lambda: soon)
    report = run(saved_items(db_conn), build_adapters(STORES, fetcher), recorder, waiting)
    assert al_url(SOL_FLOW) not in fetcher.requests
    assert report.status == "partial"
    assert report.problems() == (
        "alphalete: 0 observed, waiting until 2026-12-15 12:10 UTC after a 429, 2 skipped"
    )
    assert health_rows(db_conn)["alphalete"] == [0, None, until]  # skipping isn't a failure

    # Once the wait has passed, the store is fetched again.
    assert db.rate_limited_stores(db_conn, NOW + timedelta(minutes=11)) == {}


def test_a_429_without_retry_after_sets_no_wait(db_conn: psycopg.Connection) -> None:
    db_run(db_conn, FakeFetcher({al_url(SOL_FLOW): RateLimited("429")}))
    assert health_rows(db_conn)["alphalete"] == [0, None, None]
    assert db.rate_limited_stores(db_conn, NOW) == {}


def test_only_stores_that_ran_get_health(db_conn: psycopg.Connection) -> None:
    gymshark_only = [i for i in saved_items(db_conn) if i.store == "gymshark"]  # like --store
    db_run(db_conn, FakeFetcher(), items=gymshark_only)
    assert set(health_rows(db_conn)) == {"gymshark"}


def test_a_store_missing_from_stores_yaml_gets_no_health_row(db_conn: psycopg.Connection) -> None:
    extra = WATCHLIST[0].model_copy(
        update={"store": "lululemon", "url": "https://shop.lululemon.com/p/x"}
    )
    db_run(db_conn, FakeFetcher(), items=saved_items(db_conn, [*WATCHLIST, extra]))
    assert set(health_rows(db_conn)) == {"gymshark", "alphalete"}


def test_a_real_run_closes_runs_left_running_by_a_killed_process(
    db_conn: psycopg.Connection,
) -> None:
    def running_since(started: datetime) -> int:
        row = db_conn.execute(
            "INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (started,)
        ).fetchone()
        assert row is not None
        return row[0]

    killed = running_since(NOW - timedelta(hours=7))
    still_going = running_since(NOW - timedelta(hours=1))  # maybe another machine's run

    db_run(db_conn, FakeFetcher())

    statuses = dict(
        db_conn.execute(
            "SELECT id, status FROM runs WHERE id = ANY(%s)", ([killed, still_going],)
        ).fetchall()
    )
    assert statuses == {killed: "failed", still_going: "running"}


# --- abort() never hides the real error (fake connection: these paths need real commits) ---


class FlakyConn:
    """Stands in for a psycopg connection whose commit, then rollback, fail."""

    class info:  # noqa: N801 (mirrors psycopg's attribute)
        transaction_status = None

    def __init__(self, on_commit: BaseException, on_rollback: BaseException | None = None):
        self.on_commit, self.on_rollback = on_commit, on_rollback
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1
        if self.commits > 1:  # the start() commit succeeds; finish()'s commit fails
            raise self.on_commit

    def rollback(self) -> None:
        if self.on_rollback is not None:
            raise self.on_rollback


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replaces the db functions DbRecorder calls; returns the finish_run calls made."""
    calls: list[str] = []

    def finish_run(conn: object, run_id: int, status: str, error: str | None = None) -> None:
        calls.append(status)
        if len(calls) > 1:  # finish() already closed the run
            raise LookupError(f"run {run_id} not found or already finished")

    monkeypatch.setattr("tracker.run.db.close_stale_runs", lambda conn, started_before: 0)
    monkeypatch.setattr("tracker.run.db.start_run", lambda conn: 1)
    monkeypatch.setattr("tracker.run.db.finish_run", finish_run)
    return calls


def test_a_dead_connection_during_finish_raises_its_own_error(fake_db: list[str]) -> None:
    conn = FlakyConn(
        on_commit=psycopg.OperationalError("server closed the connection"),
        on_rollback=psycopg.OperationalError("connection is closed"),
    )
    with pytest.raises(psycopg.OperationalError, match="server closed the connection"):
        run([], {}, DbRecorder(conn, now=lambda: NOW))  # type: ignore[arg-type]


def test_ctrl_c_after_finish_committed_still_raises_the_interrupt(fake_db: list[str]) -> None:
    conn = FlakyConn(on_commit=KeyboardInterrupt())  # the run row is already closed
    with pytest.raises(KeyboardInterrupt):
        run([], {}, DbRecorder(conn, now=lambda: NOW))  # type: ignore[arg-type]
    assert fake_db == ["succeeded", "failed"]  # abort() tried to close it, found it closed
