from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from tracker.models import Alert, Item, Observation, Run

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
URL = "https://ca.gymshark.com/products/gymshark-light-hold-shorts-gs-black"


def observation(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "item_id": 1,
        "observed_at": NOW,
        "price_cents": 1520,
        "compare_at_cents": 3800,
        "currency": "CAD",
        "in_stock": True,
        "source_url": URL,
    }
    return data | overrides


def test_valid_observation() -> None:
    obs = Observation.model_validate(observation())
    assert obs.price_cents == 1520
    assert obs.currency == "CAD"


@pytest.mark.parametrize("price", [15.20, 1520.0, "1520", -1])
def test_observation_rejects_non_cent_prices(price: object) -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation(price_cents=price))


def test_observation_rejects_float_compare_at() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation(compare_at_cents=38.0))


def test_observation_requires_currency() -> None:
    data = observation()
    del data["currency"]
    with pytest.raises(ValidationError):
        Observation.model_validate(data)


@pytest.mark.parametrize("currency", ["cad", "CA", "", "CAD "])
def test_observation_rejects_bad_currency(currency: str) -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation(currency=currency))


def test_naive_timestamp_rejected() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation(observed_at=datetime(2026, 12, 1, 12, 0)))


def test_timestamp_normalised_to_utc() -> None:
    toronto = timezone(timedelta(hours=-5))
    obs = Observation.model_validate(
        observation(observed_at=datetime(2026, 12, 1, 7, 0, tzinfo=toronto))
    )
    assert obs.observed_at == NOW
    assert obs.observed_at.utcoffset() == timedelta(0)


def test_non_https_url_rejected() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation(source_url="http://ca.gymshark.com/x"))


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation(price=15.20))


def test_item_defaults_and_target_price() -> None:
    item = Item(store="gymshark", handle="gymshark-light-hold-shorts-gs-black", url=URL)
    assert item.active is True
    assert item.target_price_cents is None
    with pytest.raises(ValidationError):
        Item(store="gymshark", handle="h", url=URL, target_price_cents=20.0)


def test_alert_type_and_confidence() -> None:
    alert = Alert(item_id=1, created_at=NOW, type="price_drop", price_cents=1520)
    assert alert.verified is False
    with pytest.raises(ValidationError):
        Alert(item_id=1, created_at=NOW, type="fake_sale", price_cents=1520)
    with pytest.raises(ValidationError):
        Alert(item_id=1, created_at=NOW, type="price_drop", price_cents=1520, confidence=1.5)


def test_run_defaults_to_running() -> None:
    run = Run(started_at=NOW)
    assert run.status == "running"
    with pytest.raises(ValidationError):
        Run(started_at=NOW, status="done")
