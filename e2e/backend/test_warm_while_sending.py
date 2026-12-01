"""specs/007-warm-while-sending US1, US2, US5 (FR-001–FR-006): a sending mailbox that keeps warming while it sends.

send1 sends campaigns (limit 5). warm1 and warm2 are warming mailboxes, 10 days into their ramp (target 6). With
send1's switch on (warm-up target 3), one day of hourly warm ticks (18:00–23:00 UTC, where the warmer reaches its
target exactly) runs alongside the campaign's sends. Reply percent is 0, so every warm-up email counted is one the
warmer started.
"""

from datetime import UTC, datetime, time, timedelta

from conftest import FIRST_STEP, add_sender, due_now, enroll, execute, fast_rules, make_campaign, ok, query
from harness.ticks import run_read, run_send, run_warm

S1, W1, W2 = "send1@coldbrew.test", "warm1@coldbrew.test", "warm2@coldbrew.test"
LEADS = ["lead1", "lead2", "lead3", "lead4", "lead5"]


def _switch(api, sender_id: str, on: bool):
    return api.patch(f"/senders/{sender_id}/warm-while-sending", json={"on": on})


def _warming_partners(api) -> None:
    for box in (W1, W2):
        add_sender(api, box, pool="warming", warmup_daily_target=6, warmup_reply_percent=0)
    execute("update outreach.eo_sender_accounts set warmup_started_at = now() - interval '10 days' where pool = 'warming'")


def _warm_day(clock, campaign: dict | None = None) -> None:
    """Hourly warm ticks 18:00–23:00 UTC tomorrow; the campaign (if any) sends in the first hour, between them."""
    clock.set(datetime.combine((clock.now + timedelta(days=1)).date(), time(18, 0), UTC))
    for hour in range(18, 24):
        clock.set(datetime.combine(clock.now.date(), time(hour, 0), UTC))
        run_warm(clock.now, tick_minutes=60)
        if campaign is not None and hour == 18:
            due_now(clock, campaign["id"])
            for _ in range(7):
                run_send(clock.advance(minutes=2))


def _warm(sql_where: str, **params) -> int:
    return query("select count(*) as n from outreach.eo_warmup_messages w join outreach.eo_sender_accounts f on f.id = w.from_account_id "
                 "join outreach.eo_sender_accounts t on t.id = w.to_account_id where w.status = 'sent' and " + sql_where, **params)[0]["n"]  # fmt: skip


def test_off_by_default_and_who_can_change_it(api, sales_api) -> None:
    s1 = add_sender(api, S1)
    w1 = add_sender(api, W1, pool="warming")
    assert s1["warmWhileSending"] is False
    assert {s["fromEmail"]: s["warmWhileSending"] for s in ok(sales_api.get("/senders"))} == {S1: False, W1: False}
    assert _switch(sales_api, s1["id"], True).status_code == 403
    assert _switch(api, w1["id"], True).status_code == 409  # a warming mailbox warms anyway
    on = ok(_switch(api, s1["id"], True))
    assert on["warmWhileSending"] is True and on["warmupStartedAt"] is not None
    assert ok(_switch(api, s1["id"], False))["warmWhileSending"] is False


def test_a_day_of_warming_and_sending_from_one_mailbox(api, clock) -> None:
    s1 = add_sender(api, S1, daily_limit=5, warmup_daily_target=3, warmup_reply_percent=0)
    _warming_partners(api)
    ok(_switch(api, s1["id"], True))
    campaign = make_campaign(api, [FIRST_STEP], rules=fast_rules(), mailboxes={"tags": [], "senderIds": [s1["id"]]})
    assert enroll(api, campaign["id"], LEADS)["added"] == 5
    _warm_day(clock, campaign)

    # Both, each within its own limit, and neither count holds the other's mail.
    assert _warm("f.from_email = :a", a=S1) == 3
    assert query("select count(*) as n from outreach.eo_step_runs r join outreach.eo_sender_accounts a on a.id = r.sender_account_id "
                 "where a.from_email = :a and r.status = 'sent'", a=S1)[0]["n"] == 5  # fmt: skip
    assert query("select u.sent from outreach.eo_sender_usage u join outreach.eo_sender_accounts a on a.id = u.sender_account_id "
                 "where a.from_email = :a and u.day = :d", a=S1, d=clock.now.date())[0]["sent"] == 5  # fmt: skip
    # It's a warm-up partner too, and what it got was opened like any warming mailbox's.
    received = _warm("t.from_email = :a", a=S1)
    assert received >= 1
    assert query("select count(*) as n from outreach.eo_warmup_messages w join outreach.eo_sender_accounts t on t.id = w.to_account_id "
                 "where t.from_email = :a and w.status = 'sent' and w.opened_at is null", a=S1)[0]["n"] == 0  # fmt: skip
    # The campaign reader reads the same inbox: no warm-up email is ever a lead's reply (no lead answered).
    run_read(clock.advance(minutes=5))
    assert query("select count(*) as n from outreach.eo_inbound_events")[0]["n"] == 0
    assert query("select count(*) as n from outreach.eo_conversations")[0]["n"] == 0

    # Switched off: it neither sends nor receives warm-up mail any more; its campaign is untouched.
    ok(_switch(api, s1["id"], False))
    sent_before, received_before = _warm("f.from_email = :a", a=S1), received
    _warm_day(clock)
    assert (_warm("f.from_email = :a", a=S1), _warm("t.from_email = :a", a=S1)) == (sent_before, received_before)


def test_with_the_switch_off_warming_mailboxes_trade_only_with_each_other(api, clock) -> None:
    add_sender(api, S1, warmup_reply_percent=0)
    _warming_partners(api)
    _warm_day(clock)
    assert _warm("f.from_email = :a or t.from_email = :a", a=S1) == 0
    assert _warm("f.pool = 'warming' and t.pool = 'warming'") == 12  # 6 each


def test_capacity_lines(api) -> None:
    """US3 (FR-007–FR-009): Warm-up, Campaigns and Total for a switched-on mailbox; Phase 5's view when it's off."""
    from conftest import capacity, mailbox_panel, seed_warmup, set_usage

    s1 = add_sender(api, S1, daily_limit=20, warmup_daily_target=5)
    add_sender(api, W1, pool="warming")
    ok(_switch(api, s1["id"], True))
    execute("update outreach.eo_sender_accounts set warmup_started_at = now() - interval '30 days' where from_email = :a", a=S1)
    today = datetime.now(UTC).date()
    set_usage(S1, today, 7)
    seed_warmup(S1, W1, sent_at=datetime.now(UTC) - timedelta(minutes=5), count=2)
    panel = mailbox_panel(api, s1["id"])
    assert panel["capacity"] == {"pool": "sending", "day": today.isoformat(), "used": 7, "limit": 20, "left": 13, "full": False,
                                 "warmup": {"sent": 2, "target": 5}}  # fmt: skip
    assert panel["warmup"] is not None and (panel["warmup"]["sentToday"], panel["warmup"]["targetToday"]) == (2, 5)
    summary = capacity(api)
    assert (summary["sentToday"], summary["limit"], summary["warmupSentToday"], summary["warmupTarget"]) == (7, 20, 2, 5)

    ok(_switch(api, s1["id"], False))
    panel = mailbox_panel(api, s1["id"])
    assert panel["capacity"]["warmup"] is None and panel["warmup"] is None
    assert (capacity(api)["warmupSentToday"], capacity(api)["warmupTarget"]) == (0, 0)


def test_pool_moves_keep_the_ramp(api, clock) -> None:
    """US4 (FR-004, FR-010): a warming mailbox 9 days into its ramp moves to sending and back without starting over."""
    w = add_sender(api, W1, pool="warming", warmup_daily_target=30, warmup_reply_percent=0)
    add_sender(api, W2, pool="warming", warmup_reply_percent=0)
    execute("update outreach.eo_sender_accounts set warmup_started_at = now() - interval '9 days' - interval '1 hour' where from_email = :a", a=W1)

    def listed() -> dict:
        return {s["fromEmail"]: s for s in ok(api.get("/senders"))}[W1]

    assert listed()["warmupTargetToday"] == 21  # 3 + 2 × 9
    ok(api.patch(f"/senders/{w['id']}/pool", json={"pool": "sending"}))
    assert (listed()["warmWhileSending"], listed()["warmupTargetToday"]) == (False, 0)  # off by default: it stops warming
    before = _warm("f.from_email = :a", a=W1)
    _warm_day(clock)
    assert _warm("f.from_email = :a", a=W1) == before
    ok(_switch(api, w["id"], True))
    assert listed()["warmupTargetToday"] == 21  # its ramp, not a new one
    ok(api.patch(f"/senders/{w['id']}/pool", json={"pool": "warming"}))
    assert (listed()["pool"], listed()["warmWhileSending"], listed()["warmupTargetToday"]) == ("warming", True, 21)
