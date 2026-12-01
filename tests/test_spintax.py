"""services/spintax.py (specs/004-sequence-variants research R1): {a|b} picks one option per email; {{variables}},
lone braces and escaped characters are left alone; malformed spintax is reported with where it is."""

import random
import time

import pytest

from services import spintax as s


def _all(text: str, n: int = 400) -> set[str]:
    rng = random.Random(7)
    return {s.spin(text, rng) for _ in range(n)}


def test_a_flat_group_picks_one_option() -> None:
    assert _all("{Hi|Hello|Hey} Ana") == {"Hi Ana", "Hello Ana", "Hey Ana"}


def test_groups_nest() -> None:
    assert _all("{Quick {idea|thought}|One question}") == {"Quick idea", "Quick thought", "One question"}


def test_variables_are_never_spintax() -> None:
    assert _all("{Hi|Hello} {{firstName}}, {{company|your team}}") == {"Hi {{firstName}}, {{company|your team}}",
                                                                        "Hello {{firstName}}, {{company|your team}}"}


def test_text_without_a_bar_in_braces_is_literal() -> None:
    """A group needs a bar: braces in existing text (codes, {placeholders}) never start varying."""
    for text in ("Use {name} here", "a lone { brace", "and a lone } one", "a|b outside braces", "{}x", "{{x}}", "{a} {b|c"[:3]):
        assert s.check(text) is None, text
        assert _all(text, 5) == {text}, text


def test_escapes_keep_literal_characters() -> None:
    assert _all(r"\{not|spun\} and {a|b}") == {"{not|spun} and a", "{not|spun} and b"}
    assert _all(r"{a\|b|c}") == {"a|b", "c"}


def test_an_empty_option_is_allowed() -> None:
    assert _all("Thanks{!|}") == {"Thanks!", "Thanks"}


@pytest.mark.parametrize(("text", "words"), [
    ("Hi {Ana|Ben", "never closed"),
    ("Hi {Ana|{Ben|Cy}", "never closed"),
    ("Hi {Ana {x|y}", None),  # the outer { has no bar: literal; the inner group is fine
    ("{|}", None),            # two empty options: allowed (picks nothing)
])  # fmt: skip
def test_malformed_spintax_is_reported(text: str, words: str | None) -> None:
    error = s.check(text)
    if words is None:
        assert error is None
    else:
        assert error is not None and words in error


def test_versions_multiply_and_add() -> None:
    assert s.versions("plain") == 1
    assert s.versions("{a|b|c}") == 3
    assert s.versions("{a|b} {c|d|e}") == 6
    assert s.versions("{a {x|y}|b}") == 3
    assert s.versions("{a|b|c|d|e|f|g|h|i|j}" * 5) == 10_000  # capped


def test_spin_is_reproducible_with_a_seed_and_reaches_every_option() -> None:
    text = "{a|b|c|d}"
    assert s.spin(text, random.Random(1)) == s.spin(text, random.Random(1))
    assert _all(text) == {"a", "b", "c", "d"}


def test_spin_refuses_malformed_text() -> None:
    with pytest.raises(s.SpintaxError):
        s.spin("{a|b", random.Random(1))


def test_20_kb_is_fast() -> None:
    text = ("{Hi|Hello} {{firstName}}, {quick {idea|thought}|one question} about {{company}}. " * 250)[:20_000]
    start = time.perf_counter()
    s.check(text)
    s.versions(text)
    s.spin(text, random.Random(3))
    assert time.perf_counter() - start < 0.05
