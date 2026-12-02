"""Shared pytest fixtures.

Database tests run against the Supabase local stack (`supabase start`), never
the real Supabase project. Each test session drops and recreates a dedicated
`siftly_test` database, and each test runs inside a transaction that is rolled
back, so tests start clean and can't affect each other.
"""

import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

# Supabase local's fixed development credentials (`supabase status`); not a secret.
LOCAL_SUPABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
TEST_DB_NAME = "siftly_test"
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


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


def with_database(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{name}"))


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
    url = with_database(admin_url, TEST_DB_NAME)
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
