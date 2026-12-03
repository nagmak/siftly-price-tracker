import importlib
from contextlib import nullcontext
from importlib.metadata import PackageNotFoundError

import pytest

import tracker
from tests.conftest import item_data
from tracker.cli import main
from tracker.config import ConfigError
from tracker.models import Item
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
