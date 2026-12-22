"""tracker/rules.py: which new observations become alert candidates (pure, no I/O)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from tests.conftest import item_data, observation_data
from tracker.models import Item, Observation
from tracker.rules import AlertCandidate, evaluate

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
ITEM = Item.model_validate(item_data(id=1, target_price_cents=2000))  # target 20.00


def obs(days_ago: float, price: int, in_stock: bool | None = True, **extra: Any) -> Observation:
    when = NOW - timedelta(days=days_ago)
    fields = {"observed_at": when, "price_cents": price, "in_stock": in_stock} | extra
    return Observation.model_validate(observation_data(**fields))


def types(new: Observation, history: list[Observation], item: Item = ITEM) -> list[str]:
    return [c.type for c in evaluate(item, new, history)]


# --- which candidates --------------------------------------------------------------

# (case, history, new, expected types). Prices in cents; the target is 2000.
CASES = [
    ("no change", [obs(1, 3800)], obs(0, 3800), []),
    ("price increase", [obs(1, 3000)], obs(0, 3800), []),
    ("drop above target", [obs(1, 3800)], obs(0, 3000), ["price_drop"]),
    ("drop that reaches the target", [obs(1, 3800)], obs(0, 2000), ["price_drop", "target_hit"]),
    ("drop while already below target", [obs(1, 1900)], obs(0, 1520), ["price_drop"]),
    ("unchanged below target", [obs(2, 3800), obs(1, 1520)], obs(0, 1520), []),
    ("first observation, at target", [], obs(0, 2000), ["target_hit"]),
    ("first observation, above target", [], obs(0, 2001), []),
    ("rise back above target", [obs(1, 1520)], obs(0, 3800), []),
    (
        "compare-at equals price (Set Active)",
        [obs(1, 3800, compare_at_cents=3800)],
        obs(0, 3800, compare_at_cents=3800),
        [],
    ),
    (
        "store adds a compare-at, price unchanged",
        [obs(1, 3800, compare_at_cents=None)],
        obs(0, 3800, compare_at_cents=5000),
        [],
    ),
    ("restock", [obs(1, 3800, in_stock=False)], obs(0, 3800, in_stock=True), ["back_in_stock"]),
    (
        "sold out, unknown, in stock: a restock",
        [obs(2, 3800, in_stock=False), obs(1, 3800, in_stock=None)],
        obs(0, 3800, in_stock=True),
        ["back_in_stock"],
    ),
    (
        "in stock, unknown, in stock: no restock",
        [obs(2, 3800, in_stock=True), obs(1, 3800, in_stock=None)],
        obs(0, 3800, in_stock=True),
        [],
    ),
    ("unknown, then in stock", [obs(1, 3800, in_stock=None)], obs(0, 3800, in_stock=True), []),
    ("sold out, then unknown", [obs(1, 3800, in_stock=False)], obs(0, 3800, in_stock=None), []),
    ("still sold out", [obs(1, 3800, in_stock=False)], obs(0, 3800, in_stock=False), []),
    ("first observation, in stock", [], obs(0, 3800, in_stock=True), []),
    (
        "restock and drop at once",
        [obs(1, 3800, in_stock=False)],
        obs(0, 3000, in_stock=True),
        ["price_drop", "back_in_stock"],
    ),
]


@pytest.mark.parametrize(
    ("history", "new", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
)
def test_candidate_types(history: list[Observation], new: Observation, expected: list[str]) -> None:
    assert types(new, history) == expected


def test_no_target_means_no_target_hit() -> None:
    item = ITEM.model_copy(update={"target_price_cents": None})
    assert types(obs(0, 100), [obs(1, 3800)], item) == ["price_drop"]


def test_a_run_with_no_changes_creates_no_candidates() -> None:
    history = [obs(d, 3800, in_stock=True) for d in range(60, 0, -1)]
    assert evaluate(ITEM, obs(0, 3800), history) == []


# --- the numbers on a candidate ----------------------------------------------------


def test_numbers_on_a_candidate_are_exact() -> None:
    # 35 days of history: 38.00, a dip to 29.99, back to 38.00; now 15.20.
    history = [obs(35, 3800), obs(20, 2999), obs(10, 3800), obs(1, 3800)]
    [drop, hit] = evaluate(ITEM, obs(0, 1520), history)
    assert drop == AlertCandidate(
        type="price_drop",
        item_id=1,
        price_cents=1520,
        old_price_cents=3800,
        pct_off=Decimal("60.0"),
        low_90d_cents=2999,
        typical_cents=3800,
    )
    assert hit == AlertCandidate(**(drop.__dict__ | {"type": "target_hit"}))


@pytest.mark.parametrize(
    ("old", "new", "pct"),
    [
        (3800, 1520, "60.0"),
        (6000, 4500, "25.0"),
        (3000, 2001, "33.3"),  # 33.30
        (1000, 999, "0.1"),
        (2000, 1999, "0.1"),  # 0.05 rounds half up
        (3000, 2999, "0.0"),  # 0.033 rounds down
        (999, 1, "99.9"),
    ],
)
def test_pct_off_rounds_half_up_to_one_place(old: int, new: int, pct: str) -> None:
    [candidate, *_] = evaluate(ITEM, obs(0, new), [obs(1, old)])
    assert candidate.pct_off == Decimal(pct)


def test_typical_price_is_a_real_price_for_odd_and_even_counts() -> None:
    odd = [obs(40, 3000), obs(20, 3800), obs(1, 4000)]
    even = [obs(40, 3000), obs(30, 3800), obs(20, 3999), obs(1, 4000)]
    assert evaluate(ITEM, obs(0, 1520), odd)[0].typical_cents == 3800
    assert evaluate(ITEM, obs(0, 1520), even)[0].typical_cents == 3800  # lower middle


def test_only_the_last_90_days_count_for_low_and_typical() -> None:
    history = [obs(120, 500), obs(89, 3800), obs(40, 3600), obs(1, 3700)]
    [candidate, *_] = evaluate(ITEM, obs(0, 1520), history)
    assert (candidate.low_90d_cents, candidate.typical_cents) == (3600, 3700)


@pytest.mark.parametrize(("days", "low"), [(90, 500), (90.001, 3600)])
def test_the_90_day_window_includes_its_first_day(days: float, low: int) -> None:
    [candidate, *_] = evaluate(ITEM, obs(0, 1520), [obs(days, 500), obs(1, 3600)])
    assert candidate.low_90d_cents == low


@pytest.mark.parametrize(("oldest_days", "enough"), [(29.9, False), (30, True)])
def test_typical_price_needs_30_days(oldest_days: float, enough: bool) -> None:
    history = [obs(oldest_days, 3800), obs(1, 3800)]
    [candidate, *_] = evaluate(ITEM, obs(0, 1520), history)
    assert candidate.low_90d_cents == 3800  # the low doesn't need 30 days
    assert (candidate.typical_cents is not None) is enough


def test_first_observation_has_no_old_price_or_history_numbers() -> None:
    [hit] = evaluate(ITEM, obs(0, 1520), [])
    assert (hit.old_price_cents, hit.pct_off, hit.low_90d_cents, hit.typical_cents) == (
        None,
        None,
        None,
        None,
    )


def test_restock_without_a_drop_has_no_pct_off() -> None:
    [restock] = evaluate(ITEM, obs(0, 3800), [obs(1, 3800, in_stock=False)])
    assert (restock.old_price_cents, restock.pct_off) == (3800, None)


# --- input that would give a wrong answer ------------------------------------------


@pytest.mark.parametrize(
    ("history", "new", "message"),
    [
        ([obs(1, 3800), obs(2, 3800)], obs(0, 1520), "oldest first"),
        ([obs(0, 3800)], obs(0, 1520), "before the new observation"),
        ([obs(-1, 3800)], obs(0, 1520), "before the new observation"),
        ([obs(1, 3800, item_id=2)], obs(0, 1520), "history holds item 2"),
        ([obs(1, 3800, currency="USD")], obs(0, 1520), "history is in USD"),
        ([], obs(0, 1520, item_id=2), "observation is for item 2"),
    ],
)
def test_bad_history_is_refused(history: list[Observation], new: Observation, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        evaluate(ITEM, new, history)


def test_unsaved_item_is_refused() -> None:
    with pytest.raises(ValueError, match="not item None"):
        evaluate(ITEM.model_copy(update={"id": None}), obs(0, 1520), [])
