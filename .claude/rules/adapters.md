---
paths:
  - "tracker/adapters/**"
  - "tracker/http.py"
  - "tests/test_http.py"
  - "tests/**/test_*adapter*.py"
  - "evals/fixtures/**"
---

# Store adapter rules

- Every store is an adapter implementing the `StoreAdapter` interface in `tracker/adapters/base.py`. A new Shopify store should need only a `config/stores.yaml` entry, not new code.
- Adapters are deterministic code: fetch, parse, return typed observations. No LLM calls in adapters.
- Parse only the fields Siftly needs: price, compare-at price, currency, stock, variant, source URL (untrusted-input and domain rules: `security.md`).
- Parse price strings like `"44.00"` with `Decimal`, then convert to `Cents` (money rules: CLAUDE.md Conventions).
- All HTTP goes through `tracker/http.py` (`Fetcher`, backed by the curl binary). Adapters never import an HTTP library or run curl themselves. Requests identify Siftly honestly (`price-checker/0.1 (personal use)`); never imitate a browser or use TLS-fingerprint libraries.
- Never call live store URLs without asking the owner first; use fixtures.
- Politeness (enforced in `tracker/http.py`): at most one request per watched product per run (a Shopify store's feed pages replace them, F06c), the store's `delay_seconds` plus up to 15 s random jitter between requests to the same domain, one request at a time, respect robots.txt, 3 retries with backoff for timeouts and 5xx only. A 429 stops that store for the rest of the run.
- Gymshark: read `__NEXT_DATA__` on ca.gymshark.com (`price`, `compareAtPrice`). Fallback (with a warning, no compare-at) only when the product data can't be reached: price from the `twitter:data1` meta tag, currency and stock from ld+json, whose `price` is a whole number and never used. Its `.json` feed returns 403, so don't use it.
- Alphalete (alphaleteathletics.ca): `ShopifyFeedAdapter` reads the store-wide `/products.json?limit=250&page=N` once per run, only as many pages as the watched items need (at most 8), with stock from each variant's `available`. A watched item the feed doesn't list gets one `/products/<handle>.json` request, with stock from the `inventory-instock:<size>` tags (no such tags, or options beyond Size: `in_stock = None` and a warning). A failed feed page gives every later item the same error, no new request. Never a `.js` request. Currency from `stores.yaml`.
- Adapter tests use saved responses in `evals/fixtures/<store>/`. When adding one, strip cookies, tokens and anything personal.
- A price that can't be read raises a clear `ParseError`, never a wrong price. Unknown stock is `None`, not an error.
