"""Sync the validated watchlist into the `items` table (`siftly watchlist sync`).

Only rows that differ are written, so a second sync with the same file writes
nothing. Items missing from the file are marked inactive, never deleted, so
their price history stays. The caller owns the transaction: commit once after
the whole sync, so a failure leaves the table as it was.
"""

from dataclasses import dataclass, field
from typing import Any

import psycopg

from price_history_mcp import db
from tracker.models import Item

VariantKey = tuple[str, str, str | None, str | None]


def _key(item: Item) -> VariantKey:
    return (item.store, item.handle, item.size, item.colour)


def describe(item: Item) -> str:
    """Short label such as `gymshark gymshark-light-hold-shorts-gs-black (size s)`."""
    variant = ", ".join(f"{k} {v}" for k, v in (("size", item.size), ("colour", item.colour)) if v)
    return f"{item.store} {item.handle}" + (f" ({variant})" if variant else "")


class EmptyWatchlistError(ValueError):
    """The watchlist is empty but the database has active items."""


@dataclass
class SyncResult:
    added: list[Item] = field(default_factory=list)
    updated: list[Item] = field(default_factory=list)
    reactivated: list[Item] = field(default_factory=list)
    unchanged: list[Item] = field(default_factory=list)
    deactivated: list[Item] = field(default_factory=list)

    def summary(self) -> str:
        groups = {
            "added": self.added,
            "updated": self.updated,
            "reactivated": self.reactivated,
            "unchanged": self.unchanged,
            "deactivated": self.deactivated,
        }
        lines = ["watchlist sync: " + ", ".join(f"{len(v)} {k}" for k, v in groups.items())]
        for name, items in groups.items():
            if name != "unchanged":
                lines += [f"  {name}: {describe(item)}" for item in items]
        return "\n".join(lines)


def sync_watchlist(
    conn: psycopg.Connection[Any], items: list[Item], allow_empty: bool = False
) -> SyncResult:
    """Make `items` match the watchlist: upsert what changed, deactivate what's gone.

    An empty watchlist would deactivate every item, so it is refused while any
    item is active unless `allow_empty` is set (e.g. a file commented out by mistake).
    """
    existing = {_key(row): row for row in db.list_items(conn)}
    active = sum(row.active for row in existing.values())
    if not items and active and not allow_empty:
        raise EmptyWatchlistError(
            f"the watchlist is empty, so sync would deactivate all {active} active items; "
            "run with --allow-empty if that's what you want"
        )
    result = SyncResult()
    in_file: set[int] = set()
    for item in items:
        old = existing.get(_key(item))
        if old is None:
            result.added.append(item)
        elif not old.active:
            result.reactivated.append(item)
        elif (old.url, old.target_price_cents) != (item.url, item.target_price_cents):
            result.updated.append(item)
        else:
            result.unchanged.append(item)
            in_file.add(old.id)
            continue
        in_file.add(db.upsert_item(conn, item))

    gone = [row for row in existing.values() if row.active and row.id not in in_file]
    db.deactivate_items(conn, [row.id for row in gone])
    result.deactivated = gone
    return result
