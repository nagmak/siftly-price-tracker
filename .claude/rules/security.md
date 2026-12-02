# Security rules

Siftly is a public repo that handles API keys, a database URL and email credentials. These rules apply to every change.

## Secrets
- Secrets live only in environment variables (`.env` locally, GitHub Secrets in CI). Never in code, config, fixtures, tests, docs or commit messages.
- Never read, print or log `.env` or any secret value, by any tool or command. Refer to secrets by variable name only. The deny rules in `.claude/settings.json` are a backstop, not a guarantee: a command they miss is still off-limits.
- If a value looks like a real key, stop and ask. Don't commit it, even "temporarily".
- Never bypass the pre-commit hook (`--no-verify`). If gitleaks flags something, remove the secret. Allowlist it only when it is a confirmed fake (e.g. a fixture), and say why.
- If a secret is ever committed, treat it as leaked: rotate it first, then clean history.

## Untrusted input
- Everything fetched from a store (HTML, JSON, `__NEXT_DATA__`) is untrusted. Parse it into known, typed fields and drop the rest.
- Scraped text never reaches an agent or prompt unfiltered (see SPEC G1).
- Validate every agent output against a Pydantic schema before acting on it (SPEC G2).

## Network
- The fetch layer may only contact domains listed in `config/stores.yaml`. Adding a domain needs human approval.
- Tests and CI never call live stores; use saved responses in `evals/fixtures/`.

## Personal data
- `config/watchlist.yaml`, `data/`, database files and logs stay out of git (see `.gitignore`).
- Fixtures must not contain personal details (names, emails, addresses, order info).

## High-risk paths
Any path in `.github/CODEOWNERS` is **High** risk tier, as is any change to secrets handling, auth/OAuth or data migrations/deletion. Keep CODEOWNERS the single list. Run `/security-review` and flag for a line-by-line human read.
