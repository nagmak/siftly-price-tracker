"""Plain data-access functions for Siftly's Postgres database.

Every function takes an open connection and never commits: the caller owns
the transaction (tests roll back). Commit small and often, never one
transaction for a whole run: commit `start_run` right away and each item's
writes as they land (or use a savepoint per item). Otherwise one failed
INSERT aborts the transaction and loses every store's readings, and a killed
run keeps nothing to resume from (F06, F11). The schema lives in
supabase/migrations/.

`observations` is append-only: this module has no update, delete or truncate
for it, and the database refuses all three (trigger in the initial migration).
"""

import os
from datetime import datetime
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from tracker.models import Item, Observation, StoreHealth

FinalRunStatus = Literal["succeeded", "partial", "failed"]


def _returned_id(row: tuple[Any, ...] | None) -> int:
    if row is None:
        raise RuntimeError("INSERT ... RETURNING id returned no row")
    return int(row[0])


def connect(url: str | None = None) -> psycopg.Connection[Any]:
    """Open a connection to DATABASE_URL (or `url`). Never hard-code the URL."""
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Put it in your env file (see example.env) and run "
            "commands with `uv run --env-file <file> ...`."
        )
    return psycopg.connect(url)


def upsert_item(conn: psycopg.Connection[Any], item: Item) -> int:
    """Insert a watched variant, or update it (and mark it active) if it exists.

    Watchlist sync passes no title or variant_id, so existing values found by
    the adapters are kept rather than overwritten with NULL. A NULL target price
    does clear the target. `item.active` is ignored: upserting always activates.
    """
    row = conn.execute(
        """
        INSERT INTO items (store, handle, url, title, variant_id, size, colour,
                           target_price_cents, active)
        VALUES (%(store)s, %(handle)s, %(url)s, %(title)s, %(variant_id)s, %(size)s,
                %(colour)s, %(target_price_cents)s, true)
        ON CONFLICT ON CONSTRAINT items_variant_key DO UPDATE SET
            url = EXCLUDED.url,
            title = COALESCE(EXCLUDED.title, items.title),
            variant_id = COALESCE(EXCLUDED.variant_id, items.variant_id),
            target_price_cents = EXCLUDED.target_price_cents,
            active = true
        RETURNING id
        """,
        item.model_dump(exclude={"id", "active", "added_at"}),
    ).fetchone()
    return _returned_id(row)


def list_active_items(conn: psycopg.Connection[Any]) -> list[Item]:
    return _select_items(conn, include_inactive=False)


def list_items(conn: psycopg.Connection[Any]) -> list[Item]:
    """Every item, active or not (watchlist sync needs both)."""
    return _select_items(conn, include_inactive=True)


def _select_items(conn: psycopg.Connection[Any], include_inactive: bool) -> list[Item]:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            "SELECT id, store, handle, url, title, variant_id, size, colour,"
            " target_price_cents, active, added_at"
            " FROM items WHERE active OR %s ORDER BY id",
            (include_inactive,),
        ).fetchall()
    return [Item.model_validate(row) for row in rows]


def deactivate_items(conn: psycopg.Connection[Any], item_ids: list[int]) -> int:
    """Mark items inactive (never delete: their history stays). Returns rows changed."""
    if not item_ids:
        return 0
    cur = conn.execute("UPDATE items SET active = false WHERE id = ANY(%s) AND active", (item_ids,))
    return cur.rowcount


def record_observation(conn: psycopg.Connection[Any], obs: Observation) -> int:
    """Append one price reading. There is deliberately no update or delete."""
    row = conn.execute(
        """
        INSERT INTO observations (item_id, run_id, observed_at, price_cents,
                                  compare_at_cents, currency, in_stock, source_url)
        VALUES (%(item_id)s, %(run_id)s, %(observed_at)s, %(price_cents)s,
                %(compare_at_cents)s, %(currency)s, %(in_stock)s, %(source_url)s)
        RETURNING id
        """,
        obs.model_dump(exclude={"id"}),
    ).fetchone()
    return _returned_id(row)


def get_price_history(conn: psycopg.Connection[Any], item_id: int, days: int) -> list[Observation]:
    """Observations for one item from the last `days` days, oldest first."""
    if days <= 0:
        raise ValueError(f"days must be positive, got {days}")
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            "SELECT id, item_id, run_id, observed_at, price_cents, compare_at_cents,"
            " currency, in_stock, source_url FROM observations"
            " WHERE item_id = %s AND observed_at >= now() - make_interval(days => %s)"
            " ORDER BY observed_at, id",
            (item_id, days),
        ).fetchall()
    return [Observation.model_validate(row) for row in rows]


def start_run(conn: psycopg.Connection[Any]) -> int:
    return _returned_id(conn.execute("INSERT INTO runs DEFAULT VALUES RETURNING id").fetchone())


def finish_run(
    conn: psycopg.Connection[Any],
    run_id: int,
    status: FinalRunStatus,
    error: str | None = None,
) -> None:
    """Close a run with its final status. Raises if the run doesn't exist or is closed."""
    if status not in ("succeeded", "partial", "failed"):
        raise ValueError(f"not a final run status: {status!r}")
    cur = conn.execute(
        "UPDATE runs SET finished_at = now(), status = %s, error = %s"
        " WHERE id = %s AND finished_at IS NULL",
        (status, error, run_id),
    )
    if cur.rowcount != 1:
        raise LookupError(f"run {run_id} not found or already finished")


def close_stale_runs(conn: psycopg.Connection[Any], started_before: datetime) -> int:
    """Close runs still 'running' that started before `started_before` (a killed
    process) as failed. Returns how many were closed."""
    cur = conn.execute(
        "UPDATE runs SET finished_at = now(), status = 'failed',"
        " error = 'abandoned: still running hours later (process killed?)'"
        " WHERE finished_at IS NULL AND started_at < %s",
        (started_before,),
    )
    return cur.rowcount


def get_store_health(conn: psycopg.Connection[Any], store: str) -> StoreHealth:
    """The store's health row (a fresh one if it had none), locked until the transaction
    ends. Writes: only call it on a real run."""
    # Create the row first so FOR UPDATE always has a row to lock: two overlapping
    # runs then queue here instead of both starting from "no row".
    conn.execute(
        "INSERT INTO store_health (store) VALUES (%s) ON CONFLICT (store) DO NOTHING", (store,)
    )
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT store, consecutive_failures, unhealthy_since, rate_limited_until"
            " FROM store_health WHERE store = %s FOR UPDATE",
            (store,),
        ).fetchone()
    return StoreHealth.model_validate(row)


def save_store_health(conn: psycopg.Connection[Any], health: StoreHealth) -> None:
    conn.execute(
        """
        INSERT INTO store_health (store, consecutive_failures, unhealthy_since,
                                  rate_limited_until, updated_at)
        VALUES (%(store)s, %(consecutive_failures)s, %(unhealthy_since)s,
                %(rate_limited_until)s, now())
        ON CONFLICT (store) DO UPDATE SET
            consecutive_failures = EXCLUDED.consecutive_failures,
            unhealthy_since = EXCLUDED.unhealthy_since,
            rate_limited_until = EXCLUDED.rate_limited_until,
            updated_at = now()
        """,
        health.model_dump(),
    )


def rate_limited_stores(conn: psycopg.Connection[Any], now: datetime) -> dict[str, datetime]:
    """Stores a 429 asked us to leave alone until a time after `now`. Read-only."""
    rows = conn.execute(
        "SELECT store, rate_limited_until FROM store_health WHERE rate_limited_until > %s",
        (now,),
    ).fetchall()
    return dict(rows)
