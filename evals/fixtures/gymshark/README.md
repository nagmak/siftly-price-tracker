# Gymshark fixtures

Saved public product pages for the Gymshark adapter tests (F05). Tests never call the store.

| File | Source | Captured | Notes |
| --- | --- | --- | --- |
| `gymshark-light-hold-shorts-gs-black.html` | https://ca.gymshark.com/products/gymshark-light-hold-shorts-gs-black | 2026-12-04 | On sale: `price` 15.2, `compareAtPrice` 38 (CAD). In stock: S, M. Sold out: XXS, XS, L, XL, XXL. |
| `gymshark-vital-seamless-leggings-logo-black-marl-aw24.html` | https://ca.gymshark.com/products/gymshark-vital-seamless-leggings-logo-black-marl-aw24 | 2026-12-04 | Full price: `price` 72, `compareAtPrice` null. Sold out: XXS, L, XXL. 11 colour variants. |
| `gymshark-lift-seamless-shorts-shorts.html` | https://ca.gymshark.com/products/gymshark-lift-seamless-shorts-shorts | 2026-12-04 | On sale with cents: `price` 32.5, `compareAtPrice` 65. Sold out: XXS. |
| `gymshark-light-hold-shorts-gs-black-no-next-data.html` | copy of the Light Hold Shorts fixture | 2026-12-04 | **Edited:** the `<script id="__NEXT_DATA__">` element removed, nothing else. For the fallback test (F05c): price from the `twitter:data1` meta tag, currency and stock from ld+json. |

## What the pages contain

- The product is at `props.pageProps.productData.product` in `__NEXT_DATA__`: `handle`, `price`, `compareAtPrice` (number or null), and `availableSizes[]` with `size` (lowercase) and `inStock`. The currency is on the colour variants (`currencyCode: "CAD"`), not on `product`.
- **Per-size `price` in `availableSizes[]` is truncated to a whole number** (15 for 15.20, 32 for 32.50). Read the price from `product.price`, never from the size.
- `productData.variants[]` are the product's *other colours*, each with its own `handle` and prices. `productData.recommendations` (`youMightLike`, `weRecommend`, `category`, `colour`) and `getTheLookProducts` hold other products' prices too, so always match on `handle`.
- **ld+json** (`ProductGroup` → `hasVariant[]` → `offers`): one variant per size with `priceCurrency`, `availability` (`InStock` / `OutOfStock`), and **`price` also truncated to a whole number**. It has no compare-at price. The exact price appears elsewhere in the HTML: `<meta name="twitter:data1" content="$15.20">` (after `twitter:label1` = `Price`) and the visible price `<div>$15.20</div>`. The F05c fallback reads the meta tag. Whole-dollar prices drop the cents there (`content="$72"` on the Vital page).

## How they were captured and cleaned

- Fetched through `tracker/http.py`'s `CurlFetcher` (honest `price-checker/0.1 (personal use)` User-Agent, no retries, 5 s plus jitter apart). Every request, including `robots.txt`, got a 200. `robots.txt` allows `/products/`.
- Bodies only (no headers or cookies). Three edits, everything else byte-for-byte as served (both JSON blocks re-serialize identically, so only the edited values changed):
  - Customer reviews removed: `productData.reviews.fullReviews` set to `[]` and the ld+json `review` list dropped. They held reviewers' names, age range, height and body type. The aggregate rating statistics are kept.
  - The mParticle analytics key in the inline script replaced with `eu1-REDACTED`.
- Checked for cookies, tokens, emails and other personal data: none left (gitleaks clean).
