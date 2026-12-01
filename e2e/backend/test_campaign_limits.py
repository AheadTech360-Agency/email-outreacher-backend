"""specs/002-sending-rules US5 (FR-020–FR-024): a campaign's own daily limit, per-weekday hours and send delay, and the
capacity the settings allow. (That an old-shape schedule sends exactly as before is the Phase 0 window tests, unchanged.)"""

from datetime import UTC, datetime, time, timedelta

from conftest import FIRST_STEP, add_sender, enroll, execute, follow_up, make_campaign, next_due, ok
from harness import fixtures, mail
from harness.ticks import run_send

SENDER = "send1@coldbrew.test"
KEYS = ["lead1", "lead2", "lead3", "lead4"]


def _at(clock, day, at: time):
    return clock.set(max(clock.now, datetime.combine(day, at, UTC)))


def _next_weekday(clock, weekday: int):
    """The next date (after today) that is `weekday` (1 = Monday … 7 = Sunday)."""
    d = clock.now.date() + timedelta(days=1)
    while d.isoweekday() != weekday:
        d += timedelta(days=1)
    return d


def _due_now(clock, campaign_id: str) -> None:
    execute("update outreach.eo_enrollments set next_run_at = :t where sequence_id = :c and status = 'active'",
            t=clock.now - timedelta(minutes=1), c=campaign_id)  # fmt: skip


def _delivered(keys=KEYS) -> int:
    return sum(len(mail.messages(fixtures.LEADS[k].email)) for k in keys)


def _passes(clock, count: int = 6, every: int = 16) -> int:
    sent = 0
    for _ in range(count):
        sent += run_send(clock.now)["sent"]
        clock.advance(minutes=every)
    return sent


def test_the_campaign_daily_limit_counts_every_email(api, clock) -> None:
    add_sender(api, SENDER, daily_limit=30)
    campaign = make_campaign(api, [FIRST_STEP, follow_up(1)], rules={"dailyLimit": 2, "stopCompany": False})
    enroll(api, campaign["id"], KEYS)
    day1 = clock.now.date() + timedelta(days=1)
    _at(clock, day1, time(0, 30))
    _due_now(clock, campaign["id"])
    assert _passes(clock) == 2  # day 1: two first emails, though the mailbox has room for 30
    _at(clock, day1 + timedelta(days=1), time(0, 30))
    _due_now(clock, campaign["id"])  # day 2: two first emails and two follow-ups are due
    assert _passes(clock) == 2  # still two: follow-ups count toward the limit
    assert _delivered() == 4


def test_each_weekday_has_its_own_hours(api, clock) -> None:
    add_sender(api, SENDER)
    hours = {"timezone": "UTC", "hours": {"1": {"start": "08:00", "end": "12:00"}, "2": {"start": "13:00", "end": "17:00"}}}
    campaign = make_campaign(api, [FIRST_STEP], schedule=hours, rules={"stopCompany": False})
    enroll(api, campaign["id"], ["lead1"])

    tuesday = _next_weekday(clock, 2)
    _at(clock, tuesday, time(10, 0))  # Tuesday 10:00: Monday's hours, not Tuesday's
    _due_now(clock, campaign["id"])
    assert run_send(clock.now)["sent"] == 0
    moved = next_due(campaign["id"]).astimezone(UTC)
    assert moved.date() == tuesday and time(13, 0) <= moved.time() < time(17, 0)  # into Tuesday's own window
    clock.set(moved)
    assert run_send(clock.now)["sent"] == 1


def test_a_day_that_is_off_sends_nothing(api, clock) -> None:
    add_sender(api, SENDER)
    hours = {"timezone": "UTC", "hours": {"1": {"start": "08:00", "end": "17:00"}}}  # Mondays only
    campaign = make_campaign(api, [FIRST_STEP], schedule=hours, rules={"stopCompany": False})
    enroll(api, campaign["id"], ["lead1"])
    wednesday = _next_weekday(clock, 3)
    _at(clock, wednesday, time(10, 0))
    _due_now(clock, campaign["id"])
    assert run_send(clock.now)["sent"] == 0
    moved = next_due(campaign["id"]).astimezone(UTC)
    assert moved.isoweekday() == 1 and time(8, 0) <= moved.time() < time(17, 0)
    assert _delivered(["lead1"]) == 0


def test_the_campaign_send_delay(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP], rules={"minGapMinutes": 30, "maxGapMinutes": 40, "stopCompany": False})
    enroll(api, campaign["id"], ["lead1", "lead2"])
    # The gap is measured from when the last email really went out (a database time): keep the clock at real time.
    clock.catch_up()
    _due_now(clock, campaign["id"])
    assert run_send(clock.now)["sent"] == 1
    assert run_send(clock.advance(minutes=20))["sent"] == 0  # 20 minutes: inside the campaign's 30–40
    assert run_send(clock.advance(minutes=21))["sent"] == 1  # 41 minutes: past the longest


def test_capacity_shows_what_the_settings_allow(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test", daily_limit=30)
    add_sender(api, "send2@coldbrew.test", daily_limit=10)
    hours = {"timezone": "UTC", "hours": {"1": {"start": "08:00", "end": "18:00"}, "2": {"start": "08:00", "end": "12:00"}}}
    campaign = make_campaign(api, [FIRST_STEP], schedule=hours, activate=False,
                             rules={"minGapMinutes": 30, "maxGapMinutes": 40, "dailyLimit": 25})  # fmt: skip
    cap = ok(api.get(f"/campaigns/{campaign['id']}"))["capacity"]
    # The longest day (10 h = 600 min) over the average delay (35 min) = 17 per mailbox; send2's own limit caps it at 10.
    assert cap == {"perMailboxPerDay": 17, "mailboxes": 2, "perDay": 27, "windowHours": 10.0, "dailyLimit": 25}
