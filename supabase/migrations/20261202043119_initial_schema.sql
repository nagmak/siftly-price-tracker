-- F02c: Siftly's initial schema (docs/SPEC.md, Data model).
-- Money is integer cents; timestamps are timestamptz (UTC).
-- Migrations only add: never drop or rewrite price history.

create table public.runs (
    id bigint generated always as identity primary key,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    status text not null default 'running'
        check (status in ('running', 'succeeded', 'partial', 'failed')),
    error text,
    model_cost_usd numeric(10, 4) check (model_cost_usd >= 0),
    trace_url text check (trace_url like 'https://%')
);

create table public.items (
    id bigint generated always as identity primary key,
    store text not null check (store <> ''),
    handle text not null check (handle <> ''),
    url text not null check (url like 'https://%'),
    title text,
    variant_id text,
    size text check (size <> ''),  -- use NULL for "no size", so '' can't duplicate a variant
    colour text check (colour <> ''),
    target_price_cents integer check (target_price_cents >= 0),
    active boolean not null default true,
    added_at timestamptz not null default now(),
    -- One row per watched variant; NULL size/colour count as equal.
    constraint items_variant_key unique nulls not distinct (store, handle, size, colour)
);

create table public.observations (
    id bigint generated always as identity primary key,
    item_id bigint not null references public.items (id),
    run_id bigint references public.runs (id),
    observed_at timestamptz not null,
    price_cents integer not null check (price_cents >= 0),
    compare_at_cents integer check (compare_at_cents >= 0),
    currency text not null check (currency ~ '^[A-Z]{3}$'),
    in_stock boolean not null,
    source_url text not null check (source_url like 'https://%')
);

create index observations_item_time on public.observations (item_id, observed_at desc);

-- Price history is append-only: refuse UPDATE, DELETE and TRUNCATE at the database
-- level (TRUNCATE ... CASCADE from items is refused too).
create function public.observations_append_only() returns trigger
language plpgsql
set search_path = ''
as $$
begin
    raise exception 'observations are append-only (% refused)', tg_op;
end;
$$;

create trigger observations_append_only
    before update or delete or truncate on public.observations
    for each statement execute function public.observations_append_only();

create table public.alerts (
    id bigint generated always as identity primary key,
    item_id bigint not null references public.items (id),
    run_id bigint references public.runs (id),
    created_at timestamptz not null default now(),
    type text not null check (type in ('price_drop', 'target_hit', 'back_in_stock')),
    price_cents integer not null check (price_cents >= 0),
    verified boolean not null default false,
    confidence real check (confidence between 0 and 1),
    verifier_reason text,
    sent_at timestamptz,
    your_label text
);

create index alerts_item_sent on public.alerts (item_id, sent_at);

create table public.approvals (
    id bigint generated always as identity primary key,
    kind text not null,
    payload jsonb not null,
    status text not null default 'pending'
        check (status in ('pending', 'approved', 'rejected')),
    requested_at timestamptz not null default now(),
    decided_at timestamptz
);

-- Supabase exposes the public schema through its HTTP API. With RLS on and no
-- policies, API roles (anon, authenticated) see nothing; Siftly's direct
-- Postgres connection is the table owner and is unaffected. F20 adds read
-- policies for the dashboard.
alter table public.runs enable row level security;
alter table public.items enable row level security;
alter table public.observations enable row level security;
alter table public.alerts enable row level security;
alter table public.approvals enable row level security;

-- Supabase grants the API roles every table privilege by default, including
-- TRUNCATE, which RLS doesn't cover. Take them all away; F20 grants back only
-- the SELECT the dashboard needs, so a loose policy can't open writes.
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke execute on function public.observations_append_only() from public, anon, authenticated;
-- Same for tables, sequences and functions that later migrations create.
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke execute on functions from anon, authenticated;
-- PUBLIC gets EXECUTE on new functions through a database-wide default, which a
-- schema-scoped rule can't remove; this database-wide revoke does. A migration
-- that adds a function the API should call must grant EXECUTE explicitly.
alter default privileges revoke execute on functions from public;
