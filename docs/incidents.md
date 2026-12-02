# Incident log

Each bug or revert that reached a commit: what happened, the fix, and which layer should have caught it.

## 2026-12-01 · `No module named 'tracker'` (hidden .pth file)

- **What happened:** `uv run pytest` and `uv run siftly` failed with `ModuleNotFoundError: No module named 'tracker'`. Seen three times on the same day, each time a few minutes after uv reinstalled the project into `.venv`.
- **Cause:** the repo lives in `~/Documents`, which iCloud "Desktop & Documents" syncs. iCloud sets the macOS `hidden` flag on dot-named items and everything inside them (`.venv`, `.git`, `.gitignore`, `.gitkeep`). CPython 3.12.16 skips hidden `.pth` files, so the editable install's `siftly_price_tracker.pth`, which puts the repo root on `sys.path`, was ignored.
- **Commit that caused it:** none; environment only. Commit 21cf33d (docs only) was made while tests were failing, because the verify output was piped through `tail`, which hid pytest's exit code.
- **Fix:** the venv now lives in `.venv.nosync/` (iCloud skips `*.nosync` names), with `.venv` as a symlink to it; the setup step is in CLAUDE.md. Tests also set `pythonpath = ["."]` in `pyproject.toml`, so they don't depend on the `.pth` at all.
- **Layer that should have caught it:** the verify command. CLAUDE.md now says never to pipe it through `tail`/`head`.
- **Open:** `.git` is still synced and hidden by iCloud. That doesn't break git, but iCloud syncing a live `.git` can corrupt it. The durable fix is to move the repo out of `~/Documents` (e.g. to `~/code/`).
