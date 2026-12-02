import importlib
from importlib.metadata import PackageNotFoundError

import pytest

import tracker


def test_version_falls_back_when_package_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_installed(_name: str) -> str:
        raise PackageNotFoundError

    monkeypatch.setattr("importlib.metadata.version", not_installed)
    try:
        assert importlib.reload(tracker).__version__ == "0.0.0+unknown"
    finally:
        monkeypatch.undo()
        importlib.reload(tracker)
