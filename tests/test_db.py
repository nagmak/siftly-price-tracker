"""tracker/db.py against the local test database (see conftest.py)."""

import inspect
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from tests.conftest import item_data, observation_data
from tracker import db
from tracker.models import Item, Observation

Conn = psycopg.Connection[Any]


def shorts(**overrides: Any) -> Item:
    return Item.model_validate(item_data(**overrides))


def reading(item_id: int, ago: timedelta, price: int = 1520, **overrides: Any) -> Observation:
    when = datetime.now(UTC) - ago
    return Observation.model_validate(
        observation_data(item_id=item_id, observed_at=when, price_cents=price, **overrides)
    )


# --- items -----------------------------------------------------------------


def test_upsert_item_inserts_and_lists(db_conn: Conn) -> None:
    item_id = db.upsert_item(db_conn, shorts())
    [item] = db.list_active_items(db_conn)
    assert item.id == item_id
    assert item.size == "S"
    assert item.target_price_cents == 2000
    assert item.added_at is not None


def test_upsert_item_is_idempotent_and_updates(db_conn: Conn) -> None:
    first = db.upsert_item(db_conn, shorts())
    second = db.upsert_item(db_conn, shorts(target_price_cents=1800))
    assert first == second
    [item] = db.list_active_items(db_conn)
    assert item.target_price_cents == 1800


def test_variants_without_size_or_colour_are_one_row(db_conn: Conn) -> None:
    a = db.upsert_item(db_conn, shorts(size=None))
    b = db.upsert_item(db_conn, shorts(size=None))
    assert a == b
    assert db.upsert_item(db_conn, shorts(size="M")) != a


def test_list_active_items_skips_inactive(db_conn: Conn) -> None:
    keep = db.upsert_item(db_conn, shorts(size="S"))
    drop = db.upsert_item(db_conn, shorts(size="M"))
    db_conn.execute("UPDATE items SET active = false WHERE id = %s", (drop,))
    assert [i.id for i in db.list_active_items(db_conn)] == [keep]
    db.upsert_item(db_conn, shorts(size="M"))  # re-adding reactivates
    assert {i.id for i in db.list_active_items(db_conn)} == {keep, drop}


# --- observations ----------------------------------------------------------


def test_record_and_read_price_history(db_conn: Conn) -> None:
    item_id = db.upsert_item(db_conn, shorts())
    run_id = db.start_run(db_conn)
    old = db.record_observation(db_conn, reading(item_id, timedelta(days=40), price=3800))
    mid = db.record_observation(db_conn, reading(item_id, timedelta(days=10), run_id=run_id))
    new = db.record_observation(db_conn, reading(item_id, timedelta(hours=1), price=1499))

    history = db.get_price_history(db_conn, item_id, days=30)
    assert [o.id for o in history] == [mid, new]  # oldest first, 40-day-old one excluded
    assert history[0].run_id == run_id
    assert history[1].price_cents == 1499
    assert history[1].observed_at.utcoffset() == timedelta(0)
    assert [o.id for o in db.get_price_history(db_conn, item_id, days=90)] == [old, mid, new]


def test_unknown_stock_is_stored_as_null(db_conn: Conn) -> None:
    item_id = db.upsert_item(db_conn, shorts())
    obs = reading(item_id, timedelta(hours=1)).model_copy(update={"in_stock": None})
    db.record_observation(db_conn, obs)
    [stored] = db.get_price_history(db_conn, item_id, days=1)
    assert stored.in_stock is None


def test_price_history_rejects_non_positive_days(db_conn: Conn) -> None:
    with pytest.raises(ValueError, match="positive"):
        db.get_price_history(db_conn, 1, days=0)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE observations SET price_cents = 1",
        "DELETE FROM observations",
        "TRUNCATE observations",
        "TRUNCATE items CASCADE",
    ],
)
def test_observations_are_append_only_in_the_database(db_conn: Conn, statement: str) -> None:
    item_id = db.upsert_item(db_conn, shorts())
    db.record_observation(db_conn, reading(item_id, timedelta(hours=1)))
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        db_conn.execute(statement)


def test_db_module_has_no_observation_update_delete_or_truncate() -> None:
    source = inspect.getsource(db)
    pattern = r"(UPDATE|DELETE\s+FROM|TRUNCATE)\s+(TABLE\s+)?(public\.)?observations"
    assert not re.search(pattern, source, re.IGNORECASE)


def test_upsert_keeps_adapter_details_when_sync_omits_them(db_conn: Conn) -> None:
    item_id = db.upsert_item(db_conn, shorts(title="Light Hold Shorts", variant_id="v-s"))
    db.upsert_item(db_conn, shorts())  # watchlist sync: no title or variant_id
    [item] = db.list_active_items(db_conn)
    assert (item.id, item.title, item.variant_id) == (item_id, "Light Hold Shorts", "v-s")


@pytest.mark.parametrize("column", ["size", "colour"])
def test_empty_size_or_colour_rejected(db_conn: Conn, column: str) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        db.upsert_item(db_conn, shorts(**{column: ""}))


@pytest.mark.parametrize(
    "column, value",
    [("currency", "cad"), ("price_cents", -1), ("source_url", "http://x.test/")],
)
def test_schema_rejects_bad_observation_values(db_conn: Conn, column: str, value: Any) -> None:
    item_id = db.upsert_item(db_conn, shorts())
    row = reading(item_id, timedelta(hours=1)).model_dump(exclude={"id"}) | {column: value}
    with pytest.raises(psycopg.errors.CheckViolation):
        db_conn.execute(
            "INSERT INTO observations (item_id, run_id, observed_at, price_cents,"
            " compare_at_cents, currency, in_stock, source_url) VALUES (%(item_id)s,"
            " %(run_id)s, %(observed_at)s, %(price_cents)s, %(compare_at_cents)s,"
            " %(currency)s, %(in_stock)s, %(source_url)s)",
            row,
        )


# --- runs ------------------------------------------------------------------


def test_start_and_finish_run(db_conn: Conn) -> None:
    run_id = db.start_run(db_conn)
    status = db_conn.execute("SELECT status, finished_at FROM runs WHERE id = %s", (run_id,))
    assert status.fetchone() == ("running", None)

    db.finish_run(db_conn, run_id, "partial", error="alphalete: 503")
    row = db_conn.execute("SELECT status, error, finished_at FROM runs WHERE id = %s", (run_id,))
    status_, error, finished_at = row.fetchone() or (None, None, None)
    assert (status_, error) == ("partial", "alphalete: 503")
    assert finished_at is not None


def test_finish_run_refuses_unknown_or_finished_runs(db_conn: Conn) -> None:
    run_id = db.start_run(db_conn)
    db.finish_run(db_conn, run_id, "succeeded")
    with pytest.raises(LookupError):
        db.finish_run(db_conn, run_id, "failed")
    with pytest.raises(LookupError):
        db.finish_run(db_conn, 999_999, "failed")
    with pytest.raises(ValueError):
        db.finish_run(db_conn, run_id, "running")  # type: ignore[arg-type]


# --- connection and security ----------------------------------------------


def test_connect_opens_given_url(test_database_url: str) -> None:
    with db.connect(test_database_url) as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


def test_connect_reads_database_url(
    monkeypatch: pytest.MonkeyPatch, test_database_url: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    with db.connect() as conn:
        assert conn.execute("SELECT current_database()").fetchone() == ("siftly_test",)


def test_connect_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        db.connect()


def test_row_level_security_on_every_table(db_conn: Conn) -> None:
    rows = db_conn.execute(
        "SELECT relname, relrowsecurity FROM pg_class"
        " WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' ORDER BY relname"
    ).fetchall()
    assert {name for name, _ in rows} == {
        "alerts",
        "approvals",
        "items",
        "observations",
        "runs",
        "store_health",
    }
    assert all(rls for _, rls in rows), rows


def test_api_roles_have_no_table_privileges(db_conn: Conn) -> None:
    rows = db_conn.execute(
        "SELECT r.rolname, c.relname FROM pg_class c CROSS JOIN pg_roles r"
        " WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'"
        " AND r.rolname IN ('anon', 'authenticated')"
        " AND has_table_privilege(r.oid, c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')"
    ).fetchall()
    assert rows == []
