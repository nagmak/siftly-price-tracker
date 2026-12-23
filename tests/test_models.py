from datetime import timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from tests.conftest import NOW, item_data, observation_data
from tracker.models import Alert, Item, Observation, Run


def test_valid_observation_data() -> None:
    obs = Observation.model_validate(observation_data())
    assert obs.price_cents == 1520
    assert obs.currency == "CAD"


@pytest.mark.parametrize("price", [15.20, 1520.0, "1520", -1])
def test_observation_rejects_non_cent_prices(price: object) -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation_data(price_cents=price))


def test_observation_rejects_float_compare_at() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation_data(compare_at_cents=38.0))


def test_observation_stock_can_be_unknown_but_must_be_stated() -> None:
    assert Observation.model_validate(observation_data(in_stock=None)).in_stock is None
    data = observation_data()
    del data["in_stock"]
    with pytest.raises(ValidationError):
        Observation.model_validate(data)


def test_observation_requires_currency() -> None:
    data = observation_data()
    del data["currency"]
    with pytest.raises(ValidationError):
        Observation.model_validate(data)


@pytest.mark.parametrize("currency", ["cad", "CA", "", "CAD "])
def test_observation_rejects_bad_currency(currency: str) -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation_data(currency=currency))


def test_naive_timestamp_rejected() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation_data(observed_at=NOW.replace(tzinfo=None)))


def test_timestamp_normalised_to_utc() -> None:
    toronto = timezone(timedelta(hours=-5))
    obs = Observation.model_validate(
        observation_data(observed_at=NOW.replace(hour=7, tzinfo=toronto))
    )
    assert obs.observed_at == NOW
    assert obs.observed_at.utcoffset() == timedelta(0)


def test_non_https_url_rejected() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation_data(source_url="http://ca.gymshark.com/x"))


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        Observation.model_validate(observation_data(price=15.20))


def test_item_defaults_and_target_price() -> None:
    item = Item.model_validate(item_data(target_price_cents=None))
    assert item.active is True
    assert item.target_price_cents is None
    with pytest.raises(ValidationError):
        Item.model_validate(item_data(target_price_cents=20.0))


ALERT = {"item_id": 1, "observation_id": 5, "created_at": NOW, "price_cents": 1520}


def test_alert_type_and_confidence() -> None:
    alert = Alert(**ALERT, type="price_drop")
    assert alert.verified is False
    with pytest.raises(ValidationError):
        Alert(**ALERT, type="fake_sale")
    with pytest.raises(ValidationError):
        Alert(**ALERT, type="price_drop", confidence=1.5)


def test_alert_needs_its_observation() -> None:
    with pytest.raises(ValidationError, match="observation_id"):
        Alert(item_id=1, created_at=NOW, type="price_drop", price_cents=1520)


@pytest.mark.parametrize("pct", ["60.0", "0.0", "100.0"])
def test_alert_pct_off_in_range(pct: str) -> None:
    alert = Alert(**ALERT, type="price_drop", old_price_cents=3800, pct_off=Decimal(pct))
    assert alert.pct_off == Decimal(pct)


@pytest.mark.parametrize("pct", ["-0.1", "100.1", "33.33"])
def test_alert_pct_off_out_of_range_or_too_precise(pct: str) -> None:
    with pytest.raises(ValidationError):
        Alert(**ALERT, type="price_drop", old_price_cents=3800, pct_off=Decimal(pct))


@pytest.mark.parametrize("old", [None, 1520, 1000])  # no old price, no change, a rise
def test_alert_pct_off_needs_a_drop(old: int | None) -> None:
    with pytest.raises(ValidationError, match="pct_off needs an old price"):
        Alert(**ALERT, type="price_drop", old_price_cents=old, pct_off=Decimal("10.0"))
    assert Alert(**ALERT, type="back_in_stock", old_price_cents=old).pct_off is None


def test_run_defaults_to_running() -> None:
    run = Run(started_at=NOW)
    assert run.status == "running"
    with pytest.raises(ValidationError):
        Run(started_at=NOW, status="done")
