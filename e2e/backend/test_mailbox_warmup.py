"""specs/006-mailbox-panel US4 (FR-013–FR-015): a warming mailbox's Warm-up tab and status.

Live: two warming mailboxes trade their day's warm-up mail (target 3 on day one), so the panel's today matches the
list and the status is Too early. Seeded (warm-up records written as the warmer writes them, since reaching these
would take days of warming): Needs review and Ready, failures, and the 30-day chart. No ramp: a mailbox warms at its
full target from day one (user decision 2026-12-03).
"""

from datetime import UTC, datetime, time, timedelta

from conftest import add_sender, align_days, execute, mailbox_panel, ok, seed_warmup
from harness.ticks import run_warm

W1, W2 = "warm1@coldbrew.test", "warm2@coldbrew.test"


def _warming(api, target: int = 20) -> tuple[dict, dict]:
    return (add_sender(api, W1, pool="warming", warmup_daily_target=target, warmup_reply_percent=0),
            add_sender(api, W2, pool="warming", warmup_daily_target=target, warmup_reply_percent=0))  # fmt: skip


def _started(address: str, days_ago: int) -> None:
    execute("update outreach.eo_sender_accounts set warmup_started_at = now() - make_interval(days => :d) - interval '1 hour' "
            "where from_email = :a", d=days_ago, a=address)  # fmt: skip


def _listed(api) -> dict[str, dict]:
    return {s["fromEmail"]: s for s in ok(api.get("/senders"))}


def test_a_live_day_of_warm_up(api, clock) -> None:
    w1, _ = _warming(api, target=3)
    clock.set(datetime.combine((clock.now + timedelta(days=1)).date(), time(18, 0), UTC))
    for hour in range(6):  # 18:00 … 23:00, hourly: the warmer reaches the day's target in the last ticks
        run_warm(clock.now, tick_minutes=60)
        if hour < 5:
            clock.advance(hours=1)  # not past midnight: align_days moves that day onto today
    align_days(clock)
    warm = mailbox_panel(api, w1["id"])["warmup"]
    listed = _listed(api)[W1]
    assert (warm["sentToday"], warm["targetToday"], warm["dailyTarget"]) == (3, 3, 3)
    assert (warm["sentToday"], warm["targetToday"]) == (listed["warmupSentToday"], listed["warmupTargetToday"])
    assert warm["received7d"] == listed["warmupReceived7d"] == 3
    assert warm["status"] == listed["warmupStatus"] == "too_early"
    assert mailbox_panel(api, w1["id"])["capacity"] == {"pool": "warming", "day": datetime.now(UTC).date().isoformat(), "sent": 3, "target": 3}


def test_heavy_spam_needs_review(api) -> None:
    w1, _ = _warming(api)
    _started(W1, 30)
    day = datetime.now(UTC) - timedelta(days=1)
    seed_warmup(W2, W1, sent_at=day, landed_in="inbox", count=14)
    seed_warmup(W2, W1, sent_at=day, landed_in="spam", rescued=True, count=6)
    warm = mailbox_panel(api, w1["id"])["warmup"]
    assert (warm["received7d"], warm["inbox7d"], warm["spam7d"], warm["rescued7d"]) == (20, 14, 6, 6)
    assert warm["status"] == _listed(api)[W1]["warmupStatus"] == "needs_review"


def test_a_new_mailbox_warms_at_its_full_target_from_day_one(api) -> None:
    w1, _ = _warming(api)
    _started(W1, 0)  # its first day: the 20 set, not a ramp from 3
    assert _listed(api)[W1]["warmupTargetToday"] == 20
    seed_warmup(W2, W1, sent_at=datetime.now(UTC) - timedelta(days=1), landed_in="inbox", replied=True, count=12)
    warm = mailbox_panel(api, w1["id"])["warmup"]
    assert (warm["targetToday"], warm["dailyTarget"], warm["daysLeft"]) == (20, 20, 0)
    assert (warm["received7d"], warm["replied7d"], warm["status"]) == (12, 12, "ready")


def test_good_placement_is_ready(api) -> None:
    w1, _ = _warming(api)
    _started(W1, 30)
    seed_warmup(W2, W1, sent_at=datetime.now(UTC) - timedelta(days=2), landed_in="inbox", count=18)
    seed_warmup(W2, W1, sent_at=datetime.now(UTC) - timedelta(days=2), landed_in="spam", count=2)
    warm = mailbox_panel(api, w1["id"])["warmup"]
    assert (warm["targetToday"], warm["daysLeft"], warm["status"]) == (20, 0, "ready")
    assert _listed(api)[W1]["warmupStatus"] == "ready"


def test_failures_and_the_30_day_chart(api) -> None:
    w1, _ = _warming(api)
    now = datetime.now(UTC)
    seed_warmup(W1, W2, sent_at=now - timedelta(days=3), status="failed", error="SMTP: the server refused the connection.", count=2)
    seed_warmup(W1, W2, sent_at=now - timedelta(days=40), status="failed", error="An old failure.")
    seed_warmup(W1, W2, sent_at=now - timedelta(days=1), landed_in="inbox", count=4)
    seed_warmup(W2, W1, sent_at=now - timedelta(days=1), landed_in="inbox", count=5)
    warm = mailbox_panel(api, w1["id"])["warmup"]
    assert warm["failures30d"] == 2
    assert warm["lastFailure"]["error"] == "SMTP: the server refused the connection."
    today = now.date()
    assert [d["day"] for d in warm["daily"]] == [(today - timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    by_day = {d["day"]: (d["sent"], d["received"]) for d in warm["daily"]}
    assert by_day[(today - timedelta(days=1)).isoformat()] == (4, 5)
    assert sum(s for s, _ in by_day.values()) == 4 and sum(r for _, r in by_day.values()) == 5


def test_a_sending_mailbox_has_no_warm_up(api) -> None:
    sender = add_sender(api, "send1@coldbrew.test")
    assert mailbox_panel(api, sender["id"])["warmup"] is None
    assert _listed(api)["send1@coldbrew.test"]["warmupStatus"] is None
