"""Plain data-access functions for Siftly's Postgres database.

Every function takes an open connection and never commits: the caller owns
the transaction (a run commits once; tests roll back). The schema lives in
supabase/migrations/.

`observations` is append-only: this module has no update or delete for it,
and the database refuses both (trigger in the initial migration).
"""

import os
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

from tracker.models import Item, Observation

FinalRunStatus = Literal["succeeded", "partial", "failed"]


def _returned_id(row: tuple[Any, ...] | None) -> int:
    if row is None:
        raise RuntimeError("INSERT ... RETURNING id returned no row")
    return int(row[0])


def connect(url: str | None = None) -> psycopg.Connection[Any]:
    """Open a connection to DATABASE_URL (or `url`). Never hard-code the URL."""
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Add it to your env file (see example.env).")
    return psycopg.connect(url)


def upsert_item(conn: psycopg.Connection[Any], item: Item) -> int:
    """Insert a watched variant, or update it (and mark it active) if it exists."""
    row = conn.execute(
        """
        INSERT INTO items (store, handle, url, title, variant_id, size, colour,
                           target_price_cents, active)
        VALUES (%(store)s, %(handle)s, %(url)s, %(title)s, %(variant_id)s, %(size)s,
                %(colour)s, %(target_price_cents)s, true)
        ON CONFLICT ON CONSTRAINT items_variant_key DO UPDATE SET
            url = EXCLUDED.url,
            title = EXCLUDED.title,
            variant_id = EXCLUDED.variant_id,
            target_price_cents = EXCLUDED.target_price_cents,
            active = true
        RETURNING id
        """,
        item.model_dump(exclude={"id", "active", "added_at"}),
    ).fetchone()
    return _returned_id(row)


def list_active_items(conn: psycopg.Connection[Any]) -> list[Item]:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            "SELECT id, store, handle, url, title, variant_id, size, colour,"
            " target_price_cents, active, added_at"
            " FROM items WHERE active ORDER BY id"
        ).fetchall()
    return [Item.model_validate(row) for row in rows]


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
