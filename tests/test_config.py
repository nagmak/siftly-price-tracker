"""tracker/config.py: the committed config files, and every validation error."""

from pathlib import Path

import pytest

from tracker.config import ConfigError, Store, config_dir, load_stores, load_watchlist
from tracker.models import Item

STORES = {
    "gymshark": Store(
        name="gymshark",
        adapter="gymshark",
        domain="ca.gymshark.com",
        currency="CAD",
        delay_seconds=5,
    ),
}
REPO_CONFIG = Path(__file__).resolve().parent.parent / "config"
SHORTS = "https://ca.gymshark.com/products/gymshark-light-hold-shorts-gs-black"
VALID_STORE = "adapter: shopify, domain: shop.example.ca, currency: CAD, delay_seconds: 5"


def write(tmp_path: Path, text: str, name: str = "watchlist.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def load_one(tmp_path: Path, fields: str, url: str = SHORTS) -> Item:
    [item] = load_watchlist(write(tmp_path, f"- {{store: gymshark, url: {url}{fields}}}"), STORES)
    return item


def watchlist_error(tmp_path: Path, text: str) -> str:
    with pytest.raises(ConfigError) as exc:
        load_watchlist(write(tmp_path, text), STORES)
    return str(exc.value)


def stores_error(tmp_path: Path, text: str) -> tuple[Path, str]:
    path = write(tmp_path, text, "stores.yaml")
    with pytest.raises(ConfigError) as exc:
        load_stores(path)
    return path, str(exc.value)


# --- the committed files ---------------------------------------------------


def test_committed_stores_file_is_valid() -> None:
    stores = load_stores(REPO_CONFIG / "stores.yaml")
    assert {name: s.domain for name, s in stores.items()} == {
        "gymshark": "ca.gymshark.com",
        "alphalete": "alphaleteathletics.ca",
    }
    assert {s.currency for s in stores.values()} == {"CAD"}
    assert {s.adapter for s in stores.values()} == {"gymshark", "shopify"}


def test_committed_example_watchlist_is_valid() -> None:
    stores = load_stores(REPO_CONFIG / "stores.yaml")
    items = load_watchlist(REPO_CONFIG / "watchlist.example.yaml", stores)
    assert [(i.store, i.handle, i.size, i.target_price_cents) for i in items] == [
        ("gymshark", "gymshark-light-hold-shorts-gs-black", "s", 2000),
        ("alphalete", "womens-sol-flow-bra-lt-khaki", "m", None),
    ]


def test_real_watchlist_is_gitignored() -> None:
    ignored = (REPO_CONFIG.parent / ".gitignore").read_text().splitlines()
    assert "config/watchlist.yaml" in ignored


# --- watchlist parsing -----------------------------------------------------


@pytest.mark.parametrize(
    ("price", "cents"), [("19.99", 1999), ("15", 1500), ("21474836.47", 2147483647)]
)
def test_target_price_converts_to_exact_cents(tmp_path: Path, price: str, cents: int) -> None:
    assert load_one(tmp_path, f", target_price: {price}").target_price_cents == cents


def test_trailing_slash_and_optional_fields(tmp_path: Path) -> None:
    item = load_one(tmp_path, "", url=f"{SHORTS}/")
    assert (item.handle, item.size, item.colour, item.target_price_cents) == (
        "gymshark-light-hold-shorts-gs-black",
        None,
        None,
        None,
    )


def test_mixed_case_url_is_accepted(tmp_path: Path) -> None:
    url = "https://CA.Gymshark.com/products/Gymshark-Light-Hold-Shorts"
    item = load_one(tmp_path, "", url=url)
    assert (item.handle, item.url) == ("gymshark-light-hold-shorts", url)


@pytest.mark.parametrize(
    ("fields", "size", "colour"),
    [(", size: ' XL ', colour: ' Black'", "xl", "black"), (", size: 32", "32", None)],
)
def test_size_and_colour_become_trimmed_casefolded_text(
    tmp_path: Path, fields: str, size: str, colour: str | None
) -> None:
    item = load_one(tmp_path, fields)
    assert (item.size, item.colour) == (size, colour)


@pytest.mark.parametrize("text", ["", "# - store: gymshark\n", "[]"])
def test_empty_watchlist_watches_nothing(tmp_path: Path, text: str) -> None:
    assert load_watchlist(write(tmp_path, text), STORES) == []


def test_merge_keys_reuse_an_entry(tmp_path: Path) -> None:
    text = f"- &shorts {{store: gymshark, url: {SHORTS}, size: S}}\n- {{<<: *shorts, size: M}}\n"
    assert [i.size for i in load_watchlist(write(tmp_path, text), STORES)] == ["s", "m"]


# --- watchlist validation errors -------------------------------------------


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ("{store: gymshark, url: https://gymshark.com/products/x}", "url host 'gymshark.com'"),
        ("{store: gymshark, url: http://ca.gymshark.com/products/x}", "url: must be an https"),
        (
            "{store: gymshark, url: 'https://ca.gymshark.com:8443/products/x'}",
            "url host 'ca.gymshark.com:8443'",
        ),
        (
            "{store: gymshark, url: 'https://u:p@ca.gymshark.com/products/x'}",
            "url host 'u:p@ca.gymshark.com'",
        ),
        ("{store: gymshark, url: 'https://[::1/products/x'}", "url: Invalid IPv6 URL"),
        (
            "{store: gymshark, url: https://ca.gymshark.com/collections/sale}",
            "url must be a product",
        ),
        (f"{{store: gymshark, url: '{SHORTS}?variant=1'}}", "url must be a product"),
        (
            "{store: gymshark, url: https://ca.gymshark.com/products/K}",
            "url must be a product",
        ),
        (
            f"{{store: gymshark, url: {SHORTS}, target_price: -1}}",
            "target_price: Input should be greater than 0",
        ),
        (
            f"{{store: gymshark, url: {SHORTS}, target_price: 19.999}}",
            "target_price: Decimal input should have no more than 2",
        ),
        (
            f"{{store: gymshark, url: {SHORTS}, target_price: 21474836.48}}",
            "target_price: Input should be less than or equal to 21474836.47",
        ),
        (
            f"{{store: gymshark, url: {SHORTS}, target_price: true}}",
            "target_price: Value error, must be a price",
        ),
        (f"{{store: gymshark, url: {SHORTS}, size: ''}}", "size: String should have at least 1"),
        (f"{{store: gymshark, url: {SHORTS}, colour: no}}", "colour: Value error, must be text"),
        (
            f"{{store: gymshark, url: {SHORTS}, colur: black}}",
            "colur: Extra inputs are not permitted",
        ),
        ("just a string", "expected store, url and optional size/colour/target_price"),
    ],
)
def test_watchlist_errors_name_file_item_and_problem(
    tmp_path: Path, entry: str, problem: str
) -> None:
    message = watchlist_error(tmp_path, f"- {{store: gymshark, url: {SHORTS}}}\n- {entry}\n")
    assert message.startswith(f"{tmp_path / 'watchlist.yaml'}: item 2 (")
    assert f"): {problem}" in message  # the problem comes right after the item label


@pytest.mark.parametrize("second", ["S", "s", "' S '"])
def test_duplicate_variant_ignores_case_and_spaces(tmp_path: Path, second: str) -> None:
    message = watchlist_error(
        tmp_path,
        f"- {{store: gymshark, url: {SHORTS}, size: S}}\n"
        f"- {{store: gymshark, url: {SHORTS}, size: {second}}}\n",
    )
    assert "item 2" in message and "same product and variant as item 1" in message


@pytest.mark.parametrize(
    ("url", "label"), [('"line one\\nline two"', "url not shown"), ("null", "no url")]
)
def test_item_label_is_one_short_line(tmp_path: Path, url: str, label: str) -> None:
    message = watchlist_error(tmp_path, f"- {{store: gymshark, url: {url}}}\n")
    assert message.startswith(f"{tmp_path / 'watchlist.yaml'}: item 1 ({label}): url")
    assert "\n" not in message


def test_unknown_store_hint_only_for_default_stores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFTLY_CONFIG_DIR", str(REPO_CONFIG))
    text = f"- {{store: lululemon, url: {SHORTS}}}\n"
    assert "see stores.yaml" not in watchlist_error(tmp_path, text)
    with pytest.raises(ConfigError, match=r"unknown store 'lululemon' \(see stores\.yaml\)"):
        load_watchlist(write(tmp_path, text))


def test_all_problems_reported_at_once(tmp_path: Path) -> None:
    message = watchlist_error(
        tmp_path, "- {store: nope, url: https://x.test/products/a}\n- {store: gymshark}\n"
    )
    assert "item 1" in message and "item 2" in message


@pytest.mark.parametrize(
    ("text", "problem"),
    [("store: gymshark", "expected a list"), ("- [unclosed", "not valid YAML")],
)
def test_watchlist_file_level_errors(tmp_path: Path, text: str, problem: str) -> None:
    assert problem in watchlist_error(tmp_path, text)


@pytest.mark.parametrize("kind", ["directory", "utf16"])
def test_unreadable_watchlist_is_a_config_error(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "watchlist.yaml"
    if kind == "directory":
        path.mkdir()
    else:
        path.write_text(f"- {{store: gymshark, url: {SHORTS}}}", encoding="utf-16")
    with pytest.raises(ConfigError, match=r"watchlist\.yaml: cannot read"):
        load_watchlist(path, STORES)


def test_missing_watchlist_points_to_example(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="watchlist.example.yaml"):
        load_watchlist(tmp_path / "watchlist.yaml", STORES)


def test_config_dir_is_cwd_config_unless_overridden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SIFTLY_CONFIG_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    write(tmp_path / "config", f"- {{store: gymshark, url: {SHORTS}}}\n")
    assert config_dir().resolve() == (tmp_path / "config").resolve()
    assert len(load_watchlist(stores=STORES)) == 1

    monkeypatch.setenv("SIFTLY_CONFIG_DIR", str(REPO_CONFIG))
    assert set(load_stores()) == {"gymshark", "alphalete"}


# --- stores validation errors ----------------------------------------------


@pytest.mark.parametrize(
    ("override", "problem"),
    [
        ("delay_seconds: 1", "delay_seconds"),
        ("delay_seconds: .inf", "delay_seconds"),
        ("adapter: magic", "adapter"),
        ("domain: Shop.Example.CA", "domain"),
        ("region: ca", "region"),
        ("name: other", "name: not allowed"),
    ],
)
def test_store_errors_name_file_store_and_problem(
    tmp_path: Path, override: str, problem: str
) -> None:
    key = override.split(":")[0]
    fields = [f for f in VALID_STORE.split(", ") if not f.startswith(f"{key}:")] + [override]
    path, message = stores_error(tmp_path, f"shop: {{{', '.join(fields)}}}\n")
    assert message.startswith(f"{path}: store 'shop': {problem}")


@pytest.mark.parametrize(
    ("key", "shown"), [("on", "True"), ("Shop", "'Shop'"), ('"shop\\n"', "'shop\\n'")]
)
def test_store_key_must_be_a_plain_name(tmp_path: Path, key: str, shown: str) -> None:
    path, message = stores_error(tmp_path, f"{key}: {{{VALID_STORE}}}\n")
    assert message.startswith(f"{path}: store {shown}: name: must be lowercase")


def test_duplicate_store_is_an_error(tmp_path: Path) -> None:
    store = f"{{{VALID_STORE}}}"
    _, message = stores_error(tmp_path, f"shop: {store}\nshop: {store}\n")
    assert "not valid YAML" in message and "duplicate key 'shop'" in message


@pytest.mark.parametrize("text", ["[]", "shop: not-a-mapping"])
def test_stores_file_shape_errors(tmp_path: Path, text: str) -> None:
    stores_error(tmp_path, text)
