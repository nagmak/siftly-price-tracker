"""`siftly` command-line entry point."""

import argparse

from tracker import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siftly", description="Personal price tracker that alerts only on real sales."
    )
    parser.add_argument("--version", action="version", version=f"siftly {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
