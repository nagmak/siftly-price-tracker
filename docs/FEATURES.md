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

To build a feature, keep this file at `docs/FEATURES.md` (or copy one section into `docs/features/F04.md`), then paste the feature's prompt into Claude Code. Start a fresh session per feature so the context stays focused.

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
| F07 | Drop rules and alert candidates | 2 | F06 | 1 session |
| F08 | Email alerts with duplicate guard | 2 | F07 | 1 session |
| F09 | Scheduled runs on GitHub Actions | 2 | F08 | 1 session |
| F10 | price-history MCP server | 3 | F02 | 2–3 sessions |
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
| F21 | Price charts and alert history | 9 | F20 | 1–2 sessions |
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

- [ ] `uv sync` installs everything from a fresh clone
- [ ] `uv run siftly --version` prints a version
- [ ] `uv run pytest` passes (one smoke test)
- [ ] pre-commit blocks a commit containing a fake API key
- [ ] `CLAUDE.md` lists the commands and conventions; `security.md` rule exists
- [ ] Repo pushed to GitHub as `siftly-price-tracker`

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

- `price_history_mcp/schema.sql` creating `items`, `observations`, `alerts`, `runs` and `approvals` (columns as in the overview's data model). `run_checkpoints` waits for F11.
- Prices as integer cents, timestamps in UTC, `observations` append-only (no update or delete in code).
- Pydantic models in `tracker/models.py`: `Item`, `Observation`, `Alert`, `Run`.
- `price_history_mcp/db.py` with plain functions for inserts and reads; connection string from `DATABASE_URL` in `.env`.
- A local Postgres for tests (Docker or a separate Supabase test project) so tests never touch real data.

**Out of scope:** the MCP server itself (F10), dashboard auth (F20), migrations tooling beyond a single SQL file.

**Interfaces**

```python
def upsert_item(item: Item) -> int
def list_active_items() -> list[Item]
def record_observation(obs: Observation) -> int
def get_price_history(item_id: int, days: int) -> list[Observation]
def start_run() -> int
def finish_run(run_id: int, status: str, error: str | None = None) -> None
```

**Acceptance criteria**

- [ ] Supabase project created; `schema.sql` applied
- [ ] `DATABASE_URL` read from `.env`, never hard-coded
- [ ] Models reject a float price and a missing currency
- [ ] Tests cover insert and read for each function against the test database
- [ ] `observations` has no update or delete path in code

**Prompt for Claude Code**

```
Read docs/SPEC.md (Data model) and docs/FEATURES.md (F02). Build F02 only:
schema.sql for items, observations, alerts, runs, approvals; Pydantic models in
tracker/models.py; data-access functions in price_history_mcp/db.py using
DATABASE_URL. Tests run against a local test database. Ask me before choosing
between Docker Postgres and a Supabase test project.
```

## F03 · Store and watchlist config

**Goal:** two YAML files define which stores Siftly may contact and which items you watch, validated on load and synced into the `items` table.

**Depends on:** F01 (F02 for the sync step) · **Week:** 1 · **Size:** 1 session

**Scope**

- `config/stores.yaml`: per store, the adapter name, allowed domain, currency and politeness delay. Starts with `gymshark` (ca.gymshark.com, CAD) and `alphalete` (CAD).
- `config/watchlist.yaml` (gitignored) plus a committed `watchlist.example.yaml`: per item, store, product URL, optional variant (size, colour) and optional target price.
- Loader with validation: unknown store, a URL outside the store's allowed domain, or a bad target price fails with a clear message.
- `siftly watchlist sync` upserts the list into `items`; items removed from the file become inactive, never deleted.

**Out of scope:** adding items from the dashboard (F21), new-domain approvals (F16).

**Interfaces**

```yaml
# watchlist.example.yaml
- store: gymshark
  url: https://ca.gymshark.com/products/gymshark-light-hold-shorts-gs-black
  size: S
  target_price: 20.00
```

```
uv run siftly watchlist sync
```

**Acceptance criteria**

- [ ] Both stores configured; example watchlist committed, real one gitignored
- [ ] Validation errors name the file, the item and the problem
- [ ] Sync is idempotent: running it twice changes nothing
- [ ] Removing an item marks it inactive, history kept
- [ ] Tests cover valid files, each validation error, and sync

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
- `tracker/adapters/shopify.py`: fetch `/products/<handle>.json` with a plain `Mozilla/5.0` user agent, pick the variant matching the watched size and colour, convert prices (strings like `"44.00"`) to cents.
- Stock from the variant's availability field; if the `.json` lacks it, fall back to the `.js` endpoint, whose prices are already in cents.
- Errors are typed: `NotFound` (404), `Blocked` (403), `VariantMissing`, `ParseError`.
- Save 3 real responses to `evals/fixtures/alphalete/`: one on sale, one full price, one sold-out variant if you can find it.

**Out of scope:** retries and rate limiting (F06), other Shopify stores (config only, later).

**Interfaces**

```python
class StoreAdapter(Protocol):
    store: str
    def fetch(self, item: Item) -> Observation: ...

class ShopifyAdapter(StoreAdapter): ...
```

**Acceptance criteria**

- [ ] Returns correct cents, compare-at and currency for all three fixtures
- [ ] Picks the right variant by size and colour; clear error when it doesn't exist
- [ ] Each typed error has a test
- [ ] No test makes a live network call
- [ ] One manual live check against a real watched item matches the website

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
- Fetch the product page with a full browser user agent; Gymshark's `.json` feed returns 403, so don't use it.
- Find the product in `__NEXT_DATA__` by its handle, not the first `price` in the page (the page also holds recommended products). Read `price` and `compareAtPrice` per variant; note the JSON path in a code comment.
- If `__NEXT_DATA__` is missing or its shape changed, fall back to ld+json (`ProductGroup` → variants → offers) for price, currency and availability, and log a warning.
- Save 3 product pages to `evals/fixtures/gymshark/`, including the Light Hold Shorts page (sale: 15.20, was 38.00).

**Out of scope:** CloudFront 403 handling beyond raising `Blocked` (F09 decides where Gymshark runs).

**Interfaces:** `GymsharkAdapter(StoreAdapter)`, same `fetch(item) -> Observation`.

**Acceptance criteria**

- [ ] Light Hold Shorts fixture returns 1520 cents, compare-at 3800, CAD
- [ ] Picks the watched size, not the first variant
- [ ] Ignores prices belonging to recommended products (test with a fixture that has them)
- [ ] Falls back to ld+json when `__NEXT_DATA__` is removed from a fixture copy
- [ ] One manual live check matches the website

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F05). Build F05 only: GymsharkAdapter reading __NEXT_DATA__
from ca.gymshark.com product pages, matched by product handle and size, with an
ld+json fallback. Tests use fixtures in evals/fixtures/gymshark/, including one
with __NEXT_DATA__ removed to exercise the fallback.
```

## F06 · Fetch run and observation recording

**Goal:** `siftly run` fetches every active item once, politely, records each observation, and logs the run's health.

**Depends on:** F04, F05 · **Week:** 2 · **Size:** 1–2 sessions

**Scope**

- `siftly run` opens a row in `runs`, loads active items, routes each to its store's adapter, records observations, and closes the run with a status.
- Politeness from `stores.yaml`: one request per item per run, at least 5 s between requests to the same domain.
- Only domains listed in `stores.yaml` can be fetched; anything else raises before a request is made.
- 3 retries with backoff on timeouts and 5xx errors; no retry on 403 or 404.
- One store failing never stops the others; failures are counted per store, and a store failing 3 runs in a row is marked unhealthy.
- `--dry-run` fetches and prints without writing to the database.

**Out of scope:** deciding whether a change matters (F07), parallel execution (F11).

**Interfaces**

```
uv run siftly run [--dry-run] [--store gymshark]
```

**Acceptance criteria**

- [ ] A full run records one observation per active item
- [ ] A fake domain in the watchlist is refused without a network call
- [ ] Retry and no-retry cases tested with mocked responses
- [ ] A failing store is recorded in `runs` while others still succeed
- [ ] Per-domain delay verified in a test (time mocked)

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F06). Build F06 only: the `siftly run` command in
tracker/run.py with the domain allowlist, per-domain delay, retries, per-store
failure isolation, run logging and --dry-run. Mock HTTP in tests.
```

## F07 · Drop rules and alert candidates

**Goal:** after each run, plain code compares new observations with history and creates alert candidates for real changes.

**Depends on:** F06 · **Week:** 2 · **Size:** 1 session

**Scope**

- `tracker/rules.py` with pure functions (no I/O) so they're easy to test and later reuse in evals.
- Candidate types: `price_drop` (lower than the last observation), `target_hit` (at or below your target), `back_in_stock` (was out, now in).
- Never a candidate: no change, a price increase, or a compare-at price that equals the price (the Set Active case).
- Each candidate stores old price, new price, % off and the 90-day low, written to `alerts` with `verified = false`.
- MVP shortcut: candidates are treated as approved until the verifier exists (F13).

**Out of scope:** fake-sale judgment (F12), live re-checks (F13).

**Interfaces**

```python
def evaluate(item: Item, new: Observation, history: list[Observation]) -> list[AlertCandidate]
```

**Acceptance criteria**

- [ ] Table-driven tests cover each type and each "never" case
- [ ] % off and 90-day low are correct to the cent
- [ ] A run with no changes creates no candidates
- [ ] Candidates are written to `alerts` with the run ID

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F07). Build F07 only: pure rule functions in tracker/rules.py,
called at the end of `siftly run`, writing candidates to alerts. Use table-driven
tests that cover every candidate type and every no-alert case.
```

## F08 · Email alerts with duplicate guard

**Goal:** approved alert candidates arrive in your inbox as one clear email, never twice for the same deal.

**Depends on:** F07 · **Week:** 2 · **Size:** 1 session

**Scope**

- `tracker/notify.py` sends through one provider, set by environment variables: an email API (such as Resend) or Gmail SMTP with an app password.
- One email per run that has alerts, not one per item. Subject leads with the best deal, e.g. "Light Hold Shorts: $15.20 (60% off)".
- Each item shows name, size, old and new price, % off, 90-day low and the product link.
- Duplicate guard: skip an alert when the same item at the same price was sent in the last 7 days; record `sent_at`.
- Plain-text and simple HTML versions.

**Out of scope:** the LLM-written alert text (F13 onward), weekly digest (later).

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

- `.github/workflows/scheduled-run.yml`: cron twice a day, plus a manual "Run workflow" button. Installs with `uv`, runs `siftly watchlist sync` then `siftly run`.
- Secrets from GitHub Secrets: `DATABASE_URL`, email credentials. The real watchlist comes from a `WATCHLIST_YAML` secret written to a file at run time.
- `.github/workflows/tests.yml`: lint and tests on every push and pull request.
- Gymshark access test: run the workflow 3–4 times over two days. If Gymshark returns 403 from Actions, add `--store` filtering and run Gymshark from your machine on a local schedule instead (cron or Task Scheduler).
- A failed run emails you once.

**Out of scope:** the eval gate (F18).

**Acceptance criteria**

- [ ] Scheduled runs succeed for 3 days in a row
- [ ] No secret appears in workflow logs
- [ ] Tests workflow blocks a pull request with a failing test
- [ ] Gymshark access result recorded in the overview doc's "Still open" list
- [ ] Phase 1 done: a real price change reached your inbox, and 7 days of history are stored

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F09). Build F09 only: scheduled-run.yml (twice daily plus
manual trigger) and tests.yml, using GitHub Secrets for DATABASE_URL, email
credentials and WATCHLIST_YAML. Add a --store filter to `siftly run` in case
Gymshark has to run locally.
```

## F10 · price-history MCP server

**Goal:** your own MCP server exposes Siftly's data as tools, usable by Claude Code now and by the agent harness from F11.

**Depends on:** F02 · **Week:** 3 · **Size:** 2–3 sessions

**Scope**

- Before coding: read the MCP spec's overview of hosts, clients and servers, tools and transports (about an hour).
- `price_history_mcp/server.py` built with the official Python MCP SDK, stdio transport for now.
- Read tools: `list_watchlist`, `get_price_history(item_id, days)`, `get_lowest_price(item_id, days)`.
- Write tools: `add_watch_item`, `record_observation`, `create_alert`, `mark_verified`, `send_alert`. `send_alert` refuses any alert that isn't verified or approved.
- Every tool has a clear description and typed inputs, and returns structured results with errors as messages, not stack traces.
- Registered in `.mcp.json` so Claude Code can query your real data while you build.

**Out of scope:** HTTP transport and OAuth (F19).

**Acceptance criteria**

- [ ] All tools work in the MCP Inspector
- [ ] In Claude Code, "what's the lowest price for my Light Hold Shorts in 30 days?" answers from real data
- [ ] `send_alert` on an unverified alert is refused, with a test
- [ ] Tests call each tool through an MCP client, not just the Python functions
- [ ] Tool descriptions reviewed: a model could pick the right tool from them alone

**Prompt for Claude Code**

```
Read docs/FEATURES.md (F10). Build F10 only: an MCP server in
price_history_mcp/server.py using the official Python MCP SDK over stdio, wrapping
the F02 data-access functions as the listed tools. send_alert must refuse
unverified alerts. Add it to .mcp.json and write client-level tests.
```

## F11 · LangGraph run graph and state

**Goal:** `siftly run` becomes a LangGraph graph with typed state saved after every step, so a crashed run resumes where it stopped.

**Depends on:** F06, F10 · **Week:** 4 · **Size:** 2–3 sessions

- Graph: `plan` → `fetch_<store>` (parallel) → `rules` → `alert`, with placeholders for `analyze`, `verify` and `approve`.
- `plan` picks due items and skips unhealthy stores; fetch executors reuse the F04/F05 adapters and write through MCP tools.
- Typed `RunState` in `harness/state.py`; LangGraph's Postgres checkpointer writes to a new `run_checkpoints` table.
- Retries and failure isolation move from F06 into graph nodes.

**Done when:** a run killed mid-fetch resumes without refetching finished items, and one failing store doesn't stop the graph.

## F12 · Sale analyst node

**Goal:** an LLM node labels each candidate as real drop, fake sale, restock or target hit, using price history and your sale rules.

**Depends on:** F11 · **Week:** 4–5 · **Size:** 2 sessions

- Fake-sale signals: compare-at price above anything seen in 90 days; a "drop" right after an increase.
- Rules live in `harness/prompts/analyst.md`; the node only sees structured data, never raw page text.
- Output is a Pydantic `Label` with a short reason and confidence.

**Done when:** hand-made test histories for each label are classified correctly, and an increase-then-drop is flagged as fake.

## F13 · Verifier node

**Goal:** before any alert, an independent node with a fresh context re-fetches the live price and approves, rejects or flags low confidence.

**Depends on:** F12 · **Week:** 5 · **Size:** 2 sessions

- Gets only the candidate and the live observation, not the analyst's reasoning.
- Mismatched price or stock means reject, with a reason in `alerts.verifier_reason`.
- Low confidence sends the alert to `approve` (F16); approved alerts go to `alert`, which replaces the F07 shortcut.

**Done when:** planted wrong prices in fixtures are all rejected, and no unverified alert can be sent.

## F14 · Langfuse tracing

**Goal:** every run, node and tool call shows up in Langfuse with inputs, outputs, duration and cost.

**Depends on:** F11 · **Week:** 6 · **Size:** 1 session

- Langfuse keys from environment variables; the trace URL is saved in `runs.trace_url`.
- Alerts to you on a cost spike, a tool failure rate above 10%, or a jump in verifier rejections.

**Done when:** you can open any alert's trace and see exactly which data and prompts produced it.

## F15 · Guardrails: untrusted input and schemas

**Goal:** scraped page text can't steer an agent, and no malformed agent output gets through.

**Depends on:** F12, F13 · **Week:** 6 · **Size:** 1–2 sessions

- `guardrails/untrusted_input.py`: product text is reduced to known fields (title, price, stock) before any agent sees it, and checked for injection patterns such as "ignore previous instructions".
- `guardrails/schemas.py`: every agent output is validated with Pydantic; invalid output is retried once, then dropped and logged.

**Done when:** fixtures with planted injection text in product descriptions never change a label, and every invalid output is logged.

## F16 · Approval queue (backend)

**Goal:** low-confidence alerts and new store domains wait for your yes or no instead of going out automatically.

**Depends on:** F13 · **Week:** 6 · **Size:** 1 session

- `approve` node writes to `approvals`; the graph pauses that item until you decide.
- Until the dashboard exists (F22), approve with `siftly approvals list` and `siftly approvals decide <id> yes|no`.

**Done when:** a low-confidence alert is sent only after you approve it, and a rejected one never is.

## F17 · Golden dataset, eval runner and LLM judge

**Goal:** one command scores the whole pipeline against 20–30 labeled cases and reports each metric against its target.

**Depends on:** F12, F13 · **Week:** 7 · **Size:** 2–3 sessions

- Cases in `evals/golden/`, built from 5 weeks of real price history plus hand-made edge cases: real drops, inflated compare-at, drop after an increase, restocks, planted injections, wrong live prices.
- `run_evals.py` runs the graph on saved fixtures with no live calls and prints fake-sale recall, verifier catch rate, injection catch rate and alert text score.
- LLM-as-judge rubric in `evals/judges/` scores alert emails for accuracy (numbers match the data) and clarity, 1–5.
- Use Sunday sessions to label cases.

**Done when:** the eval run is repeatable, takes under 5 minutes, and exits non-zero when any metric is below target.

## F18 · CI eval gate

**Goal:** a prompt, rule or model change that makes alerts worse can't be merged.

**Depends on:** F17 · **Week:** 7 · **Size:** 1 session

- `.github/workflows/evals.yml` runs `run_evals.py` on every push and pull request, with the model API key from GitHub Secrets.
- Results posted as a summary on the pull request; a metric below target fails the check.
- Keep a record of each failure the gate catches: they become the blog post.

**Done when:** a deliberately weakened analyst prompt fails the check on a pull request.

## F19 · Remote MCP with OAuth

**Goal:** the price-history server runs over HTTP and only answers signed-in clients.

**Depends on:** F10 · **Week:** 8 · **Size:** 2 sessions

- Add the MCP spec's HTTP transport alongside stdio, following its authorization section (OAuth), with Supabase Auth or another provider issuing tokens.
- Read tools for any signed-in client; write tools only for your own account.
- Deploy somewhere small and always-on; pick the host when you get here.

**Done when:** Claude Code connects to the remote server after signing in, and a request without a valid token is refused.

## F20 · Dashboard foundation and sign-in

**Goal:** a React and TypeScript app in `web/` where only you can sign in and see Siftly's data.

**Depends on:** F02 · **Week:** 8 · **Size:** 1–2 sessions

- Vite + React + TypeScript (or Next.js if you prefer), strict mode, ESLint and Prettier, and a `web.md` rule file.
- Supabase Auth sign-in; row-level security so the browser can read only your rows.
- Layout with pages for watchlist, alerts, approvals and evals (empty for now).

**Done when:** you can sign in on the deployed site, and a signed-out visitor sees nothing.

## F21 · Price charts and alert history

**Goal:** see every watched item's price over time and every alert Siftly sent or rejected.

**Depends on:** F20 · **Week:** 9 · **Size:** 1–2 sessions

- Price line per item with compare-at shown, the 90-day low marked, and alert points on the line.
- Alert history with type, verifier result, a link to the Langfuse trace, and your real-deal label (feeds alert precision).
- Money saved total.

**Done when:** you can label an alert from the dashboard and see it reflected in the eval data.

## F22 · Approval queue and eval results UI

**Goal:** approve or reject waiting alerts in one click, and see eval results without opening GitHub.

**Depends on:** F16, F18, F20 · **Week:** 9 · **Size:** 1–2 sessions

- Approval cards showing the item, prices, the verifier's reason and approve or reject buttons, replacing the F16 commands.
- Latest eval run per metric against target, with a link to the CI run.

**Done when:** a low-confidence alert can be approved from your phone and arrives by email shortly after.

## F23 · Showcase: README, failure modes, blog post

**Goal:** a reviewer understands Siftly, its architecture and its results in five minutes, without running it.

**Depends on:** all · **Week:** 9 · **Size:** 1–2 sessions

- README: the repo tagline, what Siftly does, the architecture diagram, a skills-to-code map, real eval numbers, and how to run it.
- "Known failure modes" section: what breaks (store layout changes, bot blocks, ambiguous sales) and how Siftly detects each.
- A short demo GIF: an alert arriving, its trace, the approval queue.
- Blog post from the eval failures logged in F18.

**Done when:** someone who hasn't seen the project can explain how an alert is produced after reading the README.

## Stretch features

Spec these only after F23.

- **S1 · Lululemon and Sephora:** browser automation on your machine for the two stores that return 403 to scripts; sale emails as the backup.
- **S2 · Weekly digest:** a Sunday email of the week's changes and money saved.
- **S3 · A2A wrapper:** expose Siftly as an agent another agent can ask, such as "is this a good price?"
