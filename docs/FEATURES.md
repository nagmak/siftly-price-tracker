# Siftly — Feature Specs

> Source of truth for feature specs; update it here when a spec changes. Build Siftly one feature at a time: each section below is a self-contained spec you can hand to Claude Code. The big picture stays in `docs/SPEC.md` (Siftly — Structure and Requirements).

## How to use

Build features in ID order; each one leaves the project working and tested. A feature is about 1–3 sessions.

Every spec has the same parts:

- **Goal:** what exists when it's done, in one sentence.
- **Depends on / Week / Size:** what must be finished first, where it sits in the 9-week plan, and roughly how many sessions it takes.
- **Scope** and **Out of scope:** what to build, and what to leave for a later feature.
- **Interfaces:** the functions, commands or tables other features will rely on.
- **Acceptance criteria:** a checklist; the feature is done when every box is ticked.
- **Prompt for Claude Code:** a starting prompt to paste in.

### Steps: one small PR each

Every feature from F02 on is split into **Steps**. Build one step per session or PR, in order.

- **One PR per step, at most 10 changed files.** Count everything: `pyproject.toml` and `uv.lock` (2 files whenever a dependency is added), docs updates, fixtures and tests. If a step won't fit, split it again before starting. Going over 10 needs the owner's explicit OK for that PR (e.g. generated scaffolding).
- **[setup] steps are done by hand outside the repo** (accounts, keys, installs, dashboards). Claude gives click-by-click instructions and waits; they produce no PR, or at most a docs/`example.env` update.
- **[checkpoint] steps wait on time or real data** (e.g. 3 days of scheduled runs). Don't start the next step until they pass.
- **Fixture captures are their own PR.** Saved store responses are large and unreadable; review them only for cookies, tokens and personal data.
- **(High)** marks steps that are High risk tier (schema/migrations, auth, CI, deploys, secrets). They get `/security-review`, a fresh-context review and a tested revert plan.
- A feature's acceptance boxes are ticked when its last step lands.

To build a feature, paste its prompt into Claude Code. Start a fresh session per feature so the context stays focused.

F01–F10 are fully specified. F11 onward are shorter on purpose: they depend on what you learn building the MVP, so flesh each one out (with Claude's help) when you reach it.

## Feature index

| ID | Feature | Week | Depends on | Size |
| --- | --- | --- | --- | --- |
| F01 | Project scaffold and tooling | 1 | — | 1 session |
| F02 | Data model and Supabase schema | 1 | F01 | 1–2 sessions |
| F03 | Store and watchlist config | 1 | F01 | 1 session |
| F04 | Shopify adapter (Alphalete) | 1 | F02, F03 | 1–2 sessions |
| F05 | Gymshark adapter | 1–2 | F02, F03 | 1–2 sessions |
| F06 | Fetch run and observation recording | 2 | F04, F05 | 1–2 sessions |
| F07 | Drop rules and alert candidates | 2 | F06 | 1–2 sessions |
| F08 | Email alerts with duplicate guard | 2 | F07 | 1 session |
| F09 | Scheduled runs on GitHub Actions | 2 | F08 | 1 session |
| F10 | price-history MCP server | 3 | F02, F08 | 2–3 sessions |
| F11 | LangGraph run graph and state | 4 | F06, F10 | 2–3 sessions |
| F12 | Sale analyst node | 4–5 | F11 | 2 sessions |
| F13 | Verifier node | 5 | F12 | 2 sessions |
| F14 | Langfuse tracing | 6 | F11 | 1 session |
| F15 | Guardrails: untrusted input and schemas | 6 | F12, F13 | 1–2 sessions |
| F16 | Approval queue (backend) | 6 | F13 | 1 session |
| F17 | Golden dataset, eval runner and LLM judge | 7 | F12, F13 | 2–3 sessions |
| F18 | CI eval gate | 7 | F17 | 1 session |
| F19 | Remote MCP with OAuth | 8 | F10 | 2 sessions |
| F20 | Dashboard foundation and sign-in | 8 | F02 | 1–2 sessions |
| F21 | Price charts, alert history and item editing | 9 | F10, F20 | 1–2 sessions |
| F22 | Approval queue and eval results UI | 9 | F16, F18, F20 | 1–2 sessions |
| F23 | Showcase: README, failure modes, blog post | 9 | All | 1–2 sessions |

## F01 · Project scaffold and tooling

**Goal:** an empty but fully wired `siftly-price-tracker` repo where tests, linting and secret scanning all run with one command.

**Depends on:** nothing · **Week:** 1 · **Size:** 1 session

**Scope**

- Python 3.12 project managed by `uv`, with the `tracker/`, `price_history_mcp/`, `evals/`, `tests/` and `config/` folders from the overview.
- Ruff for lint and format, pytest for tests, pre-commit running Ruff and gitleaks.
- `.gitignore` covering `.env`, `CLAUDE.local.md`, `.claude/settings.local.json`, `config/watchlist.yaml`, `data/` and `.venv/`.
- `CLAUDE.md` (under 200 lines), `.claude/settings.json` with safe commands pre-approved and `.env` reads denied, and the `security.md` and `adapters.md` rules in `.claude/rules/`.
- `docs/SPEC.md` and `docs/FEATURES.md` committed.
- A `siftly` command-line entry point that prints its version.

**Out of scope:** any store, database or agent code; hooks beyond pre-commit; GitHub Actions (F09).

**Interfaces**

```
uv run siftly --version
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

**Acceptance criteria**

- [x] `uv sync` installs everything from a fresh clone
- [x] `uv run siftly --version` prints a version
- [x] `uv run pytest` passes (one smoke test)
- [x] pre-commit blocks a commit containing a fake API key
- [x] `CLAUDE.md` lists the commands and conventions; `security.md` rule exists
- [x] Repo pushed to GitHub as `siftly-price-tracker`

**Prompt for Claude Code**

```
Read docs/SPEC.md (Repo structure) and docs/FEATURES.md (F01). Build F01 only:
scaffold the uv project, Ruff, pytest, pre-commit with gitleaks, .gitignore,
CLAUDE.md, .claude/settings.json and .claude/rules/security.md, and a `siftly`
CLI that prints its version. Stop when every F01 acceptance box is ticked.
```

## F02 · Data model and Supabase schema

**Goal:** a Supabase Postgres database with Siftly's tables, plus typed Python models and a small data-access layer the rest of the code uses.

**Depends on:** F01 · **Week:** 1 · **Size:** 1–2 sessions

**Scope**

- The initial migration in `supabase/migrations/` creating `items`, `observations`, `alerts`, `runs` and `approvals` (columns as in the overview's data model). `run_checkpoints` waits for F11.
- The schema lives only in Supabase CLI migrations: timestamped SQL files in `supabase/migrations/` (create with `supabase migration new <name>`), applied with `supabase migration up` locally and `supabase db push --remote` to the real project (without `--remote`, the CLI targets Supabase local); Supabase records them in `supabase_migrations.schema_migrations`. Every later feature that changes the schema adds a new file. Row-level security is on for every table (Supabase exposes `public` through its API); F20 adds policies. The live database holds price history that can't be recreated, so migrations only add, never drop or rewrite data, and each is High risk tier.
- Prices as integer cents, timestamps in UTC, `observations` append-only (no update or delete in code).
- Pydantic models in `tracker/models.py`: `Item`, `Observation`, `Alert`, `Run`.
- `tracker/db.py` with plain functions for inserts and reads; connection string from the `DATABASE_URL` environment variable, kept in `.env` and loaded with `uv run --env-file .env ...` (no dotenv library). Callers commit per item or step, never once per run, so one failure can't lose a whole run (F06, F11).
- Supabase local (Docker) for tests, so tests never touch real data (decision in SPEC).
- `example.env` (committed) lists every variable by name, with no values.

**Out of scope:** the MCP server itself (F10), dashboard auth and RLS policies (F20), any migration tooling beyond the Supabase CLI.

**Steps**

1. **[setup]** Choose the test database. Done: Supabase local (Docker Desktop + Supabase CLI).
2. **F02a** Pydantic models in `tracker/models.py` and their tests. No database yet.
3. **F02b** Local test database: start/stop command, pytest fixture that gives each test a clean schema, `example.env`, CLAUDE.md commands.
4. **F02c (High)** The initial Supabase migration (tables, append-only trigger on `observations`, RLS on), `db.py` functions, and tests against the test database.
5. **[setup]** Create the Supabase account and project, link it (`supabase link --project-ref <ref>`), preview with `supabase db push --remote --dry-run`, then apply with `supabase db push --remote`. Put the **Session pooler** URI (IPv4; GitHub Actions has no IPv6) in `.env` as `DATABASE_URL`, with the password inserted without the `[ ]` brackets and using only letters and numbers (or URL-encoded), and confirm a read works.

**Interfaces**

```python
# Each takes an open connection and never commits; the caller owns the transaction.
def connect(url: str | None = None) -> Connection  # DATABASE_URL by default
def upsert_item(conn, item: Item) -> int
def list_active_items(conn) -> list[Item]
def list_items(conn) -> list[Item]  # active and inactive (F03b)
def deactivate_items(conn, item_ids: list[int]) -> int  # never deletes (F03b)
def record_observation(conn, obs: Observation) -> int
def get_price_history(conn, item_id: int, days: int) -> list[Observation]
def start_run(conn) -> int
def finish_run(conn, run_id: int, status: str, error: str | None = None) -> None
```

**Acceptance criteria**

- [x] Supabase project created; migrations applied with `supabase db push --remote`
- [x] `supabase migration list --remote` shows local and remote in sync
- [x] `DATABASE_URL` read from the environment (loaded from `.env` by `uv run --env-file`), never hard-coded
- [x] Models reject a float price and a missing currency
- [x] Tests cover insert and read for each function against the test database
- [x] `observations` has no update or delete path in code
- [x] Security Advisor: no errors or warnings. Its five "RLS enabled, no policy" INFO notes are expected: the API is locked until F20 adds policies.

**Prompt for Claude Code**

```
Read docs/SPEC.md (Data model) and docs/FEATURES.md (F02). Build the next
unfinished F02 step only, at most 10 files. For [setup] steps, give me
click-by-click instructions and wait. Tests use Supabase local (SPEC Decisions).
```

## F03 · Store and watchlist config

**Goal:** two YAML files define which stores Siftly may contact and which items you watch, validated on load and synced into the `items` table.

**Depends on:** F01 (F02 for the sync step) · **Week:** 1 · **Size:** 1 session

**Scope**

- `config/stores.yaml`: per store, the adapter name, allowed domain, currency and politeness delay. Starts with `gymshark` (ca.gymshark.com, CAD) and `alphalete` (alphaleteathletics.ca, CAD).
- `config/watchlist.yaml` (gitignored) plus a committed `watchlist.example.yaml`: per item, store, product URL, optional variant (size, colour) and optional target price.
- Loader with validation: unknown store, a URL outside the store's allowed domain, or a bad target price fails with a clear message.
- `siftly watchlist sync` upserts the list into `items`; items removed from the file become inactive, never deleted. An empty file is refused while items are active, unless run with `--allow-empty`.

**Out of scope:** adding items from the dashboard (F21), new-domain approvals (F16).

**Steps**

1. **F03a** `stores.yaml`, `watchlist.example.yaml`, the validating loader in `tracker/config.py`, and tests for valid files and each validation error.
2. **F03b** `siftly watchlist sync`: upsert into `items`, mark removed items inactive, idempotency test.

**Interfaces**

```yaml
# watchlist.example.yaml
- store: gymshark
  url: https://ca.gymshark.com/products/gymshark-light-hold-shorts-gs-black
  size: S
  target_price: 20.00
```

```
uv run siftly watchlist sync [--allow-empty]
```

**Acceptance criteria**

- [x] Both stores configured; example watchlist committed, real one gitignored
- [x] Validation errors name the file, the item and the problem
- [x] Sync is idempotent: running it twice changes nothing
- [x] Removing an item marks it inactive, history kept
- [x] Tests cover valid files, each validation error, and sync

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F03). Build F03 only: stores.yaml, watchlist.example.yaml,
a validating loader in tracker/config.py, and `siftly watchlist sync` using the
F02 data-access functions. Target prices are converted to integer cents.
```

## F04 · Shopify adapter (Alphalete)

**Goal:** given an Alphalete product URL and variant, return a clean `Observation` with price, compare-at price, currency and stock.

**Depends on:** F02, F03 · **Week:** 1 · **Size:** 1–2 sessions

**Scope**

- `tracker/adapters/base.py`: the `StoreAdapter` interface every store implements.
- `tracker/http.py` (F04d): all fetching goes through a `Fetcher`, backed by the system `curl` program (why: SPEC Decisions, Fetching). It enforces the domain allowlist, the per-domain delay plus jitter, retries, and stops a store after a 429 (`RateLimited`).
- `tracker/adapters/shopify.py`: one request per item to `/products/<handle>.json` (built from the store's domain and the handle, never `item.url`), with decimal prices, compare-at prices, option names and tags. Pick the variant matching the watched size and colour (case-insensitive; `color` or `colour`). Currency comes from `stores.yaml`; a different `price_currency` is a `ParseError`.
- Stock comes from `inventory-instock:<size>` tags (a size not tagged is sold out). With no such tags, or options beyond Size, the price is recorded with `in_stock = None` (unknown) and a warning; never a second request. A test checks the tags agree with `.js`'s `available` for every size in the saved fixtures.
- `compare_at_cents` is set only when the compare-at price is above the price (Alphalete repeats the price as compare-at when nothing is on sale), so it means "shown as a sale".
- Errors are typed (all subclass `AdapterError`): `NotFound` (404, 410, or any redirect: redirects aren't followed, so a request can't leave the allowlisted domain), `Blocked` (403), `RateLimited` (429, a `Blocked` carrying Retry-After), `Unavailable` (5xx, timeout, connection error: the only one retried), `VariantMissing`, `ParseError` (price unreadable, wrong shape, not JSON, or over the 5 MB body cap). Bad or non-allowlisted URLs raise a plain, non-retryable `AdapterError`; error messages never include text the store sent.
- Save responses to `evals/fixtures/alphalete/`: on sale, full price, and a sold-out variant. Captured 2026-12-02 with no sale running: one real product (`.json` full price; `.js` with sold-out sizes) plus a labelled synthetic on-sale `.json` copy (price fields only). Replace it with a real capture at the next sale.

**Out of scope:** other Shopify stores (config only, later). 429s never count toward store health (F06b).

**Steps**

1. **F04a** `StoreAdapter` protocol in `base.py`, the typed errors, and a first HTTP client (httpx; replaced by `tracker/http.py` in F04d).
2. **F04b** Capture fixtures: Alphalete `.json` and `.js` responses in `evals/fixtures/alphalete/`, with a README noting the URL and date each came from. Review only for cookies, tokens and personal data. Done 2026-12-02 (on-sale `.json` synthetic until a real sale).
3. **F04c** `ShopifyAdapter` and its tests against the fixtures.
4. **F04d** `tracker/http.py`: the curl-based `Fetcher` (honest headers, allowlist, delay + jitter, retries, `RateLimited`, a log line per request); `ShopifyAdapter` reads `.json` with stock from tags; `in_stock` nullable (High: migration); httpx removed; Alphalete `delay_seconds: 15` (High).
5. **[setup]** One manual live check against a real watched item, through the fetcher with retries off (one request, owner's OK first). Python clients (httpx, urllib) kept getting 429 on 2026-12-02 and 12-03 while curl from the same machine got 200, which led to F04d (SPEC Decisions, Fetching). Done 2026-12-03: one request through the curl `Fetcher` got 200 in 0.28 s; size S read as 60.00 CAD, no compare-at, in stock (`inventory-instock:s` tag), matching the website.

**Interfaces**

```python
class StoreAdapter(Protocol):
    store: str
    def fetch(self, item: Item) -> Observation: ...

class Fetcher(Protocol):                          # tracker/http.py; tests pass a fake
    def get(self, url: str, accept: str = "application/json") -> Fetched: ...  # or AdapterError

class CurlFetcher:                                # one per run
    @classmethod
    def for_stores(cls, stores: Mapping[str, Store]) -> CurlFetcher

@dataclass
class ShopifyAdapter:                 # satisfies StoreAdapter
    config: Store                     # from stores.yaml: name, domain, currency
    fetcher: Fetcher
    now: Callable[[], datetime]       # defaults to the current UTC time
```

**Acceptance criteria**

- [x] Returns correct cents, compare-at and currency for the full-price, sold-out and on-sale fixtures (on-sale is synthetic until a real sale is captured)
- [x] Picks the right variant by size and colour; clear error when it doesn't exist
- [x] Each typed error has a test
- [x] No test makes a live network call
- [x] One manual live check against a real watched item matches the website

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F04) and .claude/rules/adapters.md. Build F04 only: the
StoreAdapter protocol and a ShopifyAdapter for Alphalete using /products/<handle>.json.
I'll save fixtures to evals/fixtures/alphalete/ first; write tests against them,
with no live calls.
```

## F05 · Gymshark adapter

**Goal:** given a ca.gymshark.com product URL and size, return an `Observation` read from the page's `__NEXT_DATA__`, with ld+json as the fallback.

**Depends on:** F02, F03 (reuses the F04 interface) · **Week:** 1–2 · **Size:** 1–2 sessions

**Scope**

- `tracker/adapters/gymshark.py` implementing `StoreAdapter`.
- Fetch the HTML product page (`accept="text/html"`); Gymshark's `.json` feed returns 403, so don't use it.
- Find the product in `__NEXT_DATA__` by its handle, not the first `price` in the page (the page also holds recommended products). Read the product-level `price` and `compareAtPrice` (`productData.product`), the watched size's `inStock` from `availableSizes`, and the currency from the product's own entry in `productData.variants` (Gymshark's "variants" are other colours, each with its own handle); never the per-size `price`, which is truncated. The JSON paths are in the module docstring.
- If `__NEXT_DATA__` is missing or its shape changed, fall back and log a warning: the price from the `twitter:data1` meta tag (used only when `twitter:label1` is `Price`; whole dollars drop the cents, so accept `$15.20`, `$72` and `$1,234.00`; F05c tests `$72` by removing `__NEXT_DATA__` from the Vital fixture in the test), currency and the watched size's availability from ld+json (`ProductGroup` → `hasVariant` → `offers`). Never ld+json's `price`: it's a whole number (15 for 15.20). The fallback has no compare-at price, so `compare_at_cents` is `None`. A missing or unreadable meta price is a `ParseError`; a currency other than `stores.yaml`'s is a `ParseError` too.
- Save 3 product pages to `evals/fixtures/gymshark/`, including the Light Hold Shorts page (sale: 15.20, was 38.00). Capture them with the same honest User-Agent as `tracker/http.py`, never a browser one.
- Fetches go through `tracker/http.py` (F04d), which sends the honest `User-Agent: price-checker/0.1 (personal use)`. On 2026-12-04 ca.gymshark.com answered it with 200 for `robots.txt` and three product pages (F05a capture, owner's OK). If it's ever refused, don't switch to a browser User-Agent; raise it with the owner.

**Out of scope:** CloudFront 403 handling beyond raising `Blocked` (F09 decides where Gymshark runs).

**Steps**

1. **F05a** Capture fixtures: 3 product pages (including Light Hold Shorts and one with recommended products), plus a copy with `__NEXT_DATA__` removed. Review only for cookies, tokens and personal data. Done 2026-12-04: every page has recommended products; customer reviews and an analytics key removed (`evals/fixtures/gymshark/README.md`). Found: per-size and ld+json prices are whole numbers (15 for 15.20), so read `product.price`.
2. **F05b** `GymsharkAdapter` reading `__NEXT_DATA__`, matched by handle and size, with tests. Done 2026-12-04: a page without `__NEXT_DATA__` is a `ParseError` until F05c; a missing currency is a `ParseError` (stricter than Shopify) so F05c can fall back.
3. **F05c** The fallback (meta-tag price, ld+json currency and stock) with its warning, and the fallback test. Done 2026-12-06: only an unreachable product falls back (no `__NEXT_DATA__`, or `props`/`pageProps`/`productData`/`product` absent or null). Anything missing or wrong while `product` is there (bad price, missing `compareAtPrice` key, another handle, no `variants` or currency, another currency, renamed size key) stays a `ParseError`, because the fallback has no compare-at and would read a sale as "no sale"; this replaces F05b's plan to fall back on a missing currency. The fallback also checks the ld+json `url` is the watched handle; unrecognised ld+json availability is `in_stock = None`.
4. **[setup]** One manual live check. Done 2026-12-06: one request (honest User-Agent, 200) for Light Hold Shorts; `__NEXT_DATA__` and the fallback both read $15.20 CAD (compare-at $38.00 / none), S and M in stock; the owner confirmed it matches the website.

**Interfaces:** `GymsharkAdapter(StoreAdapter)`, same `fetch(item) -> Observation`.

**Acceptance criteria**

- [x] Light Hold Shorts fixture returns 1520 cents, compare-at 3800, CAD
- [x] Picks the watched size, not the first variant
- [x] Ignores prices belonging to recommended products (test with a fixture that has them)
- [x] Falls back when `__NEXT_DATA__` is removed from a fixture copy: Light Hold Shorts reads 1520 cents (meta tag), no compare-at, CAD, stock from ld+json
- [x] One manual live check matches the website

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F05). Build F05 only: GymsharkAdapter reading __NEXT_DATA__
from ca.gymshark.com product pages, matched by product handle and size, with an
ld+json fallback. Tests use fixtures in evals/fixtures/gymshark/, including one
with __NEXT_DATA__ removed to exercise the fallback.
```

## F06 · Fetch run and observation recording

**Goal:** you run `siftly run`, and it reads every watched item once, saves each price, and records how the run went, so later features (F07 onward) have a price history to judge sales against. One store failing never stops the others.

**Depends on:** F04, F05 · **Week:** 2 · **Size:** 1–2 sessions

**Steps**

1. **F06a** Done ([#26](https://github.com/nagmak/siftly-price-tracker/pull/26), [#27](https://github.com/nagmak/siftly-price-tracker/pull/27)): `siftly run [--dry-run] [--store NAME]` fetches each active item, saves each price as it's read, and closes the run as `succeeded`, `partial` or `failed`.
2. **F06b (High)** Done ([#28](https://github.com/nagmak/siftly-price-tracker/pull/28)): a `store_health` table remembers, across runs, which stores keep failing and how long a store's 429 asked us to wait. Its migration must be pushed (`supabase db push --remote`) before any run of this code, or the run fails on the missing table; pushed 2026-12-16.
3. **F06c** Done ([#30](https://github.com/nagmak/siftly-price-tracker/pull/30)): `ShopifyFeedAdapter` reads a Shopify store's watched items from its store-wide product feed, one request per 250 products instead of one per item, so Alphalete (which returns 429 after a handful of requests) is asked far less often. Stock comes from each variant's `available` flag; prices are read exactly as the per-item adapter reads them, and an item the feed doesn't list falls back to one per-item `.json` request.

**Decisions**

- Stores take turns within a run, so one store's required delay overlaps another store's requests instead of adding to them.
- Each price is saved as soon as it's read, so a crash keeps what was already read; an unexpected error then closes the run as `failed`.
- `runs.error` holds a per-store summary of error class names and counts, never text a store sent (security.md).
- A run is `succeeded` when no store failed or hit a 429, `failed` only when it read nothing and something failed, and `partial` otherwise, so 429s alone never make it `failed`. The exit code is 1 only for `failed`, so a scheduled run doesn't report failure on a rate limit.
- `--dry-run` opens the database read-only, so it can't write even by mistake.
- `--store NAME` runs one store, because F09 may have to run Gymshark on your machine while Alphalete runs in CI.
- A store fails a run only when it read nothing and the store returned an error or a page we couldn't read (Blocked, Unavailable, ParseError). A missing product or size is a watchlist problem, so it neither counts nor resets. A 429 neither counts nor resets. Any saved price resets the count. (Owner, 2026-12-14.)
- Three failed runs in a row mark a store unhealthy, which only logs a warning: the store keeps being fetched, because otherwise we can't see it recover. Skipping unhealthy stores is the F11 planner's job. (Owner, 2026-12-14.)
- A 429's Retry-After makes later runs, dry runs included, skip that store without a request until it passes, capped at 24 h, because runs happen twice a day and a store shouldn't be able to switch itself off for longer. (Owner, 2026-12-14.)
- Each real run first closes any run still `running` after 6 hours as `failed`, because a killed process never closes its own run. 6 hours leaves room for a slow run on another machine. (Owner, 2026-12-14.)
- F06a stays one request per item; the store-wide feed is F06c, so the run loop didn't wait on it.
- The feed is read lazily inside the adapter: only as many pages as the watched items need, kept for the rest of the run. `run.py` and the adapter interface didn't change, so per-item error counting and the 429 skip work as before.
- A failed feed page (unreadable, 403, 5xx after retries, 429) gives every later item of that store the same error without a new request, so a broken feed costs one request and counts as one failed run. Items from pages read before the error are still recorded. (Owner, 2026-12-22.)
- A missing feed (404 or redirect) counts as a store error (`ParseError`), not a missing product, so store health notices it.
- Paging stops at 8 pages (2,000 products), because each page waits out the store's delay and an item missing from the feed would otherwise read every page first.
- An observation read from the feed has the feed page as its `source_url`, because that is what was read.

**Findings**

- 2026-12-14, one live request to Alphalete's `/products.json` (robots.txt allows it; a try on 2026-12-06 got 429): 250 products per page, at least 2 pages, with `price`, `compare_at_price` and a per-variant `available` flag. That flag is real stock, better than the `inventory-instock` tags the per-item adapter reads. The feed costs one request per 250 products, so it beats per-item reads once more items are watched than the store has pages.
- 2026-12-14, first live dry run: 2 items read correctly (Gymshark 15.20 was 38.00; Alphalete 60.00, sold out in M).
- 2026-12-22, one live request for the fixture: page 1 is 1.7 MB (the fetcher's cap is 5 MB), all 250 products have only a Size option, and every variant's `available` is a real true/false. For the watched bra, prices and `available` match both the stock tags and the 2026-12-02 `.js`.
- Known gap: the 429 wait is measured from the end of the run, not from when the 429 arrived, so a store can be skipped a few minutes longer than it asked.

**Out of scope:** deciding whether a change matters (F07), parallel execution (F11).

**Interfaces**

```
uv run siftly run [--dry-run] [--store gymshark]
```

**Acceptance criteria**

- [x] A full run records one observation per active item
- [x] A fake domain in the watchlist is refused without a network call (covered since F04d: `tests/test_config.py`, `tests/test_http.py`)
- [x] Retry and no-retry cases tested with mocked responses (covered since F04d: `tests/test_http.py`)
- [x] A failing store is recorded in `runs` while others still succeed
- [x] Per-domain delay verified in a test, time mocked (covered since F04d: `tests/test_http.py`)
- [x] F06c: with fixtures, a run over two Alphalete items makes one feed request and records the same prices as the per-item adapter (`tests/test_shopify_feed.py`, `tests/test_run.py`)

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F06). Build F06c only: a Shopify batch read from
/products.json for all of a store's watched items, stock from each variant's
`available` flag, per-item .json as the fallback. Tests use saved fixtures and
a fake Fetcher, never the network.
```

## F07 · Drop rules and alert candidates

**Goal:** after each run, plain code compares each new price with that item's history and records an alert candidate for a real change (a drop, your target reached, or a restock), with the numbers an alert needs. F08 emails them.

**Depends on:** F06 · **Week:** 2 · **Size:** 1–2 sessions

**Scope**

- `tracker/rules.py`: pure functions (no I/O), so they're easy to test and reuse in evals.
- Candidate types: `price_drop` (lower than the last observation), `target_hit` (at or below your target), `back_in_stock` (was sold out, now in stock).
- Never a candidate: no change, a price increase, or a compare-at price that equals the price (the Set Active case). Unknown stock (`in_stock = None`) never counts as in or out.
- Each candidate keeps the old price, % off, the 90-day low and the **typical price** (the 90-day median), so an alert shows the numbers it was raised with.
- **Not enough history:** a typical price needs at least 30 days of observations; until then it is "not enough history". That neither blocks nor approves an alert, it just leaves the claim unchecked and says so (F12 uses the same rule).
- MVP shortcut: candidates are treated as approved until the verifier exists (F13).

**Out of scope:** fake-sale judgment (F12), live re-checks (F13), "few sizes left" (F07d).

**Steps**

1. **F07a** Done ([#31](https://github.com/nagmak/siftly-price-tracker/pull/31)): pure rule functions in `tracker/rules.py` with table-driven tests (`tests/test_rules.py`).
2. **F07b (High)** Done ([#32](https://github.com/nagmak/siftly-price-tracker/pull/32)): add-only columns on `alerts`: `observation_id` (the reading that raised it, which must be of the same item), old price, % off, 90-day low and typical price; one alert of each type per reading. The owner pushes it (`supabase db push --remote`) before F07c runs anywhere.
3. **F07c** Call the rules at the end of `siftly run` and write candidates to `alerts` with the run ID; a dry run prints them. History must be read without the observation just recorded, or every item reads as "no change"; a test guards this.
4. **F07d** Few sizes left: flag a sale candidate when your size is one of at most 2 sizes in stock. Needs a count of in-stock sizes per observation (a migration and adapter change; the Shopify feed already lists every size's stock).

**Decisions**

- No tag-loss rules: the "tags gone means likely sold out" guess and the store-wide tag-loss check are dropped, because since F06c Alphalete stock comes from the feed's real `available` flag. An item the feed doesn't list still reads stock from tags and can record unknown; such an item never gives a restock candidate, which is safe but silent. (Owner, 2026-12-22.)
- Alert numbers are stored as columns, not recomputed when the email is sent, so they can't drift from what the rule saw and evals can use them. (Owner, 2026-12-22.)
- An alert points at the reading that raised it (`observation_id`) instead of copying a currency, so its prices carry a currency and every alert traces back to its reading. (Owner, 2026-12-23.)
- "Few sizes left" is its own step (F07d), because it needs a schema and adapter change of its own. (Owner, 2026-12-22.)
- `target_hit` fires when the price crosses the target (the previous observation was above it, or this is the item's first), not on every run below it, so an unchanged price is never a candidate.
- `back_in_stock` compares with the last observation whose stock was known, so sold out, then unknown, then in stock is a restock.
- One observation can give several candidates (a drop that also reaches the target gives `price_drop` and `target_hit`), because `alerts` holds one type per row.
- The old price is the last observation's. The 90-day low and typical price come from the observations before the new one, so a drop is compared with what came before it.
- The typical price is the lower middle of the 90-day prices (`median_low`), so it is always a price the store really charged, never a half cent.
- "30 days of observations" means the oldest observation in the 90-day window is at least 30 days before the new one.
- % off is `(old - new) / old`, rounded half up to one decimal place.
- `evaluate` refuses history that is out of order, from another item, not before the new observation, or in another currency, because each could make a plausible fake drop.

**Interfaces**

```python
def evaluate(item: Item, new: Observation, history: Sequence[Observation]) -> list[AlertCandidate]
```

**Acceptance criteria**

- [x] Table-driven tests cover each type and each "never" case
- [x] Unknown stock never makes or blocks a `back_in_stock` (sold out, unknown, in stock gives one)
- [x] % off and 90-day low are correct to the cent
- [ ] A run with no changes creates no candidates (the rule side is tested in F07a; the run side in F07c)
- [ ] Candidates are written to `alerts` with the run ID

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F07). Build one F07 step at a time, in order: pure rule
functions in tracker/rules.py with table-driven tests, then the alerts migration,
then the call at the end of `siftly run`.
```

## F08 · Email alerts with duplicate guard

**Goal:** approved alert candidates arrive in your inbox as one clear email, never twice for the same deal.

**Depends on:** F07 · **Week:** 2 · **Size:** 1 session

**Scope**

- `tracker/notify.py` sends through one provider, set by environment variables: an email API (such as Resend) or Gmail SMTP with an app password.
- One email per run that has alerts, not one per item. Subject leads with the best deal, e.g. "Light Hold Shorts: $15.20 (60% off)".
- Each item shows name, size, old and new price, % off, 90-day low and the product link. When there is enough history, lead with Siftly's typical price rather than the store's "was" price: "Typical price $38.00. Now $15.20 (60% below typical)."
- Duplicate guard: skip an alert when the same item at the same price was sent in the last 7 days; record `sent_at`.
- Plain-text and simple HTML versions.

**Out of scope:** the LLM-written alert text (F13 onward), weekly digest (later).

**Steps**

1. **[setup]** Choose the provider and get credentials. Resend needs an account and a verified sending domain (DNS records). Gmail needs 2-step verification and an app password. Put the values in `.env` and the names in `example.env`.
2. **F08a** Build the digest email (subject, plain text and HTML) from alerts, with no sending. Snapshot tests.
3. **F08b** The sender behind an interface, the 7-day duplicate guard using `alerts.sent_at`, and a fake sender for tests.
4. **[setup]** Send one real test email and check the numbers and links.

**Interfaces**

```python
def send_alerts(alerts: list[Alert]) -> SendResult
```

**Acceptance criteria**

- [ ] A test email arrives with correct numbers and working links
- [ ] Running the same alerts twice sends nothing the second time
- [ ] Credentials only in `.env` and GitHub Secrets
- [ ] Tests use a fake sender; no real email in CI

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F08). Build F08 only: tracker/notify.py with one email
provider behind an interface, a single digest email per run, and the 7-day
duplicate guard. Ask me which provider to use before writing the sender.
```

## F09 · Scheduled runs on GitHub Actions

**Goal:** Siftly runs twice a day on its own, and you know right away if a run fails or Gymshark blocks GitHub's servers.

**Depends on:** F08 · **Week:** 2 · **Size:** 1 session

**Scope**

- `.github/workflows/scheduled-run.yml`: cron twice a day, plus a manual "Run workflow" button. Installs with `uv` and runs `siftly run`, which reads active items from the database.
- Frequency stays twice a day even during big sale events (store rate limits, Actions minutes); sale windows make F12's checks stricter instead.
- CI never runs `siftly watchlist sync`, and the watchlist never goes into GitHub Secrets: sync is a manual command the owner runs locally, reading the owner's own file. (Locally, sync also refuses an empty file while items are active, unless given `--allow-empty`.)
- Secrets from GitHub Secrets: `DATABASE_URL`, email credentials.
- `.github/workflows/tests.yml`: on every pull request and push to `master`, the verify command's checks (lint, tests with `SIFTLY_REQUIRE_DB=1`, commit hooks, secret scan) against Supabase's local database (`supabase db start`; the migrations need its `anon`/`authenticated` roles, which a plain Postgres container lacks), plus a `package` job that installs the built package into a clean venv and runs `siftly --version`. Read-only token, actions pinned to commit SHAs.
- Gymshark access test: run the workflow 3–4 times over two days. If Gymshark returns 403 from Actions, use `--store` (from F06) to run Gymshark from your machine on a local schedule instead (launchd on macOS).
- A failed run emails you once.

**Out of scope:** the eval gate (F18).

**Steps**

1. **F09a (High)** `tests.yml`: the verify checks against `supabase db start`, plus the clean-install `package` job.
2. **[setup]** Branch protection on `master` requiring the `verify` and `package` checks. Done: ruleset `protect-master` (PR required, 0 approvals, `verify` and `package` must pass on an up-to-date branch, no force pushes or deletion, no bypass).
3. **[setup]** Add GitHub Secrets: `DATABASE_URL`, email credentials.
4. **F09b (High)** `scheduled-run.yml`: twice daily plus a manual trigger, and a failed run emails you once.
5. **[checkpoint]** Gymshark access test over two days. If it's blocked, **F09c**: a local launchd schedule for `siftly run --store gymshark`.
6. **[checkpoint]** 3 days of green scheduled runs, then 7 days of stored history and one real alert.

**Acceptance criteria**

- [ ] Scheduled runs succeed for 3 days in a row
- [ ] No secret appears in workflow logs
- [x] Tests workflow blocks a pull request with a failing test
- [ ] Gymshark access result recorded in the "Still open" list in `docs/SPEC.md`
- [ ] Phase 1 done: a real price change reached your inbox, and 7 days of history are stored

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F09). Build the next unfinished F09 step only, at most
10 files: tests.yml (verify checks on Supabase's local db), or scheduled-run.yml (twice daily
plus manual trigger) using GitHub Secrets for DATABASE_URL and email credentials.
scheduled-run.yml runs `siftly run` only: never `siftly watchlist sync`, and no
watchlist secret. For [setup] steps, give me click-by-click instructions.
```

## F10 · price-history MCP server

**Goal:** your own MCP server exposes Siftly's data as tools, usable by Claude Code now and by the agent harness from F11.

**Depends on:** F02 (F08 for `send_alert`) · **Week:** 3 · **Size:** 2–3 sessions

**Steps**

1. **[setup]** Read the MCP spec overview (about an hour) and install the MCP Inspector (`npx @modelcontextprotocol/inspector`).
2. **F10a** Server skeleton over stdio, the three read tools, the MCP-client test harness, and `.mcp.json`.
3. **F10b (High)** Write tools: `add_watch_item`, `record_observation`, `create_alert`, `mark_verified`; plus the `items.source` migration and the matching change to `siftly watchlist sync` (see Scope).
4. **F10c** `send_alert`, which wraps F08's sender and refuses unverified or unapproved alerts, with a test.
5. **[setup]** Check every tool in the MCP Inspector, and ask Claude Code the Light Hold Shorts question.

**Scope**

- Before coding: read the MCP spec's overview of hosts, clients and servers, tools and transports (about an hour).
- `price_history_mcp/server.py` built with the official Python MCP SDK, stdio transport for now.
- Read tools: `list_watchlist`, `get_price_history(item_id, days)`, `get_lowest_price(item_id, days)`.
- Write tools: `add_watch_item`, `record_observation`, `create_alert`, `mark_verified`, `send_alert`. `send_alert` refuses any alert that isn't verified or approved.
- `add_watch_item` is the first way to add items outside `watchlist.yaml`, so F10b adds `items.source` (migration: `text not null default 'file'`, `file` or `app`). Without it, the next sync would switch off items added here. Rules, which F21 reuses:
  - **The app always wins.** Any write from the app (`add_watch_item` now, the dashboard in F21) sets `source = 'app'`, including on a row the file created.
  - **Sync only manages `file` rows.** It never inserts over, updates, reactivates or deactivates an `app` row, and lists such rows as "skipped: managed in the app". So removing an item in the app sticks even if it's still in the file.
- Every tool has a clear description and typed inputs, and returns structured results with errors as messages, not stack traces.
- Registered in `.mcp.json` so Claude Code can query your real data while you build.

**Out of scope:** HTTP transport and OAuth (F19).

**Acceptance criteria**

- [ ] All tools work in the MCP Inspector
- [ ] In Claude Code, "what's the lowest price for my Light Hold Shorts in 30 days?" answers from real data
- [ ] `send_alert` on an unverified alert is refused, with a test
- [ ] Tests call each tool through an MCP client, not just the Python functions
- [ ] Tool descriptions reviewed: a model could pick the right tool from them alone
- [ ] An item added with `add_watch_item` survives `siftly watchlist sync`, and an `app` row the file also lists is left alone

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F10). Build F10 only: an MCP server in
price_history_mcp/server.py using the official Python MCP SDK over stdio, wrapping
the F02 data-access functions as the listed tools. send_alert must refuse
unverified alerts. In F10b, add the items.source migration and make
`siftly watchlist sync` follow the source rules in Scope. Add it to .mcp.json and
write client-level tests.
```

## F11 · LangGraph run graph and state

**Goal:** `siftly run` becomes a LangGraph graph with typed state saved after every step, so a crashed run resumes where it stopped.

**Depends on:** F06, F10 · **Week:** 4 · **Size:** 2–3 sessions

- Graph: `plan` → `fetch_<store>` (parallel) → `rules` → `alert`, with placeholders for `analyze`, `verify` and `approve`.
- `plan` picks due items and skips unhealthy stores; fetch executors reuse the F04/F05 adapters and write through MCP tools.
- Typed `RunState` in `harness/state.py`; LangGraph's Postgres checkpointer writes to a new `run_checkpoints` table.
- Retries and failure isolation move from F06 into graph nodes.

**Done when:** a run killed mid-fetch resumes without refetching finished items, and one failing store doesn't stop the graph.

**Steps**

1. **F11a** `RunState` in `harness/state.py` and a graph wrapping the existing plan, fetch, rules and alert steps, with placeholder nodes. No checkpointing yet.
2. **F11b** Parallel per-store fetch executors, with retries and failure isolation moved from F06 into the nodes.
3. **F11c (High)** LangGraph's Postgres checkpointer, a migration for `run_checkpoints`, and the kill-and-resume test.
4. **F11d** Fetch executors write through the MCP tools instead of calling `db.py` directly.

## F12 · Sale analyst node

**Goal:** an LLM node labels each candidate as real drop, fake sale, restock or target hit, using price history and your sale rules.

**Depends on:** F11 · **Week:** 4–5 · **Size:** 2 sessions

- Fake-sale signals, all computed in plain code and passed to the analyst as structured data:
  - compare-at price above anything seen in 90 days;
  - a "drop" right after an increase ("price increase and list price synchronization", PILPS; SPEC, Sale-signal research);
  - **time at the claimed price:** share of the last 90 days the item actually sat at or above its "was" price (Canada's regular-price test is time-based; see SPEC, Sale-signal research);
  - **hidden middle price:** the "was" price isn't the most recent price before the sale (a different, often lower, price came in between), so the real saving is smaller than claimed, or there is none;
  - **short-lived "was" price:** the "was" price lasted less time than the sale price.
- Any history-based signal can be "not enough history" (F07).
- Stricter during known sale windows (a dated list per store in config, e.g. Black Friday, Summer and Winter sales), when inflated "was" prices are most common.
- Rules live in `harness/prompts/analyst.md`; the node only sees structured data, never raw page text.
- Output is a Pydantic `Label` with a short reason and confidence.

**Done when:** hand-made test histories for each label are classified correctly, and an increase-then-drop is flagged as fake.

**Steps**

1. **[setup]** Anthropic API account: billing, a spend limit, and an API key in your env file (name added to `example.env`).
2. **F12a** Fake-sale signals computed in plain code (all five above, each with a "not enough history" case), with tests and a golden eval case per signal.
3. **F12b** The `Label` schema, `harness/prompts/analyst.md` and the analyst node, tested with a fake model.
4. **F12c** Live-model check on the hand-made histories, with results noted in the PR.

## F13 · Verifier node

**Goal:** before any alert, an independent node with a fresh context re-fetches the live price and approves, rejects or flags low confidence.

**Depends on:** F12 · **Week:** 5 · **Size:** 2 sessions

- Gets only the candidate and the live observation, not the analyst's reasoning.
- Mismatched price or stock means reject, with a reason in `alerts.verifier_reason`.
- Low confidence sends the alert to `approve` (F16); approved alerts go to `alert`, which replaces the F07 shortcut.

**Done when:** planted wrong prices in fixtures are all rejected, and no unverified alert can be sent.

**Steps**

1. **F13a** Verifier node with a fresh context, plus fixtures with planted wrong prices.
2. **F13b** Record the reason in `alerts.verifier_reason`; route approved alerts to `alert` and low confidence to `approve`, replacing the F07 shortcut.

## F14 · Langfuse tracing

**Goal:** every run, node and tool call shows up in Langfuse with inputs, outputs, duration and cost.

**Depends on:** F11 · **Week:** 6 · **Size:** 1 session

- Langfuse keys from environment variables; the trace URL is saved in `runs.trace_url`.
- Alerts to you on a cost spike, a tool failure rate above 10%, or a jump in verifier rejections.

**Done when:** you can open any alert's trace and see exactly which data and prompts produced it.

**Steps**

1. **[setup]** Langfuse account (cloud) and keys in your env file.
2. **F14a** Tracing on every run, node and tool call, saving the link in `runs.trace_url`.
3. **F14b** Alerts on a cost spike, a tool failure rate above 10% and a jump in verifier rejections, sent by email.

## F15 · Guardrails: untrusted input and schemas

**Goal:** scraped page text can't steer an agent, and no malformed agent output gets through.

**Depends on:** F12, F13 · **Week:** 6 · **Size:** 1–2 sessions

- `guardrails/untrusted_input.py`: product text is reduced to known fields (title, price, stock) before any agent sees it, and checked for injection patterns such as "ignore previous instructions".
- `guardrails/schemas.py`: every agent output is validated with Pydantic; invalid output is retried once, then dropped and logged.

**Done when:** fixtures with planted injection text in product descriptions never change a label, and every invalid output is logged.

**Steps**

1. **F15a** `guardrails/untrusted_input.py`: reduce product text to known fields and check it for injection patterns, with planted-injection fixtures.
2. **F15b** `guardrails/schemas.py`: validate every agent output, retry once, then drop and log, applied to the analyst and verifier.

## F16 · Approval queue (backend)

**Goal:** low-confidence alerts and new store domains wait for your yes or no instead of going out automatically.

**Depends on:** F13 · **Week:** 6 · **Size:** 1 session

- `approve` node writes to `approvals`; the graph pauses that item until you decide.
- Until the dashboard exists (F22), approve with `siftly approvals list` and `siftly approvals decide <id> yes|no`.

**Done when:** a low-confidence alert is sent only after you approve it, and a rejected one never is.

**Steps**

1. **F16a** The `approve` node writes to `approvals` and pauses that item (LangGraph interrupt).
2. **F16b** `siftly approvals list` and `siftly approvals decide <id> yes|no`, which resume the paused item.
3. **F16c** New store domains wait in `approvals` before `stores.yaml` changes take effect.

## F17 · Golden dataset, eval runner and LLM judge

**Goal:** one command scores the whole pipeline against 20–30 labeled cases and reports each metric against its target.

**Depends on:** F12, F13 · **Week:** 7 · **Size:** 2–3 sessions

- Cases in `evals/golden/`, built from 5 weeks of real price history plus hand-made edge cases: real drops, inflated compare-at, drop after an increase, restocks, planted injections, wrong live prices.
- `run_evals.py` runs the graph on saved fixtures with no live calls and prints fake-sale recall, verifier catch rate, injection catch rate and alert text score.
- LLM-as-judge rubric in `evals/judges/` scores alert emails for accuracy (numbers match the data) and clarity, 1–5.
- Use Sunday sessions to label cases.

**Done when:** the eval run is repeatable, takes under 5 minutes, and exits non-zero when any metric is below target.

**Steps**

1. **F17a** Golden case format, loader and the first 5 cases.
2. **F17b** `run_evals.py`: metrics against targets, non-zero exit below target, and results saved to an `eval_runs` table (migration, **High**) so the dashboard can show them (F22).
3. **F17c** The LLM-as-judge rubric in `evals/judges/` for alert emails.
4. **F17d+** Label the remaining cases in batches of at most 10 files each (use Sunday sessions).

## F18 · CI eval gate

**Goal:** a prompt, rule or model change that makes alerts worse can't be merged.

**Depends on:** F17 · **Week:** 7 · **Size:** 1 session

- `.github/workflows/evals.yml` runs `run_evals.py` on pull requests that touch prompts, rules, harness or `evals/`, with the model API key from GitHub Secrets.
- Results posted as a summary on the pull request; a metric below target fails the check.
- Keep a record of each failure the gate catches: they become the blog post.

**Done when:** a deliberately weakened analyst prompt fails the check on a pull request.

**Steps**

1. **[setup]** Add the model API key to GitHub Secrets.
2. **F18a (High)** `evals.yml`: run on pull requests that touch prompts, rules, harness or `evals/`, not on every push, to limit model cost. A metric below target fails the check.
3. **F18b (High)** Post the results as a summary on the pull request.

## F19 · Remote MCP with OAuth

**Goal:** the price-history server runs over HTTP and only answers signed-in clients.

**Depends on:** F10 · **Week:** 8 · **Size:** 2 sessions

- Add the MCP spec's HTTP transport alongside stdio, following its authorization section (OAuth), with Supabase Auth or another provider issuing tokens.
- Read tools for any signed-in client; write tools only for your own account.
- Deploy somewhere small and always-on; pick the host when you get here.

**Done when:** Claude Code connects to the remote server after signing in, and a request without a valid token is refused.

**Steps**

1. **[setup]** Choose a host and create the account.
2. **F19a** HTTP transport alongside stdio, running locally without auth.
3. **F19b (High)** OAuth per the MCP authorization spec: token validation, refusing requests without a valid token.
4. **F19c (High)** Read tools for any signed-in client, write tools only for your account.
5. **F19d (High)** Deploy, with secrets on the host.

## F20 · Dashboard foundation and sign-in

**Goal:** a React and TypeScript app in `web/` where only you can sign in and see Siftly's data.

**Depends on:** F02 · **Week:** 8 · **Size:** 1–2 sessions

- Vite + React + TypeScript (or Next.js if you prefer), strict mode, ESLint and Prettier, and a `web.md` rule file.
- Supabase Auth sign-in; row-level security so the browser can read only your rows.
- Layout with pages for watchlist, alerts, approvals and evals (empty for now).

**Done when:** you can sign in on the deployed site, and a signed-out visitor sees nothing.

**Steps**

1. **[setup]** Install the Node toolchain and enable Supabase Auth in the dashboard.
2. **F20a** Vite + React + TypeScript scaffold. Generated files likely exceed 10, so this one PR needs the owner's explicit OK.
3. **F20b** ESLint, Prettier, the `web.md` rule file and a web lint/build CI job (**High**).
4. **F20c (High)** Supabase Auth sign-in.
5. **F20d (High)** Row-level security policies (migration) so the browser reads only your rows.
6. **F20e** Layout with empty watchlist, alerts, approvals and evals pages.
7. **[setup]** Hosting account and first deploy.

## F21 · Price charts, alert history and item editing

**Goal:** see every watched item's price over time and every alert Siftly sent or rejected, and add or remove watched items from the dashboard.

**Depends on:** F10 (`items.source`), F20 · **Week:** 9 · **Size:** 1–2 sessions

- Price line per item with compare-at shown, the 90-day low marked, and alert points on the line.
- Alert history with type, verifier result, a link to the Langfuse trace, and your real-deal label (feeds alert precision).
- Money saved total.
- Add and remove watched items from the dashboard. The database, edited by the user here, is the source of truth for what they watch. Writes follow F10's source rules: the app always wins, and sync never touches `app` rows.
- `watchlist.yaml` stays the owner's manual tool, but it only covers the items it lists, not ones added in the app. The full backup is a database dump the owner takes (`supabase db dump --data-only`, or Supabase's own backups).

**Done when:** you can label an alert from the dashboard and see it reflected in the eval data, and an item added from the dashboard survives a `siftly watchlist sync`.

**Steps**

1. **F21a** Data queries for price history and alerts.
2. **F21b** Price chart per item: compare-at, 90-day low and alert points.
3. **F21c** Alert history with your real-deal label, saved to `alerts.your_label`.
4. **F21d** Money saved total.
5. **F21e (High)** Add and remove items from the dashboard (validated with the same rules as `tracker/config.py`), saved with `source = 'app'`. Includes a migration adding insert and update RLS policies on `items` that only allow writes setting `source = 'app'` (no delete policy), with tests that other writes are refused.

## F22 · Approval queue and eval results UI

**Goal:** approve or reject waiting alerts in one click, and see eval results without opening GitHub.

**Depends on:** F16, F18, F20 · **Week:** 9 · **Size:** 1–2 sessions

- Approval cards showing the item, prices, the verifier's reason and approve or reject buttons, replacing the F16 commands.
- Latest eval run per metric against target, with a link to the CI run.

**Done when:** a low-confidence alert can be approved from your phone and arrives by email shortly after.

**Steps**

1. **F22a** Approval cards with approve and reject actions.
2. **F22b** Eval results view, read from the `eval_runs` table (F17b), with a link to the CI run.

## F23 · Showcase: README, failure modes, blog post

**Goal:** a reviewer understands Siftly, its architecture and its results in five minutes, without running it.

**Depends on:** all · **Week:** 9 · **Size:** 1–2 sessions

- README: the repo tagline, what Siftly does, the architecture diagram, a skills-to-code map, real eval numbers, and how to run it.
- "Known failure modes" section: what breaks (store layout changes, bot blocks, ambiguous sales) and how Siftly detects each.
- A short demo GIF: an alert arriving, its trace, the approval queue.
- Blog post from the eval failures logged in F18.

**Done when:** someone who hasn't seen the project can explain how an alert is produced after reading the README.

**Steps**

1. **F23a** README: tagline, what Siftly does, architecture diagram, skills-to-code map, eval numbers, how to run it.
2. **F23b** Known failure modes section.
3. **[setup]** Record the demo GIF, then a PR adding it to the README.
4. The blog post is written outside the repo.

## Stretch features

Spec these only after F23.

- **S1 · Lululemon and Sephora:** browser automation on your machine for the two stores that return 403 to scripts; sale emails as the backup.
- **S2 · Weekly digest:** a Sunday email of the week's changes and money saved.
- **S3 · A2A wrapper:** expose Siftly as an agent another agent can ask, such as "is this a good price?"
