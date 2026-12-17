-- F06b: per-store health, written by `siftly run` at the end of each real run.
--
-- consecutive_failures: runs in a row where the store read nothing and had a
--     store-side error (Blocked, Unavailable, ParseError). Any observation resets
--     it; NotFound, VariantMissing and 429s leave it unchanged.
-- unhealthy_since: set when consecutive_failures reaches 3, cleared by a success.
--     Marks and warns only; the store keeps being fetched so it can recover.
-- rate_limited_until: from a 429's Retry-After (capped at 24 h by the code);
--     later runs skip the store until then.
-- Add-only: a new table, nothing existing changes.

create table public.store_health (
    store text primary key check (store <> ''),
    consecutive_failures integer not null default 0 check (consecutive_failures >= 0),
    unhealthy_since timestamptz,
    rate_limited_until timestamptz,
    updated_at timestamptz not null default now()
);

alter table public.store_health enable row level security;

-- Only the owner's direct connection (postgres) uses this table; the default
-- privileges set in the initial schema already cover it, revoked again here
-- so the table doesn't depend on them.
revoke all on public.store_health from anon, authenticated;
