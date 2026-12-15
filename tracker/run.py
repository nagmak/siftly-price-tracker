"""`siftly run`: fetch every active item once, record each observation, log the run.

The loop here knows nothing about the database: it reports through a `Recorder`.
`DbRecorder` writes the run row and observations (committing as it goes, so a
crash keeps what was already read); `DryRunRecorder` only prints.

One store failing never stops the others. Each item's `AdapterError` is counted
against its store; a 429 (`RateLimited`) skips the rest of that store this run and
is reported, not counted as a failure (F06b persists `retry_after` across runs).
Only error class names and counts are stored: never text a store sent.
"""

import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import chain, zip_longest
from typing import Any, Protocol

import psycopg
from psycopg.pq import TransactionStatus

from tracker import db
from tracker.adapters.base import AdapterError, RateLimited, StoreAdapter
from tracker.adapters.gymshark import GymsharkAdapter
from tracker.adapters.shopify import ShopifyAdapter
from tracker.config import Store
from tracker.db import FinalRunStatus
from tracker.http import Fetcher
from tracker.models import Item, Observation
from tracker.watchlist import describe

log = logging.getLogger(__name__)

# stores.yaml `adapter` -> the class that reads that kind of store.
ADAPTERS: dict[str, Callable[[Store, Fetcher], StoreAdapter]] = {
    "gymshark": GymsharkAdapter,
    "shopify": ShopifyAdapter,
}
MAX_ERROR_CHARS = 1000
NO_ITEMS_HINT = (
    "  no active items: add some to config/watchlist.yaml, then run `siftly watchlist sync`"
)


@dataclass
class StoreReport:
    observed: int = 0
    failures: Counter[str] = field(default_factory=Counter)  # error class name -> count
    rate_limited: bool = False
    retry_after: int | None = None
    skipped: int = 0  # not requested after a 429

    def summary(self) -> str:
        parts = [f"{self.observed} observed"]
        parts += [f"{n} {name}" for name, n in sorted(self.failures.items())]
        if self.rate_limited:
            wait = f", retry after {self.retry_after} s" if self.retry_after is not None else ""
            parts.append(f"rate limited (429{wait}), {self.skipped} skipped")
        return ", ".join(parts)


@dataclass
class RunReport:
    stores: dict[str, StoreReport] = field(default_factory=dict)

    @property
    def observed(self) -> int:
        return sum(s.observed for s in self.stores.values())

    @property
    def status(self) -> FinalRunStatus:
        if not any(s.failures or s.rate_limited for s in self.stores.values()):
            return "succeeded"  # includes a run with no active items
        failed_stores = sum(1 for s in self.stores.values() if s.failures)
        # A 429 isn't a failure: a run that read nothing only because of 429s is partial.
        return "failed" if not self.observed and failed_stores else "partial"

    def problems(self) -> str | None:
        """Short per-store summary of what went wrong, for `runs.error`; None if nothing."""
        lines = [
            f"{name}: {report.summary()}"
            for name, report in sorted(self.stores.items())
            if report.failures or report.rate_limited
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
    """Writes the run row and observations. Commits after each step via `commit`, so
    tests (whose connection rolls back) pass a no-op."""

    def __init__(
        self, conn: psycopg.Connection[Any], commit: Callable[[], None] | None = None
    ) -> None:
        self.conn = conn
        self.commit = commit if commit is not None else conn.commit
        self.run_id: int | None = None

    def start(self) -> None:
        self.run_id = db.start_run(self.conn)
        self.commit()  # the run row is visible (status 'running') while the run goes

    def record(self, obs: Observation, item: Item) -> None:
        db.record_observation(self.conn, obs.model_copy(update={"run_id": self.run_id}))
        self.commit()

    def finish(self, report: RunReport) -> None:
        if self.run_id is None:
            raise RuntimeError("finish() before start()")
        db.finish_run(self.conn, self.run_id, report.status, report.problems())
        self.commit()

    def abort(self, exc: BaseException) -> None:
        """Close the run as failed after an unexpected error; never leave it 'running'."""
        if self.run_id is None:
            return
        if self.conn.info.transaction_status == TransactionStatus.INERROR:
            self.conn.rollback()  # a failed statement; observations were committed already
        db.finish_run(self.conn, self.run_id, "failed", f"stopped by {type(exc).__name__}")
        self.commit()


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


def build_adapters(stores: Mapping[str, Store], fetcher: Fetcher) -> dict[str, StoreAdapter]:
    return {name: ADAPTERS[store.adapter](store, fetcher) for name, store in stores.items()}


def run(
    items: Sequence[Item], adapters: Mapping[str, StoreAdapter], recorder: Recorder
) -> RunReport:
    """Fetch each item once and record it. Unexpected errors close the run as failed
    and propagate; adapter errors are counted per store and the run carries on."""
    recorder.start()
    try:
        report = _fetch_all(items, adapters, recorder)
        recorder.finish(report)
    except BaseException as exc:
        recorder.abort(exc)
        raise
    return report


def _fetch_all(
    items: Sequence[Item], adapters: Mapping[str, StoreAdapter], recorder: Recorder
) -> RunReport:
    report = RunReport()
    for item in _take_turns(items):
        store = report.stores.setdefault(item.store, StoreReport())
        adapter = adapters.get(item.store)
        if adapter is None:  # in the database but not in stores.yaml: never fetched
            store.failures["UnknownStore"] += 1
            log.warning("%s: store is not in stores.yaml; not fetched", describe(item))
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
