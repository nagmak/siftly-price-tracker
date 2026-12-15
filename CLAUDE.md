# Siftly price tracker

Personal price tracker for Gymshark and Alphalete that alerts only on real sales. Code does anything deterministic (fetch, parse, store); agents only make the judgment calls code can't.

- Big picture: [docs/SPEC.md](docs/SPEC.md). Per-feature specs: [docs/FEATURES.md](docs/FEATURES.md). These are the source of truth: when a change alters a decision, path or interface they describe, update them in the same commit.
- Build one feature at a time, in ID order. Stop when the feature's acceptance boxes are ticked; don't start the next one.
- Rules loaded alongside this file: [.claude/rules/security.md](.claude/rules/security.md) (always), [.claude/rules/adapters.md](.claude/rules/adapters.md) (adapter code and fixtures).

## Stack
- Python 3.12, managed by `uv` (never `pip install`; add deps with `uv add` / `uv add --dev`).
- Ruff (lint + format), pytest, pre-commit (Ruff + gitleaks).
- HTTP via the system `curl` program, only through `tracker/http.py` (a `Fetcher`; why curl: SPEC Decisions, Fetching). Adapter tests pass a fake `Fetcher`; `tests/test_http.py` uses a fake `curl` script. Never the network. Postgres via psycopg 3. Tests use the Supabase local stack (Docker + Supabase CLI, config in `supabase/`); the real data lives in a hosted Supabase project.
- Later features add: LangGraph, MCP, Langfuse, React + TypeScript (`web/`).

## Commands
```bash
uv sync                                          # install everything
uv run siftly --version                          # CLI entry point
uv run --env-file .env siftly watchlist sync     # copy config/watchlist.yaml into the real database
uv run --env-file .env siftly run [--dry-run] [--store NAME]   # fetch every active item (live stores: ask the owner first)
supabase start                                   # local Supabase for tests (Docker Desktop must be running)
supabase stop                                    # stop it when done (data is kept)
supabase migration new <name>                    # new schema change in supabase/migrations/ (High tier, add-only)
supabase migration up                            # apply pending migrations to Supabase local
supabase db reset                                # rebuild Supabase local from migrations (wipes LOCAL data only)
supabase db lint                                 # check the schema for errors
supabase db push --remote --dry-run              # preview migrations for the REAL project (no --remote = local)
supabase db push --remote                        # apply them to the real project: owner runs this, after the dry run
supabase migration list --remote                 # local vs real project, should match
uv run pytest                                    # tests (database tests skip if Supabase local is down)
uv run ruff check . && uv run ruff format --check .   # lint + format check
uv run pre-commit run --all-files                # commit-hook checks (its gitleaks step scans staged files only)
uv run pre-commit run gitleaks-dir --hook-stage manual   # secret scan of the whole working tree
uv run pre-commit install                        # once per clone
```

**Verify command** (run before saying a change is done, and show the output). Needs `supabase start` first; `SIFTLY_REQUIRE_DB=1` turns skipped database tests into failures:
```bash
uv run ruff check . && uv run ruff format --check . && SIFTLY_REQUIRE_DB=1 uv run pytest && uv run pre-commit run --all-files && uv run pre-commit run gitleaks-dir --hook-stage manual
```
Don't pipe it through `tail`/`head`: that hides a failing exit code.
CI (`.github/workflows/tests.yml`) runs the same checks on every PR, plus a clean-install check of the package; when the verify command changes, change the workflow in the same commit. `master` is protected: every change lands through a PR whose `verify` and `package` checks pass, so never push to `master` directly.

**First-time setup on this Mac:** the repo is in iCloud-synced `~/Documents`, and iCloud hides dot-folders, which breaks `.venv` (see [docs/incidents.md](docs/incidents.md)). Keep the venv in an iCloud-excluded folder: `mkdir .venv.nosync && ln -s .venv.nosync .venv && uv sync`. The repo stays in `~/Documents` by the owner's choice, so don't suggest moving it. The incident log lists the side effects to expect (hidden dot-files, `.git` sync risk) and what to do about them.

## Layout
- `tracker/`: the installable runtime package: CLI (`cli.py`), config loader, models, data access (`db.py`), watchlist sync, store fetching (`http.py`), store adapters (`adapters/`), the fetch run (`run.py`: loop plus a `Recorder` that owns the commits); later harness, guardrails, rules, notify. It never imports from outside `tracker/` (`tests/test_package.py` checks this).
- `price_history_mcp/`: the `price-history` MCP server (F10), a thin layer over `tracker/db.py`. Never name a folder or module `mcp`: it would shadow the official `mcp` SDK.
- `evals/`: golden dataset, judges, fixtures (saved store responses), eval runner.
- `tests/`: pytest. `tests/conftest.py` holds the shared sample data (`item_data`, `observation_data`) and the `db_conn` fixture: a fresh `siftly_test` database per session, each test rolled back.
- `supabase/`: Supabase local config (`config.jsonc`). Realtime, storage, edge functions, analytics and seeding are switched off; Siftly doesn't use them.
- `config/`: `stores.yaml` and `watchlist.example.yaml`. The real `watchlist.yaml` is gitignored. `siftly` reads `./config` from the folder it runs in (run it from the repo root), or `$SIFTLY_CONFIG_DIR`.

## Conventions
- Type hints on all public functions. Prices are integer cents (`tracker.models.Cents`), never floats, always with an explicit currency.
- Watchlist variant fields (size, colour) are stored as trimmed, casefolded text (`S` -> `s`), so the `items` unique key treats them case-insensitively. Match store variants against them case-insensitively too.
- One branch per feature step, named `<step-id>-<what-it-does>` in lowercase kebab-case, e.g. `f02a-pydantic-data-models`, `f02c-initial-schema-and-db-access`. Check the current branch before every commit and push.
- Every new behaviour gets a test. Network and secrets rules for tests are in `security.md`.
- Keep diffs small; remove anything the task didn't need before committing.
- Commit as you go, at most 10 files per commit. Split bigger work into commits that each leave the project working; more than 10 needs the owner's explicit approval first.
- The env-var template is `example.env` (not `.env.example`): `.claude/settings.json` denies every `.env` and `.env.*` file, and git ignores them.
- The `.env` deny rules also block any Bash command that merely mentions `.env`. If a commit message mentions it, write the message to a file and use `git commit -F <file>`.
- Commit messages state **Intent**, **How tested**, **Risk tier** (Low/Medium/High), and **How to revert**.
- PR descriptions follow [.github/pull_request_template.md](.github/pull_request_template.md): Description, Key Changes, Examples (optional), Acceptance Criteria (all ticked), and a one-line Tested · Risk tier · Revert footer. Be brief: a reader should get the change in under a minute.
- High risk tier (the single list; keep it here): `.pre-commit-config.yaml`, `.gitleaks.toml`, `.claude/settings.json`, `.claude/rules/security.md`, `.gitignore`, `.github/`, `supabase/migrations/`, `config/stores.yaml` (the fetch allowlist), MCP/dashboard auth code, installers or auto-updaters, release scripts, and this line itself, plus any change to secrets handling, auth, or data migrations/deletion.
- When a change breaks a convention here or makes this file stale, update it in the same commit.

## Non-goals (for now)
Scraping Lululemon or Sephora directly, auto-buying, multiple users, a mobile app, RAG.
