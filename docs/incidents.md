# Incident log

Each bug or revert that reached a commit: what happened, the fix, and which layer should have caught it.

## 2026-12-01 · `No module named 'tracker'` (hidden .pth file)

- **What happened:** `uv run pytest` and `uv run siftly` failed with `ModuleNotFoundError: No module named 'tracker'`. Seen twice on the same day (around 22:13 and 22:26), each time after uv reinstalled the project into `.venv`.
- **Cause:** something on the dev Mac sets the macOS `hidden` file flag on files in `.venv` after uv installs them (uv's cached copies are not hidden). CPython 3.12.16 skips hidden `.pth` files, so the editable install's `siftly_price_tracker.pth`, which puts the repo root on `sys.path`, was ignored. What sets the flag is still unknown.
- **Commit that caused it:** none; environment only. Commit 21cf33d (docs only) was made while tests were failing, because the verify output was piped through `tail`, which hid pytest's exit code.
- **Fix:** `chflags -R nohidden .venv`. Tests now set `pythonpath = ["."]` in `pyproject.toml`, so they no longer depend on the `.pth`. The `siftly` command still does, so it can still break until the cause is found.
- **Layer that should have caught it:** the verify command. CLAUDE.md now says never to pipe it through `tail`/`head`.
- **Open:** find what sets the hidden flag (suspects: backup, sync or cleanup apps).
