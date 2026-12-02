"""Shared pytest fixtures.

Database tests run against the Supabase local stack (`supabase start`), never
the real Supabase project. Each test session drops and recreates a dedicated
`siftly_test` database, and each test runs inside a transaction that is rolled
back, so tests start clean and can't affect each other.
"""

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

# Supabase local's fixed development credentials (`supabase status`); not a secret.
LOCAL_SUPABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
TEST_DB_NAME = "siftly_test"
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

# --- sample data shared by model and database tests ------------------------

SHORTS_URL = "https://ca.gymshark.com/products/gymshark-light-hold-shorts-gs-black"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def item_data(**overrides: Any) -> dict[str, Any]:
    """A valid `Item` payload (Light Hold Shorts, size S) with overrides applied."""
    return {
        "store": "gymshark",
        "handle": "gymshark-light-hold-shorts-gs-black",
        "url": SHORTS_URL,
        "size": "S",
        "target_price_cents": 2000,
    } | overrides


def observation_data(**overrides: Any) -> dict[str, Any]:
    """A valid `Observation` payload (on sale: 15.20, was 38.00) with overrides applied."""
    return {
        "item_id": 1,
        "observed_at": NOW,
        "price_cents": 1520,
        "compare_at_cents": 3800,
        "currency": "CAD",
        "in_stock": True,
        "source_url": SHORTS_URL,
    } | overrides


# --- local test database ---------------------------------------------------


def admin_database_url() -> str:
    """URL of the local server's admin database, from TEST_DATABASE_URL or the default.

    Refuses anything that isn't on this machine, so tests can never reach real data.
    """
    url = os.environ.get("TEST_DATABASE_URL") or LOCAL_SUPABASE_URL
    # libpq also takes these from the environment, overriding what the URL says.
    for var in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        if os.environ.get(var):
            raise RuntimeError(f"Unset {var} before running tests; it can redirect the connection.")
    # Parse as libpq does, so `?host=` / `?hostaddr=` overrides can't sneak past.
    params = conninfo_to_dict(url)
    hosts = {h for key in ("host", "hostaddr") for h in str(params.get(key) or "").split(",") if h}
    if not hosts or not hosts <= LOCAL_HOSTS:
        raise RuntimeError(
            f"TEST_DATABASE_URL must point at a local database, not {sorted(hosts)!r}. "
            "Tests never run against a remote Supabase project."
        )
    return url


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """Create a fresh `siftly_test` database for this session and return its URL."""
    admin_url = admin_database_url()
    try:
        admin = psycopg.connect(admin_url, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        message = f"Local test database unreachable ({exc}). Run `supabase start`."
        if os.environ.get("SIFTLY_REQUIRE_DB") == "1":
            pytest.fail(message)
        pytest.skip(message)
    with admin:
        name = sql.Identifier(TEST_DB_NAME)
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
    url = make_conninfo(admin_url, dbname=TEST_DB_NAME)
    apply_migrations(url)
    return url


def apply_migrations(url: str) -> None:
    """Apply supabase/migrations/*.sql in filename (timestamp) order.

    Same order as Supabase, but into a bare database in one transaction. The bare
    database lacks Supabase's default API grants, so API lockdown is checked on
    Supabase local itself (`supabase db reset`), not by these tests.
    """
    with psycopg.connect(url) as conn:
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            conn.execute(path.read_text())  # trusted repo file, no parameters
        conn.commit()


@pytest.fixture
def db_conn(test_database_url: str) -> Iterator[psycopg.Connection]:
    """A connection whose changes are rolled back when the test ends."""
    with psycopg.connect(test_database_url) as conn:
        try:
            yield conn
        finally:
            conn.rollback()
