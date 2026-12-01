"""US2 scenarios 4–5, FR-017: per-mailbox and per-workspace daily limits, the gap between one mailbox's sends, the send
window, and the pause switch."""

from datetime import UTC, datetime, time, timedelta

from conftest import FIRST_STEP, add_sender, enroll, execute, make_campaign, next_due, query, set_settings
from harness import fixtures, mail
from harness.ticks import run_send


def _day_after(clock, at: time):
    """Move the test clock to `at` (UTC) on the next day: every enrollment made today is due by then."""
    tomorrow = (clock.now + timedelta(days=1)).date()
    return clock.set(datetime.combine(tomorrow, at, UTC))


def _passes(clock, count: int, every_minutes: int = 16) -> int:
    sent = 0
    for _ in range(count):
        sent += run_send(clock.now)["sent"]
        clock.advance(minutes=every_minutes)
    return sent


def _delivered(keys: list[str]) -> int:
    return sum(len(mail.messages(fixtures.LEADS[k].email)) for k in keys)


def test_a_mailbox_never_sends_past_its_daily_limit(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test", daily_limit=1)
    campaign = make_campaign(api, [FIRST_STEP])
    enroll(api, campaign["id"], ["lead1", "lead2", "lead3"])

    _day_after(clock, time(0, 30))
    assert _passes(clock, 6) == 1  # one a day, however many passes run (00:30 to 02:00)
    _day_after(clock, time(0, 30))
    assert _passes(clock, 6) == 1  # and one more the next day
    assert _delivered(["lead1", "lead2", "lead3"]) == 2


def test_the_workspace_cap_holds_across_mailboxes(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    add_sender(api, "send2@coldbrew.test")
    set_settings(api, workspaceDailyCap=2)
    campaign = make_campaign(api, [FIRST_STEP])
    assert enroll(api, campaign["id"], ["lead1", "lead2", "lead3", "lead4"])["added"] == 4

    _day_after(clock, time(0, 30))
    assert _passes(clock, 6) == 2
    assert _delivered(["lead1", "lead2", "lead3", "lead4"]) == 2


def test_one_mailbox_waits_between_sends(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    set_settings(api, minGapMinutes=5, maxGapMinutes=15)
    campaign = make_campaign(api, [FIRST_STEP])
    enroll(api, campaign["id"], ["lead1", "lead2"])
    # The gap is measured from when the last email really went out (a database time), so this test keeps the clock at
    # real time and makes both leads due now instead of moving the clock ahead (research R6).
    clock.catch_up()
    execute("update outreach.eo_enrollments set next_run_at = :t where sequence_id = :c", t=clock.now, c=campaign["id"])

    assert run_send(clock.now)["sent"] == 1
    assert run_send(clock.advance(minutes=1))["sent"] == 0  # inside the gap
    assert run_send(clock.advance(minutes=16))["sent"] == 1  # past the longest gap


def test_nothing_is_sent_outside_the_window_and_the_send_moves_into_it(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    window = {"timezone": "UTC", "start": "10:00", "end": "11:00", "days": [1, 2, 3, 4, 5, 6, 7]}
    campaign = make_campaign(api, [FIRST_STEP], schedule=window)
    enroll(api, campaign["id"], ["lead1"])

    due = next_due(campaign["id"])
    clock.set(max(clock.now, due + timedelta(hours=2)))  # due, but now it's past 11:00: outside the window
    assert run_send(clock.now)["sent"] == 0
    moved = next_due(campaign["id"])
    assert moved > clock.now
    assert time(10, 0) <= moved.astimezone(UTC).time() < time(11, 0)
    assert _delivered(["lead1"]) == 0


def test_the_pause_switch_stops_every_send(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP])
    enroll(api, campaign["id"], ["lead1"])
    set_settings(api, sendingPaused=True)

    _day_after(clock, time(0, 30))
    assert _passes(clock, 3) == 0
    assert _delivered(["lead1"]) == 0
    assert query("select count(*) as n from outreach.eo_step_runs")[0]["n"] == 0
