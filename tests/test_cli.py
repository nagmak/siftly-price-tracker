import importlib
from importlib.metadata import PackageNotFoundError

import pytest

import tracker
from tracker.cli import main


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
