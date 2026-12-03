---
paths:
  - "tracker/adapters/**"
  - "tests/**/test_*adapter*.py"
  - "evals/fixtures/**"
---

# Store adapter rules

- Every store is an adapter implementing the `StoreAdapter` interface in `tracker/adapters/base.py`. A new Shopify store should need only a `config/stores.yaml` entry, not new code.
- Adapters are deterministic code: fetch, parse, return typed observations. No LLM calls in adapters.
- Parse only the fields Siftly needs: price, compare-at price, currency, stock, variant, source URL (untrusted-input and domain rules: `security.md`).
- Parse price strings like `"44.00"` with `Decimal`, then convert to `Cents` (money rules: CLAUDE.md Conventions).
- Politeness: one request per watched product per run, the store's `delay_seconds` (from `config/stores.yaml`, at least 5 s) between requests to the same domain, respect robots.txt, 3 retries with backoff.
- Gymshark: read `__NEXT_DATA__` on ca.gymshark.com (`price`, `compareAtPrice`), fall back to ld+json. Its `.json` feed returns 403, so don't use it.
- Alphalete (alphaleteathletics.ca): Shopify `/products/<handle>.js`, one request (cents, compare-at, stock; `.json` lacks stock). Currency from `stores.yaml`.
- Adapter tests use saved responses in `evals/fixtures/<store>/`. When adding one, strip cookies, tokens and anything personal.
- A missing or renamed field should raise a clear parse error, not return a wrong price silently.
