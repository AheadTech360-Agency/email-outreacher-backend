"""specs/005-sending-analytics US2 (FR-004, FR-006, FR-007, SC-001): one campaign's analytics equal a controlled setup.

A 3-step campaign in America/Chicago (window all day) sends from send1 and send2 to lead1–lead6. Email 1 goes at 10:xx
UTC, email 2 three hours later, and email 3 is still to come. Then:
- lead1 answers email 1 (Interested).
- lead2 answers email 2 (Not interested).
- lead3 answers with no thread reference: counted for their last email, email 2.
- lead4 is out of the office.
- lead5 unsubscribes with the one-click link.
"""

import re
from collections import Counter
from email.utils import parseaddr
from zoneinfo import ZoneInfo

import httpx

from conftest import (
    FIRST_STEP, add_sender, align_days, backdate, campaign_analytics, due_now, enroll, execute, fast_rules, follow_up, lead_says,
    make_campaign, pin_morning, query, totals_of,
)
from harness import fixtures, mail
from harness.ticks import run_read, run_send

CHICAGO = {"timezone": "America/Chicago", "start": "00:00", "end": "23:59", "days": [1, 2, 3, 4, 5, 6, 7]}
LEADS = ["lead1", "lead2", "lead3", "lead4", "lead5", "lead6"]
LINK = re.compile(r"(http://localhost:3100/unsubscribe/[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)")


def _email(key: str) -> str:
    return fixtures.LEADS[key].email


def _passes(clock, n: int = 7) -> None:
    """Send passes two minutes apart: each mailbox sends one email a pass, however the leads were shared out."""
    for _ in range(n):
        run_send(clock.advance(minutes=2))


def _sender_of(msg) -> str:
    return parseaddr(msg["From"])[1]


def _scenario(api, clock) -> dict:
    pin_morning(clock)
    add_sender(api, "send1@coldbrew.test")
    add_sender(api, "send2@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2), follow_up(5)], schedule=CHICAGO,
                             rules=fast_rules(unsubscribeLink="all"))  # fmt: skip
    assert enroll(api, campaign["id"], LEADS)["added"] == 6
    due_now(clock, campaign["id"])
    _passes(clock)
    clock.advance(hours=3)
    due_now(clock, campaign["id"])
    _passes(clock)
    assert all(len(mail.messages(_email(k))) == 2 for k in LEADS)
    first, second = mail.messages(_email("lead1"))[0], mail.messages(_email("lead2"))[1]
    lead_says(clock, "lead1", "interested", sender=_sender_of(first), to_message=first)
    lead_says(clock, "lead2", "not_interested", sender=_sender_of(second), to_message=second)
    # lead3 writes a new email (no In-Reply-To, no References): matched by address, counted for their last email.
    last3 = mail.messages(_email("lead3"))[-1]
    fresh = fixtures._message(_email("lead3"), _sender_of(last3), "A question", "Do you work with clinics in Texas?", None, clock.advance(minutes=1))
    mail.append_at(_sender_of(last3), "INBOX", fresh, clock.now)
    run_read(clock.advance(minutes=5))
    last4 = mail.messages(_email("lead4"))[-1]
    lead_says(clock, "lead4", "out_of_office", sender=_sender_of(last4))
    url = LINK.search(mail.messages(_email("lead5"))[-1].get_content()).group(1)
    assert httpx.post(f"{url}/one-click", content=b"List-Unsubscribe=One-Click",
                      headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30).status_code < 400  # fmt: skip
    align_days(clock)
    return campaign


def test_the_campaign_view_equals_the_setup(api, clock) -> None:
    campaign = _scenario(api, clock)
    view = campaign_analytics(api, campaign["id"], "7d")
    assert view["campaign"] | {"id": None} == {"id": None, "name": "E2E campaign", "status": "active", "channel": "email", "timezone": "America/Chicago"}
    assert totals_of(view) == {
        "enrolled": 6, "contacted": 6, "sent": 12, "delivered": 12, "bounced": 0, "unsubscribed": 1, "replied": 3, "interested": 1,
        "notInterested": 1, "outOfOffice": 1, "queued": 2, "finished": 4, "answeredFromInbox": 0,
    }  # fmt: skip
    assert view["replyBreakdown"] == {"interested": 1, "notInterested": 1, "neutral": 1, "untagged": 0, "outOfOffice": 1}
    assert len(view["daily"]) == 7 and view["daily"][-1] | {"day": None} == {"day": None, "sent": 12, "replied": 3, "interested": 1,
                                                                            "bounced": 0, "unsubscribed": 1}  # fmt: skip
    # Each send in its America/Chicago hour (24 rows).
    zone = ZoneInfo("America/Chicago")
    runs = query("select ran_at, sender_account_id from outreach.eo_step_runs where status = 'sent'")
    expected = Counter(r["ran_at"].astimezone(zone).hour for r in runs)
    assert len(expected) == 2  # email 1 and email 2 went in different hours
    assert view["hours"] == [{"hour": h, "sent": expected.get(h, 0)} for h in range(24)]
    # Steps: lead1 by reference to email 1; lead2 by reference to email 2; lead3 (no reference) to their last, email 2.
    assert view["steps"] == [
        {"kind": "step", "order": 1, "label": "Email 1", "sent": 6, "delivered": 6, "bounced": 0, "replied": 1},
        {"kind": "step", "order": 2, "label": "Email 2", "sent": 6, "delivered": 6, "bounced": 0, "replied": 2},
        {"kind": "step", "order": 3, "label": "Email 3", "sent": 0, "delivered": 0, "bounced": 0, "replied": 0},
    ]
    assert view["variants"] == [] and view["subsequences"] == []
    # Mailboxes: each lead's two emails came from the mailbox the lead was given; replies go to the mailbox that sent the
    # email they answer.
    by_lead = {r["email"]: r["from_email"] for r in query(
        "select l.email, a.from_email from outreach.eo_enrollments e join outreach.eo_leads l on l.id = e.lead_id "
        "join outreach.eo_sender_accounts a on a.id = e.sender_account_id")}  # fmt: skip
    sent = Counter(by_lead[_email(k)] for k in LEADS)
    replied = Counter(by_lead[_email(k)] for k in ("lead1", "lead2", "lead3"))
    rows = {m["email"]: m for m in view["mailboxes"]}
    assert set(rows) == {"send1@coldbrew.test", "send2@coldbrew.test"}
    for address, row in rows.items():
        assert row | {"id": None} == {"id": None, "email": address, "provider": "custom", "sent": 2 * sent[address], "bounced": 0,
                                      "replied": replied[address]}  # fmt: skip


def test_all_time_against_the_last_7_days(api, clock) -> None:
    campaign = _scenario(api, clock)
    recent = campaign_analytics(api, campaign["id"], "all")
    backdate(10)
    week, every = campaign_analytics(api, campaign["id"], "7d"), campaign_analytics(api, campaign["id"], "all")
    assert totals_of(week) | {"enrolled": 0, "queued": 0, "finished": 0} == dict.fromkeys(totals_of(week), 0)
    assert totals_of(week)["enrolled"] == 6  # leads in it now, whatever the range
    assert totals_of(every) == totals_of(recent)
    assert len(every["daily"]) == 11 and every["daily"][0]["sent"] == 12  # from the day it was made
    assert campaign_analytics(api, campaign["id"], "30d")["steps"] == every["steps"]


def test_another_workspaces_campaign_and_an_unknown_range(api, clock) -> None:
    execute("""
        with ws as (insert into outreach.eo_workspaces (name) values ('E2E Other Workspace') returning id)
        insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule)
        select id, 'Other campaign', 'active', 'email', '{}'::jsonb from ws
    """)  # fmt: skip
    other = str(query("select id from outreach.eo_sequences where name = 'Other campaign'")[0]["id"])
    assert api.get(f"/analytics/campaigns/{other}", params={"range": "7d"}).status_code == 404
    mine = make_campaign(api, [FIRST_STEP], activate=False)
    assert api.get(f"/analytics/campaigns/{mine['id']}", params={"range": "14d"}).status_code == 422
    assert campaign_analytics(api, mine["id"], "all")["totals"]["sent"] == 0
