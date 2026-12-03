-- F04d: stock can be unknown. Alphalete's .json gives stock only through
-- inventory-instock tags; when they're missing (or the product has options
-- beyond Size) the adapter records the price with in_stock NULL (unknown)
-- rather than making a second request. NULL is never "back in stock" (F07).
-- Add-only: existing rows keep their true/false values.
alter table public.observations alter column in_stock drop not null;
