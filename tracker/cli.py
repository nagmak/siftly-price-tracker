"""`siftly` command-line entry point."""

import argparse
import sys

import psycopg

from price_history_mcp import db
from tracker import __version__
from tracker.config import ConfigError, load_watchlist
from tracker.watchlist import sync_watchlist


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siftly", description="Personal price tracker that alerts only on real sales."
    )
    parser.add_argument("--version", action="version", version=f"siftly {__version__}")
    commands = parser.add_subparsers(dest="command")
    watchlist = commands.add_parser("watchlist", help="manage the watched items")
    watchlist_commands = watchlist.add_subparsers(dest="action", required=True)
    watchlist_commands.add_parser(
        "sync",
        help="copy config/watchlist.yaml into the database; removed items become inactive",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "watchlist":  # the only action is "sync"
        return watchlist_sync()
    parser.print_help()
    return 0


def watchlist_sync() -> int:
    try:
        items = load_watchlist()  # validate before touching the database
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    try:
        # `with` commits once if the whole sync succeeds, else rolls back.
        with db.connect() as conn:
            result = sync_watchlist(conn, items)
    except (RuntimeError, psycopg.OperationalError) as exc:
        print(f"watchlist sync failed: {exc}", file=sys.stderr)
        return 1
    print(result.summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
