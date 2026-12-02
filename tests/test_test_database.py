"""Checks on the test-database fixtures themselves (tests/conftest.py)."""

import psycopg
import pytest

from tests.conftest import TEST_DB_NAME, admin_database_url


def test_connects_to_dedicated_test_database(db_conn: psycopg.Connection) -> None:
    # Locality is enforced by admin_database_url(); see test_refuses_non_local_database.
    assert db_conn.execute("SELECT current_database()").fetchone() == (TEST_DB_NAME,)


def test_changes_are_visible_within_a_test(db_conn: psycopg.Connection) -> None:
    db_conn.execute("CREATE TABLE rollback_probe (id int)")
    db_conn.execute("INSERT INTO rollback_probe VALUES (1)")
    assert db_conn.execute("SELECT count(*) FROM rollback_probe").fetchone() == (1,)


def test_changes_are_rolled_back_between_tests(db_conn: psycopg.Connection) -> None:
    # Runs after the test above (pytest keeps file order); its table must be gone.
    assert db_conn.execute("SELECT to_regclass('rollback_probe')").fetchone() == (None,)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:pw@db.abcdefgh.supabase.co:5432/postgres",
        "postgresql://user:pw@10.0.0.5:5432/postgres",
        # libpq overrides that a plain hostname check would miss
        "postgresql://user:pw@localhost/postgres?host=db.abcdefgh.supabase.co",
        "postgresql://user:pw@localhost/postgres?hostaddr=10.0.0.5",
        "postgresql://user:pw@127.0.0.1,db.abcdefgh.supabase.co/postgres",
    ],
)
def test_refuses_non_local_database(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", url)
    with pytest.raises(RuntimeError, match="local database"):
        admin_database_url()


@pytest.mark.parametrize("var", ["PGHOSTADDR", "PGSERVICE"])
def test_refuses_libpq_env_redirects(monkeypatch: pytest.MonkeyPatch, var: str) -> None:
    monkeypatch.setenv(var, "10.0.0.5")
    with pytest.raises(RuntimeError, match=var):
        admin_database_url()
