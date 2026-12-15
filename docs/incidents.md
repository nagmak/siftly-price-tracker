# Incident log

Each bug or revert that reached a commit: what happened, the fix, and which layer should have caught it.

## 2026-12-01 · `No module named 'tracker'` (hidden .pth file)

- **What happened:** `uv run pytest` and `uv run siftly` failed with `ModuleNotFoundError: No module named 'tracker'`. Seen three times on the same day, each time a few minutes after uv reinstalled the project into `.venv`.
- **Cause:** the repo lives in `~/Documents`, which iCloud "Desktop & Documents" syncs. iCloud sets the macOS `hidden` flag on dot-named items and everything inside them (`.venv`, `.git`, `.gitignore`, `.gitkeep`). CPython 3.12.16 skips hidden `.pth` files, so the editable install's `siftly_price_tracker.pth`, which puts the repo root on `sys.path`, was ignored.
- **Commit that caused it:** none; environment only. Commit 21cf33d (docs only) was made while tests were failing, because the verify output was piped through `tail`, which hid pytest's exit code.
- **Fix:** the venv now lives in `.venv.nosync/` (iCloud skips `*.nosync` names), with `.venv` as a symlink to it; the setup step is in CLAUDE.md. Tests also set `pythonpath = ["."]` in `pyproject.toml`, so they don't depend on the `.pth` at all.
- **Layer that should have caught it:** the verify command. CLAUDE.md now says never to pipe it through `tail`/`head`.
- **Decision (2026-12-01): the repo stays in `~/Documents`.** Moving it out of iCloud (e.g. to `~/code/`) would fix this for good and was considered. The owner chose to keep the location, accepting the risks below.

### Known side effects of keeping the repo in iCloud

Why things look odd here, so nobody chases it again:

- **Dot-files show as hidden.** `ls -lO` shows the `hidden` flag on `.git`, `.gitignore`, `.claude/`, `.gitkeep`, caches and so on. That is iCloud, not git or uv, and it is harmless for everything except Python `.pth` files.
- **Any new virtualenv will break the same way** unless it sits in a `*.nosync` folder. Recreate it with the setup step in CLAUDE.md, never a plain `uv venv` / `.venv`.
- **`.git` is synced by iCloud.** iCloud syncing a live `.git` can corrupt it, especially across two Macs or with "Optimize Mac Storage" offloading files. Mitigation: push to GitHub often, so GitHub is the backup. If git reports a corrupt object or a missing ref, don't repair it in place: re-clone from GitHub, then copy over uncommitted work.
- **Odd duplicates** like `file 2.py` or `index 2` inside `.git` are iCloud sync conflicts. Treat them as a corruption warning (see above).

## 2026-12-14 · `tenant/user postgres.<ref> not found` (Supabase project paused)

- **What happened:** the first real `siftly run --dry-run` failed with `FATAL: (ENOTFOUND) tenant/user postgres.<ref> not found` from `aws-0-us-west-2.pooler.supabase.com`, which looks like a wrong host or user.
- **Cause:** the free-tier Supabase project had paused itself after about 7 days without database activity (last use: the watchlist sync, around 2026-12-04). A paused project disappears from the connection pooler. `supabase projects list` showed it as `INACTIVE`.
- **Commit that caused it:** none; hosting only. No data was lost.
- **Fix:** restore the project in the Supabase dashboard (a few minutes), then rerun. A project paused for more than 90 days can't be restored, only downloaded as a backup.
- **Layer that should have caught it:** none yet. Scheduled runs (F09, twice a day) will keep the project awake; until then, expect to restore it after a week-long break. Check with `supabase projects list` before suspecting `DATABASE_URL`. Proposed layer: when connecting fails with `tenant/user ... not found`, the CLI adds "the Supabase project may be paused; check `supabase projects list`".
- **Also found:** the restored database had no active items, so the run printed `run succeeded: 0 observed`. `siftly run` now adds a hint pointing at `config/watchlist.yaml` and `siftly watchlist sync`.
