"""THROWAWAY: proves branch protection blocks a PR whose tests fail. Never merge."""


def test_deliberately_fails() -> None:
    assert 1 + 1 == 3, "deliberate failure: this PR must show 'Merging is blocked'"
