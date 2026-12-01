"""specs/002-sending-rules US4 (FR-018, FR-019): when a mailbox can't send everything that's due, the campaign's send
priority decides what goes first. Day 1: email 1 to A and B. Day 3: A's and B's follow-ups are due, and so are the first
emails of C, D and E (enrolled later), but the mailbox can send only 2 a day."""

from datetime import UTC, datetime, time, timedelta

import pytest

from conftest import FIRST_STEP, add_sender, enroll, execute, follow_up, make_campaign, send_rounds
from harness import fixtures, mail
from harness.ticks import run_send

SENDER = "send1@coldbrew.test"
EARLY, LATE = ["lead1", "lead2"], ["lead3", "lead4", "lead5"]


def _day(clock, days_after: int, at: time = time(0, 30)):
    return clock.set(datetime.combine((clock.now + timedelta(days=days_after)).date(), at, UTC))


def _passes(clock, count: int = 6) -> int:
    sent = 0
    for _ in range(count):
        sent += run_send(clock.now)["sent"]
        clock.advance(minutes=16)
    return sent


def _count(keys: list[str]) -> dict[str, int]:
    return {k: len(mail.messages(fixtures.LEADS[k].email)) for k in keys}


def _setup(api, clock, priority: str, daily_limit: int = 2) -> dict:
    add_sender(api, SENDER, daily_limit=daily_limit)
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)], rules={"sendPriority": priority, "stopCompany": False})
    enroll(api, campaign["id"], EARLY)
    send_rounds(clock, 2, campaign_id=campaign["id"])  # day 1: email 1 to A and B
    enroll(api, campaign["id"], LATE)
    _day(clock, 2)  # day 3, 00:30 UTC: everything is due
    execute("update outreach.eo_enrollments set next_run_at = :t where sequence_id = :c and status = 'active'",
            t=clock.now - timedelta(minutes=1), c=campaign["id"])  # fmt: skip
    return campaign


def test_follow_ups_go_first_by_default(api, clock) -> None:
    _setup(api, clock, "followups")
    assert _passes(clock) == 2  # the mailbox's daily limit
    assert _count(EARLY) == {"lead1": 2, "lead2": 2}  # both follow-ups went
    assert _count(LATE) == {"lead3": 0, "lead4": 0, "lead5": 0}


def test_new_leads_first(api, clock) -> None:
    _setup(api, clock, "new_first")
    assert _passes(clock) == 2
    assert sum(_count(LATE).values()) == 2  # two first emails went
    assert _count(EARLY) == {"lead1": 1, "lead2": 1}  # the follow-ups waited


def test_with_room_for_everything_everything_due_goes(api, clock) -> None:
    _setup(api, clock, "followups", daily_limit=10)
    assert _passes(clock, 8) == 5
    assert _count(EARLY) == {"lead1": 2, "lead2": 2}
    assert _count(LATE) == {"lead3": 1, "lead4": 1, "lead5": 1}


@pytest.mark.parametrize("priority", ["followups", "new_first"])
def test_what_waited_goes_on_the_next_day_and_nothing_twice(api, clock, priority) -> None:
    _setup(api, clock, priority)
    _passes(clock)
    _day(clock, 1)  # day 4
    assert _passes(clock) == 2
    _day(clock, 1)  # day 5
    _passes(clock)
    counts = _count(EARLY + LATE)
    assert all(n <= 2 for n in counts.values()), counts  # never more than the campaign's two emails
    assert counts["lead1"] == 2 and counts["lead2"] == 2  # follow-ups all went by now
    assert all(counts[k] >= 1 for k in LATE), counts  # and every first email (some follow-ups may have started too)
