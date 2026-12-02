"""Checks on the test-database fixtures themselves (tests/conftest.py)."""

import psycopg
import pytest

from tests.conftest import TEST_DB_NAME, admin_database_url


def test_connects_to_dedicated_test_database(db: psycopg.Connection) -> None:
    # Locality is enforced by admin_database_url(); see test_refuses_non_local_database.
    assert db.execute("SELECT current_database()").fetchone() == (TEST_DB_NAME,)


def test_changes_are_visible_within_a_test(db: psycopg.Connection) -> None:
    db.execute("CREATE TABLE rollback_probe (id int)")
    db.execute("INSERT INTO rollback_probe VALUES (1)")
    assert db.execute("SELECT count(*) FROM rollback_probe").fetchone() == (1,)


def test_changes_are_rolled_back_between_tests(db: psycopg.Connection) -> None:
    # Runs after the test above (pytest keeps file order); its table must be gone.
    assert db.execute("SELECT to_regclass('rollback_probe')").fetchone() == (None,)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:pw@db.abcdefgh.supabase.co:5432/postgres",
        "postgresql://user:pw@10.0.0.5:5432/postgres",
    ],
)
def test_refuses_non_local_database(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", url)
    with pytest.raises(RuntimeError, match="local database"):
        admin_database_url()
