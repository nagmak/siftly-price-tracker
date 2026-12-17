"""`siftly` command-line entry point."""

import argparse
import logging
import sys
from datetime import UTC, datetime

import psycopg

from tracker import __version__, db
from tracker.config import ConfigError, load_stores, load_watchlist
from tracker.http import CurlFetcher
from tracker.run import DbRecorder, DryRunRecorder, build_adapters, run
from tracker.watchlist import EmptyWatchlistError, sync_watchlist


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siftly", description="Personal price tracker that alerts only on real sales."
    )
    parser.add_argument("--version", action="version", version=f"siftly {__version__}")
    commands = parser.add_subparsers(dest="command")
    watchlist = commands.add_parser("watchlist", help="manage the watched items")
    watchlist_commands = watchlist.add_subparsers(dest="action", required=True)
    sync = watchlist_commands.add_parser(
        "sync",
        help="copy config/watchlist.yaml into the database; removed items become inactive",
    )
    sync.add_argument(
        "--allow-empty",
        action="store_true",
        help="allow an empty watchlist to deactivate every item",
    )
    fetch = commands.add_parser(
        "run",
        help="fetch every active item once and record its price",
        description="Fetch every active item once and record its price. Exit code 0 when "
        "the run succeeded or was partial (some items or stores failed), 1 when it failed.",
    )
    fetch.add_argument(
        "--dry-run", action="store_true", help="fetch and print; write nothing to the database"
    )
    fetch.add_argument("--store", help="only this store (a name from config/stores.yaml)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "watchlist":  # the only action is "sync"
        return watchlist_sync(allow_empty=args.allow_empty)
    if args.command == "run":
        logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
        return fetch_run(dry_run=args.dry_run, store=args.store)
    parser.print_help()
    return 0


def watchlist_sync(allow_empty: bool = False) -> int:
    try:
        items = load_watchlist()  # validate before touching the database
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    try:
        # `with` commits once if the whole sync succeeds, else rolls back.
        with db.connect() as conn:
            result = sync_watchlist(conn, items, allow_empty=allow_empty)
    except (RuntimeError, psycopg.OperationalError, EmptyWatchlistError) as exc:
        print(f"watchlist sync failed: {exc}", file=sys.stderr)
        return 1
    print(result.summary())
    return 0


def fetch_run(dry_run: bool = False, store: str | None = None) -> int:
    try:
        stores = load_stores()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    if store is not None:
        if store not in stores:
            print(
                f"unknown store {store!r}; config/stores.yaml has: {', '.join(stores)}",
                file=sys.stderr,
            )
            return 1
        stores = {store: stores[store]}
    try:
        with db.connect() as conn:
            if dry_run:
                conn.read_only = True  # the database itself refuses writes
            items = [i for i in db.list_active_items(conn) if store is None or i.store == store]
            waiting = db.rate_limited_stores(conn, datetime.now(UTC))  # read-only
            adapters = build_adapters(stores, CurlFetcher.for_stores(stores))
            recorder = DryRunRecorder() if dry_run else DbRecorder(conn)
            report = run(items, adapters, recorder, waiting)
    except (RuntimeError, psycopg.Error) as exc:  # no DATABASE_URL, no curl, database down
        print(f"run failed: {exc}", file=sys.stderr)
        return 1
    print("\n".join(report.summary()))
    return 1 if report.status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
