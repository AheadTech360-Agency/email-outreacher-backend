"""specs/007-warm-while-sending T003 (research R1): which mailboxes take part in warm-up. No database."""

from types import SimpleNamespace

import pytest

from services.warmup import takes_part


def _box(pool: str, status: str = "ok", on: bool = False):
    return SimpleNamespace(pool=pool, status=status, warm_while_sending=on)


def test_a_connected_warming_mailbox_takes_part() -> None:
    assert takes_part(_box("warming"))
    assert takes_part(_box("warming", on=True))


def test_a_sending_mailbox_takes_part_only_with_the_switch_on() -> None:
    assert takes_part(_box("sending", on=True))
    assert not takes_part(_box("sending", on=False))


@pytest.mark.parametrize("status", ["failed", "paused", "untested"])
def test_a_mailbox_that_isnt_connected_never_takes_part(status: str) -> None:
    assert not takes_part(_box("warming", status=status))
    assert not takes_part(_box("sending", status=status, on=True))
