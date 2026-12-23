-- F07b: what each alert candidate was raised with (F07 rules, tracker/rules.py).
--
-- observation_id: the price reading that raised the alert. Currency, source URL
--     and time come from it, so alert prices carry a currency without copying it
--     (owner, 2026-12-23). It must be a reading of the alert's own item.
-- old_price_cents: the previous reading's price; NULL for an item's first reading.
-- pct_off: (old - new) / old, rounded half up to one place; NULL unless it dropped.
-- low_90d_cents: lowest price in the 90 days before this reading; NULL if none.
-- typical_cents: median of those 90 days; NULL = not enough history (< 30 days).
--
-- Add-only: new columns and constraints, nothing existing changes. Nothing writes
-- alerts before F07c, so the table is empty and NOT NULL needs no default; if it
-- weren't, this migration would fail as a whole and change nothing.

-- Lets alerts point at (reading, item) together; id alone is already unique.
alter table public.observations
    add constraint observations_id_item_id_key unique (id, item_id);

alter table public.alerts
    add column observation_id bigint not null,
    add column old_price_cents integer check (old_price_cents >= 0),
    add column pct_off numeric(4, 1) check (pct_off between 0 and 100),
    add column low_90d_cents integer check (low_90d_cents >= 0),
    add column typical_cents integer check (typical_cents >= 0),
    add constraint alerts_observation_same_item
        foreign key (observation_id, item_id) references public.observations (id, item_id),
    -- One candidate of each type per reading, so a repeated evaluation can't duplicate it.
    add constraint alerts_observation_type_key unique (observation_id, type),
    -- % off only for a real drop from the old price.
    add constraint alerts_pct_off_needs_drop
        check (pct_off is null or (old_price_cents is not null and price_cents < old_price_cents));
