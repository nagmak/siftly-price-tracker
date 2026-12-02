---
paths:
  - "tracker/adapters/**"
  - "tests/**/test_*adapter*.py"
  - "evals/fixtures/**"
---

# Store adapter rules

- Every store is an adapter implementing the `StoreAdapter` interface in `tracker/adapters/base.py`. A new Shopify store should need only a `config/stores.yaml` entry, not new code.
- Adapters are deterministic code: fetch, parse, return typed observations. No LLM calls in adapters.
- Parse only the fields Siftly needs (price, compare-at price, currency, stock, variant, source URL). Treat everything else as untrusted and drop it.
- Prices are integer cents (`tracker.models.Cents`), never `float`: parse price strings like `"44.00"` with `Decimal`, then convert to cents. Store the currency with every price.
- Politeness: one request per watched product per run, at least 5 s between requests to the same domain, respect robots.txt, 3 retries with backoff.
- Only fetch domains listed in `config/stores.yaml`.
- Gymshark: read `__NEXT_DATA__` on ca.gymshark.com (`price`, `compareAtPrice`), fall back to ld+json. Its `.json` feed returns 403, so don't use it.
- Alphalete: Shopify product `.json` endpoint.
- Tests run against saved responses in `evals/fixtures/`, never live stores. When adding a fixture, strip cookies, tokens and anything personal.
- A missing or renamed field should raise a clear parse error, not return a wrong price silently.
