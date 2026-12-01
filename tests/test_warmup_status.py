"""specs/006-mailbox-panel T004 (research R4): a warming mailbox's status and the days left on its ramp, from what
warm-up already records. No database: pure functions."""

from services.analytics import warmup_days_left, warmup_status


def test_too_few_received_is_too_early_even_at_no_inbox() -> None:
    assert warmup_status(received=9, inbox=0, spam=9, target_today=20, daily_target=20) == "too_early"
    assert warmup_status(received=0, inbox=0, spam=0, target_today=3, daily_target=20) == "too_early"


def test_placement_under_80_percent_needs_review_even_while_ramping() -> None:
    assert warmup_status(received=20, inbox=14, spam=6, target_today=20, daily_target=20) == "needs_review"
    assert warmup_status(received=20, inbox=14, spam=6, target_today=7, daily_target=20) == "needs_review"


def test_good_placement_below_the_full_target_is_ramping() -> None:
    assert warmup_status(received=12, inbox=12, spam=0, target_today=7, daily_target=20) == "ramping"


def test_good_placement_at_the_full_target_is_ready() -> None:
    assert warmup_status(received=25, inbox=22, spam=3, target_today=20, daily_target=20) == "ready"


def test_exactly_80_percent_is_not_needs_review() -> None:
    assert warmup_status(received=10, inbox=8, spam=2, target_today=20, daily_target=20) == "ready"
    assert warmup_status(received=10, inbox=8, spam=2, target_today=7, daily_target=20) == "ramping"


def test_received_but_not_yet_placed_counts_as_inbox_unknown() -> None:
    # Received mail whose landing isn't known yet doesn't count against placement.
    assert warmup_status(received=12, inbox=0, spam=0, target_today=20, daily_target=20) == "ready"


def test_days_left_on_the_ramp() -> None:
    assert warmup_days_left(target_today=7, daily_target=20, ramp_per_day=2) == 7
    assert warmup_days_left(target_today=20, daily_target=20, ramp_per_day=2) == 0
    assert warmup_days_left(target_today=19, daily_target=20, ramp_per_day=2) == 1
    assert warmup_days_left(target_today=5, daily_target=20, ramp_per_day=0) == 0  # no ramp: never gets there by itself
