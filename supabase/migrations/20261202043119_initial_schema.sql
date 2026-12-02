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
    size text,
    colour text,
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

-- Price history is append-only: refuse UPDATE and DELETE at the database level.
create function public.observations_append_only() returns trigger
language plpgsql
set search_path = ''
as $$
begin
    raise exception 'observations are append-only (% refused)', tg_op;
end;
$$;

create trigger observations_append_only
    before update or delete on public.observations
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
