"""`siftly run`: fetch every active item once, record each observation, log the run.

The loop here knows nothing about the database: it reports through a `Recorder`.
`DbRecorder` writes the run row and observations (committing as it goes, so a
crash keeps what was already read); `DryRunRecorder` only prints.

One store failing never stops the others. Each item's `AdapterError` is counted
against its store; a 429 (`RateLimited`) skips the rest of that store this run and
is reported, not counted as a failure. Only error class names and counts are
stored: never text a store sent.

Store health (F06b, `store_health`), updated by `DbRecorder` at the end of a run:
- A store *fails* a run when it read nothing and had a store-side error (Blocked,
  Unavailable, ParseError). NotFound and VariantMissing are watchlist problems and,
  like 429s, leave the count alone. Any observation resets it.
- 3 failed runs in a row mark the store unhealthy: a warning each run, but the
  store is still fetched so it can recover.
- A 429's Retry-After (capped at 24 h) is remembered; later runs, dry runs too,
  skip the store until then without a request.
- A real run first closes runs left 'running' for 6+ hours (a killed process).
"""

import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import chain, zip_longest
from typing import Any, Literal, Protocol

import psycopg
from psycopg.pq import TransactionStatus

from tracker import db
from tracker.adapters.base import (
    AdapterError,
    Blocked,
    ParseError,
    RateLimited,
    StoreAdapter,
    Unavailable,
)
from tracker.adapters.gymshark import GymsharkAdapter
from tracker.adapters.shopify import ShopifyFeedAdapter
from tracker.config import Store
from tracker.db import FinalRunStatus
from tracker.http import Fetcher
from tracker.models import Item, Observation, StoreHealth
from tracker.watchlist import describe

log = logging.getLogger(__name__)

# stores.yaml `adapter` -> the class that reads that kind of store.
ADAPTERS: dict[str, Callable[[Store, Fetcher], StoreAdapter]] = {
    "gymshark": GymsharkAdapter,
    "shopify": ShopifyFeedAdapter,  # the store-wide feed, per-item .json as fallback
}
MAX_ERROR_CHARS = 1000
UNHEALTHY_AFTER = 3  # failed runs in a row
MAX_RATE_LIMIT_WAIT = timedelta(hours=24)
STALE_RUN_AGE = timedelta(hours=6)
# Errors that say something about the store, not about one watched item.
STORE_SIDE_ERRORS = (Blocked, Unavailable, ParseError)
Outcome = Literal["success", "failure", "neutral"]
NO_ITEMS_HINT = (
    "  no active items: add some to config/watchlist.yaml, then run `siftly watchlist sync`"
)


@dataclass
class StoreReport:
    observed: int = 0
    failures: Counter[str] = field(default_factory=Counter)  # error class name -> count
    rate_limited: bool = False
    retry_after: int | None = None
    skipped: int = 0  # not requested after a 429, this run or an earlier one
    waiting_until: datetime | None = None  # an earlier run's 429 asked us to wait
    store_side_errors: int = 0
    known: bool = True  # False: the store isn't in stores.yaml (no health row)

    @property
    def held_back(self) -> bool:
        """Items went unread because the store asked us to wait (not a failure)."""
        return self.rate_limited or self.waiting_until is not None

    @property
    def outcome(self) -> Outcome:
        if self.observed:
            return "success"
        return "failure" if self.store_side_errors else "neutral"

    def summary(self) -> str:
        parts = [f"{self.observed} observed"]
        parts += [f"{n} {name}" for name, n in sorted(self.failures.items())]
        if self.rate_limited:
            wait = f", retry after {self.retry_after} s" if self.retry_after is not None else ""
            parts.append(f"rate limited (429{wait}), {self.skipped} skipped")
        if self.waiting_until is not None:
            until = self.waiting_until.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
            parts.append(f"waiting until {until} after a 429, {self.skipped} skipped")
        return ", ".join(parts)


@dataclass
class RunReport:
    stores: dict[str, StoreReport] = field(default_factory=dict)

    @property
    def observed(self) -> int:
        return sum(s.observed for s in self.stores.values())

    @property
    def status(self) -> FinalRunStatus:
        if not any(s.failures or s.held_back for s in self.stores.values()):
            return "succeeded"  # includes a run with no active items
        failed_stores = sum(1 for s in self.stores.values() if s.failures)
        # A 429 isn't a failure: a run that read nothing only because of 429s is partial.
        return "failed" if not self.observed and failed_stores else "partial"

    def problems(self) -> str | None:
        """Short per-store summary of what went wrong, for `runs.error`; None if nothing."""
        lines = [
            f"{name}: {report.summary()}"
            for name, report in sorted(self.stores.items())
            if report.failures or report.held_back
        ]
        return "; ".join(lines)[:MAX_ERROR_CHARS] if lines else None

    def summary(self) -> list[str]:
        head = f"run {self.status}: {self.observed} observed"
        if not self.stores:
            return [head, NO_ITEMS_HINT]
        return [head] + [f"  {name}: {r.summary()}" for name, r in sorted(self.stores.items())]


class Recorder(Protocol):
    def start(self) -> None: ...
    def record(self, obs: Observation, item: Item) -> None: ...
    def finish(self, report: RunReport) -> None: ...
    def abort(self, exc: BaseException) -> None: ...


class DbRecorder:
    """Writes the run row, observations and store health. Commits after each step via
    `commit`, so tests (whose connection rolls back) pass a no-op."""

    def __init__(
        self,
        conn: psycopg.Connection[Any],
        commit: Callable[[], None] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.conn = conn
        self.commit = commit if commit is not None else conn.commit
        self.now = now
        self.run_id: int | None = None
        self._finishing = False  # finish() has written but not yet committed

    def start(self) -> None:
        stale = db.close_stale_runs(self.conn, started_before=self.now() - STALE_RUN_AGE)
        if stale:
            log.warning("closed %d run(s) left 'running' by a killed process as failed", stale)
        self.run_id = db.start_run(self.conn)
        self.commit()  # the run row is visible (status 'running') while the run goes

    def record(self, obs: Observation, item: Item) -> None:
        db.record_observation(self.conn, obs.model_copy(update={"run_id": self.run_id}))
        self.commit()

    def finish(self, report: RunReport) -> None:
        if self.run_id is None:
            raise RuntimeError("finish() before start()")
        self._finishing = True
        db.finish_run(self.conn, self.run_id, report.status, report.problems())
        now = self.now()
        for name, store in sorted(report.stores.items()):
            if not store.known:
                continue
            health = next_health(db.get_store_health(self.conn, name), name, store, now)
            db.save_store_health(self.conn, health)
            if health.unhealthy_since is not None:
                log.warning(
                    "%s: unhealthy since %s (%d failed runs in a row)",
                    name,
                    health.unhealthy_since.strftime("%Y-%m-%d %H:%M UTC"),
                    health.consecutive_failures,
                )
        self.commit()  # the run's status and every store's health land together
        self._finishing = False

    def abort(self, exc: BaseException) -> None:
        """Try to close the run as failed after an unexpected error. Best effort: if
        that fails too, log it and let the caller re-raise the original error; the
        next real run's stale sweep closes the run 6 hours later."""
        if self.run_id is None:
            return
        try:
            if self._finishing or self.conn.info.transaction_status == TransactionStatus.INERROR:
                # A failed statement, or finish() stopped before its commit (e.g. Ctrl-C):
                # undo its half-written status and health. Observations were committed
                # one by one, so nothing read is lost.
                self.conn.rollback()
            db.finish_run(self.conn, self.run_id, "failed", f"stopped by {type(exc).__name__}")
            self.commit()
        except (psycopg.Error, LookupError) as cleanup:
            # psycopg.Error: the connection is gone. LookupError: finish() had already
            # committed, so the run is closed with its real status.
            log.warning("run %d: not closed as failed (%s)", self.run_id, type(cleanup).__name__)
        finally:
            self._finishing = False


class DryRunRecorder:
    """Prints what a run would record; writes nothing."""

    def __init__(self, out: Callable[[str], None] = print) -> None:
        self.out = out

    def start(self) -> None:
        self.out("dry run: nothing is written to the database")

    def record(self, obs: Observation, item: Item) -> None:
        was = f", was {obs.compare_at_cents / 100:.2f}" if obs.compare_at_cents else ""
        stock = {True: "in stock", False: "sold out", None: "stock unknown"}[obs.in_stock]
        self.out(f"  {describe(item)}: {obs.price_cents / 100:.2f} {obs.currency}{was}, {stock}")

    def finish(self, report: RunReport) -> None:
        pass

    def abort(self, exc: BaseException) -> None:
        pass


def next_health(
    old: StoreHealth | None, store: str, report: StoreReport, now: datetime
) -> StoreHealth:
    """The store's health after this run's `report` (rules in the module docstring)."""
    now = now.astimezone(UTC)  # model_copy doesn't validate, so normalise here
    health = old or StoreHealth(store=store)
    if report.outcome == "success":
        health = health.model_copy(update={"consecutive_failures": 0, "unhealthy_since": None})
    elif report.outcome == "failure":
        failures = health.consecutive_failures + 1
        since = health.unhealthy_since or (now if failures >= UNHEALTHY_AFTER else None)
        health = health.model_copy(
            update={"consecutive_failures": failures, "unhealthy_since": since}
        )
    if report.rate_limited and report.retry_after is not None:
        wait = min(timedelta(seconds=report.retry_after), MAX_RATE_LIMIT_WAIT)
        health = health.model_copy(update={"rate_limited_until": now + wait})
    return health


def build_adapters(stores: Mapping[str, Store], fetcher: Fetcher) -> dict[str, StoreAdapter]:
    return {name: ADAPTERS[store.adapter](store, fetcher) for name, store in stores.items()}


def run(
    items: Sequence[Item],
    adapters: Mapping[str, StoreAdapter],
    recorder: Recorder,
    waiting: Mapping[str, datetime] | None = None,
) -> RunReport:
    """Fetch each item once and record it. Stores in `waiting` (an earlier 429) are
    skipped without a request. Unexpected errors close the run as failed and
    propagate; adapter errors are counted per store and the run carries on."""
    recorder.start()
    try:
        report = _fetch_all(items, adapters, recorder, waiting or {})
        recorder.finish(report)
    except BaseException as exc:
        recorder.abort(exc)
        raise
    return report


def _fetch_all(
    items: Sequence[Item],
    adapters: Mapping[str, StoreAdapter],
    recorder: Recorder,
    waiting: Mapping[str, datetime],
) -> RunReport:
    report = RunReport()
    for item in _take_turns(items):
        store = report.stores.setdefault(item.store, StoreReport())
        adapter = adapters.get(item.store)
        if adapter is None:  # in the database but not in stores.yaml: never fetched
            store.known = False
            store.failures["UnknownStore"] += 1
            log.warning("%s: store is not in stores.yaml; not fetched", describe(item))
            continue
        if item.store in waiting:
            store.waiting_until = waiting[item.store]
            store.skipped += 1
            continue
        if store.rate_limited:
            store.skipped += 1
            continue
        try:
            obs = adapter.fetch(item)
        except RateLimited as exc:  # before AdapterError: it's a Blocked subclass
            store.rate_limited, store.retry_after = True, exc.retry_after
            log.warning("%s: rate limited; skipping its other items this run", item.store)
            continue
        except AdapterError as exc:
            store.failures[type(exc).__name__] += 1
            store.store_side_errors += isinstance(exc, STORE_SIDE_ERRORS)
            log.warning("%s: %s: %s", describe(item), type(exc).__name__, exc)
            continue
        recorder.record(obs, item)
        store.observed += 1
    return report


def _take_turns(items: Sequence[Item]) -> list[Item]:
    """Items ordered one store at a time in turn, so each store's delay overlaps the
    others' requests instead of adding up."""
    by_store: dict[str, list[Item]] = defaultdict(list)
    for item in items:
        by_store[item.store].append(item)
    rounds = zip_longest(*by_store.values())
    return [item for item in chain.from_iterable(rounds) if item is not None]
