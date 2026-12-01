"""specs/004-sequence-variants US3 sending (FR-014, FR-016–FR-018, SC-003, SC-004): a subsequence's emails go in the
lead's thread from the lead's mailbox, in order with their delays; they stop on a reply, unsubscribe, bounce, a list or
a removed mailbox, wait for a paused mailbox, campaign or full day, share the mailbox's gap with campaign steps, and show
in the Master Inbox and Activity."""

import re
from datetime import UTC, datetime, time, timedelta

from conftest import (
    FIRST_STEP, SENDER, add_sender, campaign_with_subsequences, conversation, conversation_of, execute, follow_up, lead_says, ok,
    query, set_tag, subsequence_runs, subsequence_story, tick,
)
from harness import fixtures, mail

LEAD1 = fixtures.LEADS["lead1"].email


def _three(**more) -> dict:
    return {"name": "Booking", "trigger": "tag", "tag": "interested", "steps": [
        {"delayDays": 0, "body": "{Hi|Hello} again, here is my calendar."},
        {"delayDays": 2, "body": "Did a time work for you?"},
        {"delayDays": 3, "body": "Last nudge on the calendar."},
    ]} | more  # fmt: skip


def _interested(api, sales_api, clock, key: str = "lead1") -> str:
    lead_says(clock, key, "reply")
    cid = conversation_of(api, key)["id"]
    ok(set_tag(sales_api, cid, "interested"))
    return cid


def _theirs(words: str, address: str = LEAD1) -> list:
    return [m for m in mail.messages(address) if words in m.get_content()]


def _run(campaign: dict) -> dict:
    (run,) = subsequence_runs(campaign["id"])
    return run


def test_emails_go_in_order_in_the_thread_from_the_leads_mailbox(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1"], [_three()])
    first = mail.messages(LEAD1)[0]
    _interested(api, sales_api, clock)
    reply_id = query("select message_id from outreach.eo_inbound_events where type = 'reply'")[0]["message_id"]
    tick(clock)
    (one,) = _theirs("here is my calendar")
    assert SENDER in one["From"] and "Ava Brooks" in one["From"]
    assert one["Subject"] == "Re: Quick idea for Glow Med Spa"
    assert one["In-Reply-To"] == reply_id
    assert first["Message-ID"] in one["References"].split()
    body = one.get_content().replace("\r\n", "\n")
    assert re.match(r"^(Hi|Hello) again, here is my calendar\.", body) and fixtures.PERSONA_SIGNATURE in body
    tick(clock, days=1)
    assert _theirs("Did a time work") == []  # not before its 2 days
    tick(clock, days=1, minutes=5)
    (two,) = _theirs("Did a time work")
    assert two["In-Reply-To"] == one["Message-ID"]  # the thread's latest message
    tick(clock, days=3, minutes=5)
    assert len(_theirs("Last nudge")) == 1
    assert _run(campaign)["status"] == "completed"


def test_a_reply_after_it_started_stops_it_unless_it_keeps_going(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2"], [_three(), _three(name="Keeps going", tag="not_interested",
                                                                                            continueOnReply=True)])
    _interested(api, sales_api, clock, "lead1")
    lead_says(clock, "lead2", "reply")
    ok(set_tag(sales_api, conversation_of(api, "lead2")["id"], "not_interested"))
    tick(clock, minutes=20)
    tick(clock, minutes=20)
    lead_says(clock, "lead1", "reply", text="Thanks, I'll pick a time.", quote=False)
    lead_says(clock, "lead2", "reply", text="Still not for us.", quote=False)
    last = tick(clock, days=2, minutes=5)
    runs = {r["email"]: r for r in subsequence_runs(campaign["id"])}
    assert (runs[LEAD1]["status"], runs[LEAD1]["stop_reason"]) == ("stopped", "replied")
    assert _theirs("Did a time work") == []
    lead2 = fixtures.LEADS["lead2"].email
    assert runs[lead2]["status"] == "active"
    # Seen failing twice in 6 full runs and never alone: the message says why, if it happens again.
    assert len(_theirs("Did a time work", lead2)) == 1, subsequence_story(campaign["id"], lead2, clock, last)


def test_the_reply_that_started_it_never_stops_it(api, clock) -> None:
    later = {"name": "Check back", "trigger": "phrase", "phrase": "next quarter", "steps": [
        {"delayDays": 0, "body": "Noted, I'll check back."}, {"delayDays": 1, "body": "Checking back as promised."}]}  # fmt: skip
    campaign = campaign_with_subsequences(api, clock, ["lead1"], [later])
    lead_says(clock, "lead1", "reply", text="Try me next quarter.", quote=False)
    tick(clock)
    tick(clock, days=1, minutes=5)
    assert len(_theirs("Checking back as promised.")) == 1 and _run(campaign)["status"] == "completed"


def test_unsubscribe_bounce_and_the_lists_stop_it(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2", "lead3", "lead4"], [_three(continueOnReply=True)])
    for key in ("lead1", "lead2", "lead3", "lead4"):
        _interested(api, sales_api, clock, key)
    tick(clock, minutes=20)
    for _ in range(4):
        tick(clock, minutes=20)
    lead_says(clock, "lead1", "unsubscribe")
    lead_says(clock, "lead2", "bounce")
    ok(api.post("/exclusions", json={"keyType": "email", "value": fixtures.LEADS["lead3"].email, "reason": "do_not_contact"}))
    ok(api.post("/bounces", json={"keyType": "email", "keyValue": fixtures.LEADS["lead4"].email}))
    tick(clock, days=2, minutes=5)
    reasons = {r["email"]: (r["status"], r["stop_reason"]) for r in subsequence_runs(campaign["id"])}
    assert reasons == {fixtures.LEADS["lead1"].email: ("stopped", "unsubscribed"), fixtures.LEADS["lead2"].email: ("stopped", "bounced"),
                       fixtures.LEADS["lead3"].email: ("stopped", "do_not_contact"), fixtures.LEADS["lead4"].email: ("stopped", "bounce_list")}
    for key in ("lead1", "lead2", "lead3", "lead4"):
        assert _theirs("Did a time work", fixtures.LEADS[key].email) == []


def test_a_paused_mailbox_or_campaign_waits_a_removed_mailbox_stops_it(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1"], [_three()])
    _interested(api, sales_api, clock)
    sender_id = str(query("select id from outreach.eo_sender_accounts where from_email = :e", e=SENDER)[0]["id"])
    ok(api.patch(f"/senders/{sender_id}/status", json={"paused": True}))
    tick(clock, minutes=20)
    assert _theirs("here is my calendar") == [] and _run(campaign)["status"] == "active"
    ok(api.patch(f"/senders/{sender_id}/status", json={"paused": False}))
    ok(api.post(f"/senders/{sender_id}/test"))
    ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "paused"}))
    tick(clock, minutes=20)
    assert _theirs("here is my calendar") == []
    ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"}))
    tick(clock, minutes=20)
    assert len(_theirs("here is my calendar")) == 1
    ok(api.delete(f"/senders/{sender_id}"))
    add_sender(api, "send2@coldbrew.test")  # another mailbox exists, but it's never used for this lead
    tick(clock, days=2, minutes=5)
    assert (_run(campaign)["status"], _run(campaign)["stop_reason"]) == ("stopped", "mailbox_removed")
    assert _theirs("Did a time work") == []


def test_a_full_mailbox_waits_for_the_next_day(api, sales_api, clock) -> None:
    # Daily limits count UTC days: start at 10:00 tomorrow, so the sends and the check fall on one day whatever the
    # real time is (near midnight the check could otherwise land on the next day, when the mailbox is free again).
    clock.set(datetime.combine((clock.now + timedelta(days=1)).date(), time(10, 0), UTC))
    add_sender(api, SENDER, daily_limit=2)
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2"], [_three()], add_mailbox=False)  # 2 sent today: full
    _interested(api, sales_api, clock)
    tick(clock, minutes=20)
    assert _theirs("here is my calendar") == [] and _run(campaign)["status"] == "active"  # waits, not stopped
    tick(clock, days=1)
    assert len(_theirs("here is my calendar")) == 1


def test_one_mailbox_sends_one_email_per_gap_across_steps_and_subsequences(api, sales_api, clock) -> None:
    clock.set(datetime.combine((clock.now + timedelta(days=1)).date(), time(10, 0), UTC))  # well inside the window
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2"], [_three()], steps=[FIRST_STEP, follow_up(2)],
                                          rules={"stopCompany": False})  # fmt: skip
    clock.advance(days=2)
    _interested(api, sales_api, clock, "lead1")
    # A follow-up's time is spread across its day's window, so it may not be due 2 days on yet: make lead2's due now.
    execute("update outreach.eo_enrollments set next_run_at = :t where lead_id = (select id from outreach.eo_leads where email = :e)",
            t=clock.now, e=fixtures.LEADS["lead2"].email)  # fmt: skip
    # lead1's subsequence and lead2's follow-up are both due now
    out = tick(clock, minutes=1)
    assert out["sent"] + out["subsequences_sent"] == 1
    tick(clock, minutes=20)
    assert len(_theirs("here is my calendar")) == 1 and len(mail.messages(fixtures.LEADS["lead2"].email)) == 2


def test_it_shows_in_the_inbox_and_activity_and_counts_for_the_mailbox(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1"], [_three()])
    cid = _interested(api, sales_api, clock)
    usage = int(query("select coalesce(sum(sent), 0) as n from outreach.eo_sender_usage")[0]["n"])
    tick(clock)
    assert int(query("select coalesce(sum(sent), 0) as n from outreach.eo_sender_usage")[0]["n"]) == usage + 1
    sent = [m for m in conversation(api, cid)["messages"] if m["kind"] == "sent"]
    assert sent[-1]["subsequence"] == "Booking" and sent[-1]["step"] == 1
    rows = ok(api.get("/own-sending/activity", params={"campaignId": campaign["id"]}))
    assert any(r.get("subsequence") == "Booking" for r in rows)
