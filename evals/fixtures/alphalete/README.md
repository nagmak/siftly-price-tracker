# Alphalete fixtures

Saved public product responses for the Shopify adapter tests (F04). Tests never call the store.

| File | Source | Captured | Notes |
| --- | --- | --- | --- |
| `womens-sol-flow-bra-lt-khaki.json` | https://alphaleteathletics.ca/products/womens-sol-flow-bra-lt-khaki.json | 2026-12-02 | Real. What the adapter reads. Full price: every size `price` 60.00 with `compare_at_price` also 60.00 (Alphalete repeats the price when nothing is on sale). No stock field; stock comes from the `inventory-instock:<size>` tags (XS, S, L, XL). |
| `womens-sol-flow-bra-lt-khaki.js` | https://alphaleteathletics.ca/products/womens-sol-flow-bra-lt-khaki.js | 2026-12-02 | Real. Same product, prices in cents, with per-variant `available`: XXS, M and XXL sold out; XS, S, L and XL in stock. Kept so a test can check the `.json` tags and prices agree with it. |
| `womens-sol-flow-bra-lt-khaki-on-sale-synthetic.json` | copy of the real `.json` | 2026-12-02 | **Synthetic.** Only `price` changed (60.00 → 45.00 on every size); `compare_at_price` stays 60.00. |
| `womens-sol-flow-bra-lt-khaki-on-sale-synthetic.js` | copy of the real `.js` | 2026-12-02 | **Synthetic.** Only `price`, `price_min`, `price_max` changed (6000 → 4500). |

- No sale was running when these were captured (both "last chance" collections were empty), so the on-sale pair is synthetic. Replace it with a real capture at the next sale and delete the synthetic files.
- Bodies only (no headers or cookies), pretty-printed with no other changes. Checked for personal data and tokens: none (product data only; gitleaks clean).
- Fetched politely: 5 s apart, plain `Mozilla/5.0` user agent; `robots.txt` allows `/products/*.json` and `.js`. That was before the honest-User-Agent rule: capture new fixtures with `price-checker/0.1 (personal use)` (SPEC Decisions, Fetching).
