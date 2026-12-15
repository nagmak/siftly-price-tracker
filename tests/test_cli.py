import importlib
from contextlib import nullcontext
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from typing import Any

import pytest

import tracker
from tests.conftest import item_data
from tracker.cli import main
from tracker.config import ConfigError
from tracker.models import Item
from tracker.run import RunReport, StoreReport
from tracker.watchlist import EmptyWatchlistError, SyncResult


def test_version_flag_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"siftly {tracker.__version__}"


def test_version_falls_back_when_package_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_installed(_name: str) -> str:
        raise PackageNotFoundError

    monkeypatch.setattr("importlib.metadata.version", not_installed)
    try:
        assert importlib.reload(tracker).__version__ == "0.0.0+unknown"
    finally:
        monkeypatch.undo()
        importlib.reload(tracker)


# --- siftly watchlist sync -------------------------------------------------


def fail_if_called(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("should not be called")


def test_watchlist_sync_bad_config_never_touches_the_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def bad_watchlist() -> list:
        raise ConfigError("config/watchlist.yaml: item 1 (x): url: must be an https:// URL")

    monkeypatch.setattr("tracker.cli.load_watchlist", bad_watchlist)
    monkeypatch.setattr("tracker.cli.db.connect", fail_if_called)
    assert main(["watchlist", "sync"]) == 1
    assert "item 1 (x): url: must be an https" in capsys.readouterr().err


def test_watchlist_sync_without_database_url_explains(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("tracker.cli.load_watchlist", lambda: [])
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["watchlist", "sync"]) == 1
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_watchlist_sync_prints_summary(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    item = Item(**item_data(size="s"))
    monkeypatch.setattr("tracker.cli.load_watchlist", lambda: [item])
    monkeypatch.setattr("tracker.cli.db.connect", lambda: nullcontext("conn"))
    monkeypatch.setattr(
        "tracker.cli.sync_watchlist", lambda conn, items, allow_empty: SyncResult(added=items)
    )
    assert main(["watchlist", "sync"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "watchlist sync: 1 added, 0 updated, 0 reactivated, 0 unchanged, 0 deactivated",
        "  added: gymshark gymshark-light-hold-shorts-gs-black (size s)",
    ]


@pytest.mark.parametrize(("flag", "code"), [([], 1), (["--allow-empty"], 0)])
def test_watchlist_sync_empty_file_needs_allow_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flag: list, code: int
) -> None:
    def sync(conn: object, items: list, allow_empty: bool) -> SyncResult:
        if not allow_empty:
            raise EmptyWatchlistError("the watchlist is empty, so sync would deactivate all 2")
        return SyncResult()

    monkeypatch.setattr("tracker.cli.load_watchlist", lambda: [])
    monkeypatch.setattr("tracker.cli.db.connect", lambda: nullcontext("conn"))
    monkeypatch.setattr("tracker.cli.sync_watchlist", sync)
    assert main(["watchlist", "sync", *flag]) == code
    assert ("would deactivate all 2" in capsys.readouterr().err) == (code == 1)


# --- siftly run ----------------------------------------------------------------


class FakeConn:
    read_only = False

    def commit(self) -> None:
        pass


def fake_run_setup(
    monkeypatch: pytest.MonkeyPatch, items: list[Item], status: str = "succeeded"
) -> dict[str, Any]:
    """Patches the database, fetcher and run loop; returns what they were called with."""
    seen: dict[str, Any] = {"conn": FakeConn()}
    monkeypatch.setattr("tracker.cli.db.connect", lambda: nullcontext(seen["conn"]))
    monkeypatch.setattr("tracker.cli.db.list_active_items", lambda conn: items)
    monkeypatch.setattr("tracker.cli.db.rate_limited_stores", lambda conn, now: WAITING)
    monkeypatch.setattr(
        "tracker.cli.CurlFetcher.for_stores",
        lambda stores: seen.setdefault("domains", list(stores)),
    )

    def fake_run(items: list[Item], adapters: dict, recorder: object, waiting: dict) -> RunReport:
        seen.update(
            items=items,
            adapters=sorted(adapters),
            recorder=type(recorder).__name__,
            waiting=waiting,
        )
        report = RunReport({"gymshark": StoreReport(observed=len(items))})
        if status != "succeeded":
            report.stores["gymshark"].failures["Blocked"] = 1
        return report

    monkeypatch.setattr("tracker.cli.run", fake_run)
    return seen


WAITING = {"alphalete": datetime(2026, 12, 15, 12, 0, tzinfo=UTC)}
GS_ITEM = Item(**item_data(id=1, size="s"))
AL_ITEM = Item(
    **item_data(
        id=2,
        store="alphalete",
        handle="womens-sol-flow-bra-lt-khaki",
        url="https://alphaleteathletics.ca/products/womens-sol-flow-bra-lt-khaki",
    )
)


def test_run_records_through_the_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = fake_run_setup(monkeypatch, [GS_ITEM, AL_ITEM])
    assert main(["run"]) == 0
    assert seen["items"] == [GS_ITEM, AL_ITEM]
    assert seen["adapters"] == ["alphalete", "gymshark"]
    assert seen["recorder"] == "DbRecorder"
    assert seen["waiting"] == WAITING  # stores an earlier 429 asked us to leave alone
    assert seen["conn"].read_only is False
    assert capsys.readouterr().out.splitlines() == [
        "run succeeded: 2 observed",
        "  gymshark: 2 observed",
    ]


def test_run_dry_run_opens_a_read_only_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = fake_run_setup(monkeypatch, [GS_ITEM])
    assert main(["run", "--dry-run"]) == 0
    assert seen["recorder"] == "DryRunRecorder"
    assert seen["waiting"] == WAITING  # a dry run honours an earlier 429 too
    assert seen["conn"].read_only is True


def test_run_store_filters_items_and_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = fake_run_setup(monkeypatch, [GS_ITEM, AL_ITEM])
    assert main(["run", "--store", "alphalete"]) == 0
    assert seen["items"] == [AL_ITEM]
    assert seen["adapters"] == seen["domains"] == ["alphalete"]


def test_run_unknown_store_never_touches_the_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("tracker.cli.db.connect", fail_if_called)
    assert main(["run", "--store", "lululemon"]) == 1
    assert "unknown store 'lululemon'; config/stores.yaml has: gymshark, alphalete" in (
        capsys.readouterr().err
    )


@pytest.mark.parametrize(("status", "code"), [("partial", 0), ("failed", 1)])
def test_run_exit_code_is_1_only_for_a_failed_run(
    monkeypatch: pytest.MonkeyPatch, status: str, code: int
) -> None:
    fake_run_setup(monkeypatch, [GS_ITEM] if status == "partial" else [], status)
    assert main(["run"]) == code


def test_run_without_database_url_explains(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["run"]) == 1
    assert "DATABASE_URL is not set" in capsys.readouterr().err
