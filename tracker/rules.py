"""Drop rules (F07): which changes in a new observation are worth an alert.

Pure functions, no I/O: `evaluate` gets the item, its new observation and the
observations before it, and returns the alert candidates. The decisions behind
each rule are in docs/FEATURES.md (F07, Decisions):

- `price_drop`: lower than the last observation.
- `target_hit`: at or below the item's target, when the last observation was
  above it (or there is none), so a price that stays below never repeats.
- `back_in_stock`: in stock now, sold out at the last observation whose stock
  was known; unknown stock (`None`) never counts as in or out.

Each candidate carries the numbers an alert shows: the old price, % off, the
90-day low and the typical price (the 90-day median), which is None, "not
enough history", until the 90-day window reaches back 30 days.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median_low

from tracker.models import AlertType, Cents, Item, Observation

WINDOW = timedelta(days=90)
MIN_HISTORY = timedelta(days=30)


@dataclass(frozen=True)
class AlertCandidate:
    type: AlertType
    item_id: int
    price_cents: Cents
    old_price_cents: Cents | None  # the last observation's price; None if there was none
    pct_off: Decimal | None  # vs the old price, one decimal place; None unless it dropped
    low_90d_cents: Cents | None  # lowest price before this one, within 90 days
    typical_cents: Cents | None  # 90-day median; None = not enough history


def evaluate(item: Item, new: Observation, history: Sequence[Observation]) -> list[AlertCandidate]:
    """Alert candidates for `new`. `history` is the item's earlier observations,
    oldest first (any length; only the last 90 days feed the low and typical price)."""
    _check(item, new, history)
    last = history[-1] if history else None
    old = last.price_cents if last is not None else None
    recent = [o for o in history if o.observed_at >= new.observed_at - WINDOW]
    window = [o.price_cents for o in recent]
    enough = bool(recent) and new.observed_at - recent[0].observed_at >= MIN_HISTORY

    types: list[AlertType] = []
    if old is not None and new.price_cents < old:
        types.append("price_drop")
    target = item.target_price_cents
    if target is not None and new.price_cents <= target and (old is None or old > target):
        types.append("target_hit")
    known = [o.in_stock for o in history if o.in_stock is not None]
    if new.in_stock is True and known and known[-1] is False:
        types.append("back_in_stock")

    return [
        AlertCandidate(
            type=t,
            item_id=new.item_id,
            price_cents=new.price_cents,
            old_price_cents=old,
            pct_off=_pct_off(old, new.price_cents),
            low_90d_cents=min(window) if window else None,
            typical_cents=median_low(window) if enough else None,
        )
        for t in types
    ]


def _check(item: Item, new: Observation, history: Sequence[Observation]) -> None:
    """Refuse input that would give a plausible but wrong answer (e.g. a fake drop)."""
    if item.id is None or new.item_id != item.id:
        raise ValueError(f"observation is for item {new.item_id}, not item {item.id}")
    for old in history:
        if old.item_id != item.id:
            raise ValueError(f"history holds item {old.item_id}, not item {item.id}")
        if old.currency != new.currency:
            raise ValueError(f"history is in {old.currency}, the new price in {new.currency}")
    times = [o.observed_at for o in history]
    if times != sorted(times) or (times and times[-1] >= new.observed_at):
        raise ValueError("history must be oldest first and before the new observation")


def _pct_off(old: int | None, new: int) -> Decimal | None:
    if old is None or new >= old:
        return None
    return (Decimal(old - new) * 100 / old).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
