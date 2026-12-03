"""tracker/watchlist.py: `siftly watchlist sync` against the local test database."""

import psycopg
import pytest

from price_history_mcp import db
from tests.conftest import item_data, observation_data
from tracker.models import Item, Observation
from tracker.watchlist import EmptyWatchlistError, sync_watchlist

SHORTS_S = Item(**item_data(size="s"))
SHORTS_M = Item(**item_data(size="m", target_price_cents=None))


def item_rows(conn: psycopg.Connection) -> list[tuple]:
    """Every row with its physical location: any UPDATE, even a no-op, moves ctid."""
    return conn.execute("SELECT ctid::text, * FROM items ORDER BY id").fetchall()


def test_first_sync_adds_and_second_sync_writes_nothing(db_conn: psycopg.Connection) -> None:
    first = sync_watchlist(db_conn, [SHORTS_S, SHORTS_M])
    assert (len(first.added), first.unchanged) == (2, [])
    assert [(i.size, i.target_price_cents) for i in db.list_active_items(db_conn)] == [
        ("s", 2000),
        ("m", None),
    ]

    before = item_rows(db_conn)
    second = sync_watchlist(db_conn, [SHORTS_S, SHORTS_M])
    assert (second.added, second.updated, second.deactivated) == ([], [], [])
    assert len(second.unchanged) == 2
    assert item_rows(db_conn) == before


def test_changed_target_updates_the_same_row(db_conn: psycopg.Connection) -> None:
    sync_watchlist(db_conn, [SHORTS_S])
    [before] = db.list_active_items(db_conn)
    result = sync_watchlist(db_conn, [SHORTS_S.model_copy(update={"target_price_cents": 1500})])
    [after] = db.list_active_items(db_conn)
    assert len(result.updated) == 1
    assert (after.id, after.target_price_cents) == (before.id, 1500)


def test_removed_item_goes_inactive_keeps_history_and_comes_back(
    db_conn: psycopg.Connection,
) -> None:
    sync_watchlist(db_conn, [SHORTS_S, SHORTS_M])
    [s_item, m_item] = db.list_active_items(db_conn)
    db.record_observation(db_conn, Observation(**observation_data(item_id=m_item.id)))

    removed = sync_watchlist(db_conn, [SHORTS_S])
    assert [i.id for i in removed.deactivated] == [m_item.id]
    assert [i.id for i in db.list_active_items(db_conn)] == [s_item.id]
    assert len(db.get_price_history(db_conn, m_item.id, days=36500)) == 1

    back = sync_watchlist(db_conn, [SHORTS_S, SHORTS_M])
    assert len(back.reactivated) == 1
    assert [i.id for i in db.list_active_items(db_conn)] == [s_item.id, m_item.id]


def test_empty_watchlist_is_refused_unless_allowed(db_conn: psycopg.Connection) -> None:
    sync_watchlist(db_conn, [SHORTS_S, SHORTS_M])
    with pytest.raises(EmptyWatchlistError, match="deactivate all 2 active items"):
        sync_watchlist(db_conn, [])
    assert len(db.list_active_items(db_conn)) == 2

    result = sync_watchlist(db_conn, [], allow_empty=True)
    assert len(result.deactivated) == 2
    assert db.list_active_items(db_conn) == []
