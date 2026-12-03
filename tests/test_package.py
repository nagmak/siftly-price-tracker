"""The installable package is only `tracker/` (pyproject: module-name), so it may
import only the standard library, its declared runtime dependencies and itself.
Anything else (repo folders, dev-only tools) breaks an installed `siftly` while
tests in the repo still pass."""

import ast
import re
import sys
from importlib.metadata import packages_distributions, requires
from pathlib import Path

import pytest

TRACKER = Path(__file__).resolve().parent.parent / "tracker"


def runtime_import_names() -> set[str]:
    deps = {
        re.split(r"[\s\[<>=!~;]", req, maxsplit=1)[0].lower().replace("_", "-")
        for req in requires("siftly-price-tracker") or []
        if "extra ==" not in req
    }
    return {
        module
        for module, dists in packages_distributions().items()
        if any(dist.lower().replace("_", "-") in deps for dist in dists)
    }


ALLOWED = set(sys.stdlib_module_names) | runtime_import_names() | {"tracker"}


def imported_roots(source: Path) -> set[str]:
    roots = set()
    for node in ast.walk(ast.parse(source.read_text())):
        if isinstance(node, ast.Import):
            roots |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_runtime_dependencies_are_found() -> None:
    assert {"psycopg", "pydantic", "yaml"} <= ALLOWED


@pytest.mark.parametrize("source", sorted(TRACKER.rglob("*.py")), ids=lambda p: p.name)
def test_tracker_imports_only_stdlib_its_dependencies_and_itself(source: Path) -> None:
    assert imported_roots(source) - ALLOWED == set()
