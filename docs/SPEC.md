# Siftly — Structure and Requirements

> Build spec for Claude Code. This file is the source of truth: when a decision changes, update it here in the same commit.

## Overview

Siftly is a personal price tracker that watches the products you want, starting with Gymshark and Alphalete, and alerts you only when a sale is real. Plain code fetches and stores prices; agents handle the judgment calls: is this drop real, is this "sale" inflated, is the live price still right.

- **Personal use:** alerts on real deals for items on your watchlist, and a running total of money saved.
- **Design rule:** code does anything deterministic (fetching, parsing, storing). Agents only make decisions code can't make well. This keeps runs cheap and testable.

## Architecture

```
Scheduler (GitHub Actions, 2x a day)
  └─> Planner (LangGraph run: typed state saved after every step, retries and fallbacks, resumable)
        └─> Fetch executors, in parallel (Gymshark, Alphalete)
              └─> Price history (your MCP server, Postgres on Supabase) ──> React dashboard (approval queue)
                    └─> Sale analyst (labels real vs fake sales)
                          └─> Verifier (fresh context, re-checks live price; low confidence → your approval)
                                └─> Email alert (verified only)

Every step: untrusted-input filter · schema checks · allowlist · Langfuse traces
```

Each run is one LangGraph graph: executors record prices, the analyst labels changes, and only alerts the verifier confirms against the live page reach you; low-confidence ones wait for your approval in the dashboard. Guardrails and Langfuse tracing wrap every step.

## Repo structure

One repo with two layers. `tracker/` is the runtime harness that runs on a schedule. `.claude/` is how you build it with Claude Code; it stays committed so reviewers can see your development setup too.

```
siftly-price-tracker/
├── CLAUDE.md                    # build-time rules for Claude Code
├── README.md                    # pitch, diagram, eval results, failure modes
├── .mcp.json                    # registers price-history for Claude Code too
├── .pre-commit-config.yaml      # Ruff + gitleaks before every commit
├── .claude/                     # BUILD TIME
│   ├── settings.json            # permissions (deny secrets, no --no-verify or force-push)
│   ├── rules/                   # security.md (always), adapters.md (adapter code)
│   ├── agents/                  # code-reviewer, test-writer, eval-auditor
│   └── skills/                  # add-store-adapter, write-eval-case
├── price_history_mcp/
│   └── server.py                # MCP tools over tracker/db.py; HTTP transport + OAuth later
├── tracker/                     # RUN TIME (the installable package)
│   ├── cli.py                   # `siftly` commands
│   ├── config.py                # loads and validates stores.yaml and the watchlist
│   ├── models.py                # Pydantic records: Item, Observation, Alert, Run
│   ├── db.py                    # data-access functions (Postgres); the only SQL outside migrations
│   ├── http.py                  # all store fetching: curl, domain allowlist, delays, retries
│   ├── watchlist.py             # `siftly watchlist sync`
│   ├── harness/
│   │   ├── graph.py             # LangGraph: plan → fetch → analyze → verify → approve → alert
│   │   ├── state.py             # typed run state, checkpointed to Postgres
│   │   └── prompts/             # guides: analyst, verifier, alert writer
│   ├── adapters/
│   │   ├── base.py              # StoreAdapter interface
│   │   ├── shopify.py           # Alphalete
│   │   └── gymshark.py          # reads __NEXT_DATA__ page data
│   ├── guardrails/
│   │   ├── untrusted_input.py   # strip scraped text, injection checks
│   │   └── schemas.py           # Pydantic output models
│   ├── observability.py         # Langfuse setup, cost + failure alerts
│   ├── rules.py                 # deterministic drop + fake-sale checks
│   └── notify.py                # email alerts
├── web/                         # React + TypeScript dashboard
├── supabase/                    # Supabase local config + migrations/ (the schema, add-only)
├── config/
│   ├── stores.yaml              # store → adapter, allowed domain, currency, delay (the fetch allowlist)
│   └── watchlist.example.yaml   # sample; real list kept out of git
├── evals/
│   ├── golden/                  # 20–30 labeled cases
│   ├── judges/                  # LLM-as-judge prompts for alert text
│   ├── fixtures/                # saved store responses
│   └── run_evals.py             # exits non-zero below target
├── tests/                       # adapters against fixtures, never live
└── .github/workflows/
    ├── scheduled-run.yml        # twice daily
    ├── tests.yml
    └── evals.yml                # eval gate on PRs touching prompts, rules, harness, evals
```

## Functional requirements

P0 is needed for the Phase 1 MVP; P1 makes it a showcase; P2 is polish.

| ID | Requirement | Priority | Phase |
| --- | --- | --- | --- |
| W1 | Add an item by product URL, with optional variant (size, colour) and target price | P0 | 1 |
| W2 | The `items` table is the source of truth for what's watched. Until the dashboard can edit it (F21), the owner edits `watchlist.yaml` (gitignored, never in CI or GitHub Secrets) and runs `siftly watchlist sync` by hand; afterwards the file only restores the items it lists; the full backup is a database dump | P0 | 1 |
| F1 | Fetch price, compare-at price and stock for each watched variant at least twice a day | P0 | 1 |
| F2 | Gymshark is read from the `__NEXT_DATA__` page data on ca.gymshark.com (`price`, `compareAtPrice`), with a fallback of the `twitter:data1` meta tag for price and ld+json for currency and stock (ld+json's own price is truncated to whole dollars); its `.json` feed is blocked (403). Alphalete uses the Shopify adapter: the store-wide `products.json` feed, with the per-product `.json` as fallback (F06c). Lululemon and Sephora return 403 to scripts and are a stretch add-on | P0 | 1 |
| S1 | Every observation stores time, store, item, variant, price, compare-at, currency, stock and source URL | P0 | 1 |
| S2 | History is append-only; nothing is overwritten | P0 | 1 |
| N1 | Alert shows item, old and new price, % off, 90-day low and link | P0 | 1 |
| N2 | No repeat alert for the same item and price within 7 days | P0 | 1 |
| M1 | MCP server exposes price history and watchlist tools to agents and to Claude Code | P1 | 2 |
| H1 | Each run is a LangGraph graph (plan → fetch → analyze → verify → approve → alert) with typed state checkpointed after every step, so a failed run resumes instead of restarting | P1 | 3 |
| F3 | Every store is an adapter behind one interface; a new Shopify store needs only config | P1 | 3 |
| F4 | A planner node builds the work list; fetch executors run in parallel, and one failing store never blocks the others | P1 | 3 |
| A1 | Detect drops against the last price and the 30- and 90-day median | P1 | 3 |
| A2 | Flag fake sales: compare-at price above anything seen in 90 days, or a "drop" right after an increase | P1 | 3 |
| A3 | Label each change: real drop, fake sale, back in stock, or target hit | P1 | 3 |
| V1 | Before any alert, a verifier with a fresh context re-fetches the live price; on mismatch, no alert and the reason is logged | P1 | 3 |
| O1 | Every run, node and tool call is traced in Langfuse with inputs, outputs, duration and cost | P1 | 4 |
| G1 | Scraped page text is untrusted: reduced to known fields before an agent sees it, and checked for prompt-injection patterns | P1 | 4 |
| G2 | Every agent output is validated against a Pydantic schema; invalid output is retried once, then dropped and logged | P1 | 4 |
| G3 | Human approval before new or risky actions: adding a store domain, and alerts the verifier marks low-confidence wait in an approval queue | P1 | 4 |
| E1 | Eval script scores the golden dataset: fake-sale recall, alert precision, verifier catch rate, injection catch rate | P1 | 5 |
| E2 | LLM-as-judge scores alert emails for accuracy and clarity against a rubric | P1 | 5 |
| E3 | Evals run in GitHub Actions on pull requests that touch prompts, rules, harness or evals; any metric below target fails the build | P1 | 5 |
| M2 | MCP server served over HTTP with OAuth sign-in, so the dashboard and other clients connect securely | P1 | 6 |
| U1 | React/TypeScript dashboard: price charts, approval queue, eval results, trace links, money saved | P2 | 7 |
| N3 | Weekly digest of changes and money saved | P2 | 7 |

## Non-functional requirements

| Area | Requirement |
| --- | --- |
| Politeness | One request per watched product per run, at least 5 s between requests to the same domain, at most 2 runs a day. Respect robots.txt. Personal use only. |
| Reliability | 3 retries with backoff per request. A store that fails 3 runs in a row is marked unhealthy (F06b logs a warning each run; a one-time notice comes with alerts). |
| Cost | Target under $0.10 of model usage per run. Agents run only when a price changed; unchanged prices never reach an agent. |
| Safety | The fetch layer allows network access only to stores in `stores.yaml`. Agents write only through MCP tools. Alerts require a verifier approval flag. Scraped text never reaches an agent unfiltered. |
| Secrets | Database URL, API keys and email credentials live in environment variables or GitHub Secrets, never in the repo. |
| Testability | Adapters are tested against saved responses in `evals/fixtures/`; CI never calls live stores. |
| Observability | Every run is traced in Langfuse, so any alert can be traced back to the data and prompts behind it. You get an alert on a cost spike, a tool failure rate above 10%, or a jump in verifier rejections. |

## Data model

Postgres on Supabase: LangGraph checkpoints run state there, and the dashboard reads the same data. Prices are stored as integer cents to avoid rounding errors.

| Table | Key columns | Purpose |
| --- | --- | --- |
| `items` | id, store, handle, url, title, variant_id, size, colour, target_price_cents, active, added_at, source (`file` or `app`, from F10b) | What you're watching |
| `observations` | id, item_id, run_id, observed_at, price_cents, compare_at_cents, currency, in_stock (NULL = unknown), source_url | Append-only price history |
| `alerts` | id, item_id, observation_id, run_id, created_at, type, price_cents, old_price_cents, pct_off, low_90d_cents, typical_cents, verified, confidence, verifier_reason, sent_at, your_label | Every candidate alert, including rejected ones, with the numbers it was raised with (F07b); `observation_id` is the reading behind it and gives its currency; `your_label` feeds the evals |
| `approvals` | id, kind, payload, status, requested_at, decided_at | The human-in-the-loop queue shown in the dashboard |
| `runs` | id, started_at, finished_at, status, error, model_cost_usd, trace_url | Run health, cost and a link to its Langfuse trace |
| `run_checkpoints` | run_id, step, state | LangGraph state after each step, so runs resume (F11) |
| `store_health` | store, consecutive_failures, unhealthy_since, rate_limited_until, updated_at | Marks a store unhealthy after 3 failed runs; remembers a 429's retry_after (F06b) |
| `eval_runs` | id, ran_at, git_sha, metric, value, target, passed, ci_url | Eval results, so the dashboard can show them (F17, F22) |

## Agent harness

The harness is everything except the model, built as four separate layers so each can be explained and tested on its own.

| Layer | In this project |
| --- | --- |
| Guides (feedforward) | Node prompts in `harness/prompts/`, the sale-detection rules, the alert format |
| Sensors (feedback) | Verifier node, Pydantic validation, adapter tests, the eval suite, Langfuse scores |
| Orchestration | LangGraph graph: planner, parallel fetch executors, analyst, verifier, approval, alert; retries with backoff; ld+json fallback parser; failing stores isolated |
| State | Typed run state checkpointed to Postgres after each step; reruns resume; alerts are idempotent per item, price and 7-day window |

### Runtime nodes

| Node | Kind | Job | Allowed to |
| --- | --- | --- | --- |
| `plan` | Code | Picks the items due, skips unhealthy stores, builds the work list | Read the database |
| `fetch_<store>` | Code, parallel executors | Runs the store adapter and records observations | Allowlisted domains; `record_observation` |
| `analyze` | LLM agent | Labels each change: real drop, fake sale, restock, target hit | Read-only MCP tools |
| `verify` | LLM agent, fresh context | Re-fetches the live price; approves, rejects or flags low confidence | Allowlisted fetch; `mark_verified` |
| `approve` | Human in the loop | Low-confidence alerts and new store domains wait in the dashboard queue | — |
| `alert` | Code + LLM writer | Writes and sends the email | `send_alert`, only when verified or approved |

The `price-history` MCP server exposes `list_watchlist`, `add_watch_item`, `record_observation`, `get_price_history`, `get_lowest_price`, `create_alert`, `mark_verified` and `send_alert`.

### Build time with Claude Code

| Piece | Use |
| --- | --- |
| `CLAUDE.md` | Project rules, commands and conventions |
| Skills | `add-store-adapter`, `write-eval-case` |
| Subagents | `code-reviewer`, `test-writer`, `eval-auditor`, run in parallel on a change |
| Hooks | Tests and a secret scan before commit; confirmation before editing the golden dataset |
| MCP | Your own `price-history` server, so Claude Code can query real data while you build |

## Evals and success metrics

Evals are the clearest differentiator, so they gate every pull request that could change alert quality, rather than living in a notebook. Targets are starting proposals; adjust once there is real data.

- **Golden dataset:** 20–30 cases in `evals/golden/`, each a saved price history plus the expected label: real drops, fake sales (inflated compare-at, drop right after an increase), restocks, and pages with planted prompt injections.
- **Offline script:** `run_evals.py` runs the graph against the golden set using saved fixtures, with no live calls.
- **LLM-as-judge:** a rubric scores each alert email for factual accuracy (prices match the data) and clarity.
- **CI gate:** `evals.yml` runs on pull requests that touch prompts, rules, harness or `evals/` and fails the build when any metric drops below target, so a prompt or rule change can't silently make alerts worse.

| Metric | How it's measured | Target |
| --- | --- | --- |
| Fake-sale recall | Labeled fake sales the analyst flags, on the golden set | ≥ 80% |
| Alert precision | Sent alerts you label "real deal" in `alerts.your_label` | ≥ 90% |
| Verifier catch rate | Planted wrong or stale prices the verifier rejects | 100% |
| Injection catch rate | Planted injection text that is filtered or ignored | 100% |
| Alert text score | LLM-as-judge rubric average | ≥ 4 / 5 |
| Adapter success | Successful store fetches over total, from `runs` | ≥ 98% |
| Cost per run | Sum of `runs.model_cost_usd` per run | < $0.10 |
| Money saved | Price paid vs 90-day median, for items bought | Tracked, no target |

## Phased plan

About 70–90 hours over 9 weeks at roughly 9–11 hours a week. Starting the week of Dec 1, week 9 ends around Feb 1; allow one slack week for the holidays. Phase 1 starts collecting price history right away, because fake-sale detection and the golden dataset need weeks of real data.

**Weekly rhythm** (session lengths are assumptions; adjust to yours):

| Session | Length | Best for |
| --- | --- | --- |
| Two weekday evenings | ~2 h each | One focused task: an adapter, an MCP tool, a graph node, a test |
| Saturday | 4–5 h | The week's big piece: wiring things together, first runs, debugging |
| Sunday (optional) | 1–2 h | Light work: labeling golden cases, README notes, reviewing traces |

| Week | Phase | Deliverable | Skill |
| --- | --- | --- | --- |
| 1 | 1. MVP, part 1 | Repo, Postgres, Gymshark and Alphalete adapters with fixture tests | Foundation |
| 2 | 1. MVP, part 2 | Drop rule, email alerts, scheduled GitHub Actions runs, Gymshark access test; data collection starts | Foundation |
| 3 | 2. MCP server | `price-history` server and tools, registered for Claude Code; read the MCP spec first | MCP |
| 4–5 | 3. Agent harness | LangGraph graph with planner, parallel executors, analyst, verifier, checkpointed state, retries | Harness, multi-agent |
| 6 | 4. Tracing and guardrails | Langfuse on every step; untrusted-input filter; Pydantic outputs; approval queue | Observability, guardrails |
| 7 | 5. Evals | Golden dataset from 5 weeks of real data, eval script, LLM-as-judge, GitHub Actions gate | Evals |
| 8 | 6. Remote MCP + dashboard start | MCP over HTTP with OAuth sign-in; React/TypeScript dashboard skeleton | MCP auth, frontend |
| 9 | 7. Dashboard + showcase | Charts, approval queue, eval results; README with diagram and known failure modes; blog post | Frontend, showcase |
| Later | Stretch | Lululemon and Sephora through browser automation; A2A wrapper | Extra |

### Phase 1 progress

Phase 1 is F01–F09; track progress with the step checklists in `docs/FEATURES.md`. Already confirmed before building: Gymshark's `__NEXT_DATA__` `price` (15.2) and `compareAtPrice` (38) belong to the viewed product, and both stores return CAD.

## Sale-signal research

Findings (2026-12-02) and where each one lands. Sources are listed at the end of this section.

- **Canada's legal test.** The Competition Act bars a made-up "regular price" [1]. The Bureau's guidelines have two tests: a volume test (a substantial volume sold at or above that price, generally judged over a year) and a time test (offered in good faith at or above that price for a substantial period, which the guidelines put at more than half of the six months before the claim) [1][2]. Siftly can't see sales volume but can measure time, so F12 checks "time at the claimed price" over 90 days: shorter than the legal window, so alerts say "by Siftly's 90-day check" and never claim a store broke the law. The Bureau said after the 2022 amendments that it is reviewing these guidelines, so recheck before quoting them.
- **Fake-sale patterns.** Which? checked 1,617 TVs with was/now pricing at four UK retailers (Feb 2024 to Feb 2025): about 56% used a "was" price that wasn't the most recent price before the sale (a different price, sometimes lower than the sale price, came in between), and 40% had a "was" price that lasted less time than the sale price [3]. These become F12's "hidden middle price" and "short-lived was price" signals. Park, Xie and Xie tracked Amazon prices for 13 months and named the raise-then-discount trick "price increase and list price synchronization" (PILPS) [4] (F12's drop-after-increase signal).
- **Typical price over the store's claim.** Dozens of studies find that advertised reference prices sway buyers even when exaggerated; in a 900-person experiment, showing a "true normal price" (the most frequently offered price over a period) largely removed that effect [5]. Siftly shows its own typical price and leads alerts with it (F07, F08). It uses the 90-day **median** rather than the study's most-frequent price because the median is steadier with few observations; switch to the most frequent price if the history is dense enough.
- **Read the whole store at once.** Done for Shopify in F06c: the store-wide `products.json` replaces one request per item, which suits rate limits and makes sibling-colour alerts nearly free.
- **Size stock.** Shopify shows in stock or out per size, not counts, so the rule is "few sizes left" (F07d).
- **Sale events.** Big sales are when inflated "was" prices peak: stricter F12 checks in sale windows, same twice-daily frequency (F09).
- **Parked:** "buy or wait" verdicts (need a year of history across sale events), sibling-colour alerts (after the store-wide read), promo codes and cross-store comparison (out of scope).

Sources (checked 2026-12-02):

1. Competition Bureau Canada, [Ordinary selling price](https://competition-bureau.canada.ca/deceptive-marketing-practices/types-deceptive-marketing-practices/ordinary-selling-price) and the [Ordinary Selling Price guidelines (2009, PDF)](https://publications.gc.ca/collections/collection_2010/ic/Iu54-21-2009-eng.pdf).
2. Competition Bureau Canada, [Businesses: Make sure your Black Friday "deals" are real](https://www.canada.ca/en/competition-bureau/news/2025/11/businesses-make-sure-your-black-friday-deals-are-real.html) (November 2025).
3. Which?, [Which? exposes dodgy TV deals with 'was/now' pricing](https://www.which.co.uk/news/article/which-exposes-dodgy-tv-deals-with-wasnow-pricing-ak2GL4x6MXHe).
4. Park, Xie and Xie, [Framing Price Increase as Discount: A New Manipulation of Reference Price](https://doi.org/10.1287/mksc.2022.1402), *Marketing Science* 42(1), 2023.
5. Staelin, Urbany and Ngwe, "true normal price" study, *Journal of Marketing*, 2023: [AMA summary](https://www.ama.org/2023/05/02/battling-deceptive-pricing-how-revealing-the-true-normal-price-can-protect-consumers).

## Decisions

| Topic | Decision |
| --- | --- |
| Scheduled runs | GitHub Actions for Alphalete and Gymshark; your own machine for the Lululemon and Sephora stretch |
| Database | Supabase (Postgres), whose built-in auth also protects the dashboard and approval queue, so cloud runs, local runs and the dashboard share one store |
| Test database | Supabase local (Supabase CLI in Docker), chosen over plain Docker Postgres and a hosted test project because it matches production including auth, so it serves every feature through F19 OAuth and F20 row-level security. Tests use a fresh `siftly_test` database per session and refuse non-local hosts. CI runs the same database (`supabase db start` in `tests.yml`) |
| Runtime harness | LangGraph in Python: the most cited harness framework, with built-in checkpointed state |
| Observability | Langfuse |
| Frontend | React + TypeScript dashboard |
| Repo | Public, named siftly-price-tracker; the product and website are called Siftly (repo tagline: "Multi-agent price tracker that watches your wishlist, filters out fake sales and verifies every alert (LangGraph agent harness, MCP, guardrails and evals)"; website tagline to be decided). Credentials in GitHub Secrets; only `watchlist.example.yaml` committed; no database files or logs |
| Alerts | Email |
| Schema changes | Supabase CLI migrations in `supabase/migrations/` (chosen over a hand-written runner: standard, tested, less code), add-only; never drop or rewrite price history. RLS on for every table |
| MCP server folder | `price_history_mcp/`, not `mcp/`: a local `mcp` package would shadow the official `mcp` SDK that the server imports |
| Data access | `tracker/db.py`, in the installable `tracker` package. The CLI, the harness and the MCP server all call it; `tracker/` never imports from outside itself, so an installed copy works without the repo |
| Fetching | The system `curl` program, only through `tracker/http.py`, with the honest User-Agent `price-checker/0.1 (personal use)`. On 2026-12-02 and 12-03 Alphalete answered Python HTTP clients (httpx, urllib) with 429 while curl from the same machine got 200, so the client matters, not just the IP. Never imitate a browser or spoof a TLS fingerprint |
| Currency | Gymshark (ca.gymshark.com) and Alphalete (.json) both return CAD |
| Lululemon and Sephora | Stretch: browser automation on your machine; sale emails as the backup |

**Out of scope for now:** scraping Sephora or Lululemon directly (both return 403 to scripts), auto-buying, other users, a mobile app, social-media trend data, A2A beyond the stretch wrapper, RAG (moved to the closet stylist project), and discount codes (e.g. influencer codes: applied at checkout, so they never show in product data; Siftly compares listed `price` with `compare_at_price` only; revisit later).

**Still open:**

- Does a GitHub Actions run get a 200 from ca.gymshark.com? If not, the Gymshark adapter runs on a schedule on your own machine. Test after setup.
- Does Alphalete answer the curl fetcher from GitHub Actions' shared IPs (and Actions' curl build)? It does from the owner's machine (Decisions, Fetching). Test in F09.
- Supabase free projects pause after a week with no activity; the twice-daily runs keep it awake, but check this if the scheduler is ever paused.
