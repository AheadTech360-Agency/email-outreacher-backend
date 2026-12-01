"""services/own_rules.pick_variant (specs/004-sequence-variants research R2): each new lead gets the active variant
furthest below its share of the split, so shares match the split exactly (no luck involved)."""

import pytest

from services.own_rules import pick_variant


def _run(weights: dict[str, int], leads: int, paused: set[str] | None = None, start: dict[str, int] | None = None) -> dict[str, int]:
    assigned = dict.fromkeys(weights, 0) | (start or {})
    for _ in range(leads):
        assigned[pick_variant(weights, assigned, paused or set())] += 1
    return assigned


def test_an_equal_split_is_exact() -> None:
    assert _run({"A": 1, "B": 1}, 40) == {"A": 20, "B": 20}
    assert _run({"A": 1, "B": 1, "C": 1}, 30) == {"A": 10, "B": 10, "C": 10}


def test_a_percent_split_is_followed() -> None:
    assert _run({"A": 70, "B": 30}, 40) == {"A": 28, "B": 12}
    assert _run({"A": 50, "B": 25, "C": 25}, 40) == {"A": 20, "B": 10, "C": 10}


def test_a_tie_goes_to_the_earlier_letter() -> None:
    assert pick_variant({"A": 1, "B": 1}, {"A": 0, "B": 0}, set()) == "A"
    assert pick_variant({"A": 1, "B": 1}, {"A": 1, "B": 0}, set()) == "B"


def test_a_paused_variant_gets_no_one_and_its_share_goes_to_the_rest() -> None:
    got = _run({"A": 50, "B": 25, "C": 25}, 40, paused={"B"})
    assert got["B"] == 0
    assert got in ({"A": 27, "B": 0, "C": 13}, {"A": 26, "B": 0, "C": 14})  # A 2/3, C 1/3 of 40


def test_every_variant_paused_is_an_error() -> None:
    with pytest.raises(ValueError):
        pick_variant({"A": 1, "B": 1}, {"A": 0, "B": 0}, {"A", "B"})


def test_a_variant_added_later_catches_up() -> None:
    got = _run({"A": 1, "B": 1}, 20, start={"A": 10, "B": 0})
    assert got == {"A": 15, "B": 15}
