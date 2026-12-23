"""Typed records shared by the tracker, the database layer and (later) the agents.

Rules (see docs/SPEC.md, Data model):
- Money is integer cents (`Cents`). Floats are rejected, never rounded.
- Every price travels with an ISO 4217 currency code; there is no default.
- Timestamps must be timezone-aware and are normalised to UTC.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    model_validator,
)

Cents = Annotated[StrictInt, Field(ge=0)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
HttpsUrl = Annotated[str, Field(pattern=r"^https://\S+$")]


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]

AlertType = Literal["price_drop", "target_hit", "back_in_stock"]
RunStatus = Literal["running", "succeeded", "partial", "failed"]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Item(_Record):
    """A product variant on the watchlist."""

    id: int | None = None
    store: str = Field(min_length=1)
    handle: str = Field(min_length=1)
    url: HttpsUrl
    title: str | None = None
    variant_id: str | None = None
    size: str | None = None
    colour: str | None = None
    target_price_cents: Cents | None = None
    active: bool = True
    added_at: UtcDatetime | None = None


class Observation(_Record):
    """One price reading. Append-only: never updated or deleted."""

    id: int | None = None
    item_id: int
    run_id: int | None = None
    observed_at: UtcDatetime
    price_cents: Cents
    compare_at_cents: Cents | None = None
    currency: Currency
    in_stock: bool | None  # None = unknown; required, so every adapter decides
    source_url: HttpsUrl


class Alert(_Record):
    """A candidate alert, kept even when the verifier rejects it."""

    id: int | None = None
    item_id: int
    observation_id: int  # the reading that raised it; its currency is the alert's
    run_id: int | None = None
    created_at: UtcDatetime
    type: AlertType
    price_cents: Cents
    # What the F07 rules saw (tracker/rules.py); None when there was nothing to compare.
    old_price_cents: Cents | None = None
    pct_off: Decimal | None = Field(default=None, ge=0, le=100, max_digits=4, decimal_places=1)
    low_90d_cents: Cents | None = None
    typical_cents: Cents | None = None  # None = not enough history
    verified: bool = False
    confidence: float | None = Field(default=None, ge=0, le=1)
    verifier_reason: str | None = None
    sent_at: UtcDatetime | None = None
    your_label: str | None = None

    @model_validator(mode="after")
    def _pct_off_needs_a_drop(self) -> "Alert":
        # Same rule as the alerts_pct_off_needs_drop check in the database.
        dropped = self.old_price_cents is not None and self.price_cents < self.old_price_cents
        if self.pct_off is not None and not dropped:
            raise ValueError("pct_off needs an old price above the new one")
        return self


class Run(_Record):
    """One scheduled or manual run of the tracker."""

    id: int | None = None
    started_at: UtcDatetime
    finished_at: UtcDatetime | None = None
    status: RunStatus = "running"
    error: str | None = None
    model_cost_usd: Decimal | None = Field(default=None, ge=0)
    trace_url: HttpsUrl | None = None


class StoreHealth(_Record):
    """One store's health across runs (F06b). Unhealthy marks and warns only."""

    store: str = Field(min_length=1)
    consecutive_failures: int = Field(default=0, ge=0)
    unhealthy_since: UtcDatetime | None = None
    rate_limited_until: UtcDatetime | None = None  # skip the store until then (a 429)
