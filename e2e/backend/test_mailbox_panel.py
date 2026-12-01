"""specs/006-mailbox-panel US1 (FR-001–FR-011, FR-017, SC-001): one mailbox's panel equals a controlled setup.

Campaign "Panel A" sends only from send1 (through the SMTP gate) to lead1–lead4 and nobody@bounce.test (refused at
send time: a bounce). Campaign "Panel B" sends only from send2 to lead5 and lead6. Then:
- lead1 replies and a person tags it Interested.
- lead2 is out of the office.
- lead3 unsubscribes by reply.
- lead5 replies (to send2).
- lead4's email is moved to yesterday, and nobody's to 10 days ago.
"""

import uuid
from datetime import UTC, datetime, timedelta

from conftest import (
    FIRST_STEP, add_sender, align_days, conversation_of, due_now, enroll, execute, fast_rules, follow_up, lead_says, mailbox_panel,
    make_campaign, ok, pin_morning, query, set_tag,
)
from harness import fixtures
from harness.settings import PORTS
from harness.ticks import run_send

SEND1, SEND2 = "send1@coldbrew.test", "send2@coldbrew.test"


def _passes(clock, n: int = 7) -> None:
    for _ in range(n):
        run_send(clock.advance(minutes=2))


def _campaign(api, name: str, sender: dict, keys: list[str]) -> dict:
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)], name=name, rules=fast_rules(),
                             mailboxes={"tags": [], "senderIds": [sender["id"]]})  # fmt: skip
    assert enroll(api, campaign["id"], keys)["added"] == len(keys)
    return campaign


def _move_run(key: str, days: int) -> None:
    execute("update outreach.eo_step_runs set ran_at = ran_at - make_interval(days => :d) where enrollment_id in "
            "(select e.id from outreach.eo_enrollments e join outreach.eo_leads l on l.id = e.lead_id where lower(l.email) = :e)",
            d=days, e=fixtures.LEADS[key].email)  # fmt: skip


def _scenario(api, sales_api, clock) -> tuple[dict, dict, dict, dict]:
    pin_morning(clock)
    s1 = add_sender(api, SEND1, smtp_port=PORTS["smtp_gate"])
    s2 = add_sender(api, SEND2)
    a = _campaign(api, "Panel A", s1, ["lead1", "lead2", "lead3", "lead4", "nobody"])
    b = _campaign(api, "Panel B", s2, ["lead5", "lead6"])
    due_now(clock, a["id"])
    due_now(clock, b["id"])
    _passes(clock)
    lead_says(clock, "lead1", "reply", sender=SEND1)
    ok(set_tag(sales_api, conversation_of(api, "lead1")["id"], "interested"))
    lead_says(clock, "lead2", "out_of_office", sender=SEND1)
    lead_says(clock, "lead3", "unsubscribe", sender=SEND1)
    lead_says(clock, "lead5", "reply", sender=SEND2)
    align_days(clock)
    _move_run("lead4", 1)
    _move_run("nobody", 10)
    return s1, s2, a, b


def _usage_today(sender: dict) -> int:
    rows = query("select sent from outreach.eo_sender_usage where sender_account_id = cast(:s as uuid) and day = :d",
                 s=sender["id"], d=datetime.now(UTC).date())  # fmt: skip
    return rows[0]["sent"] if rows else 0


def _waiting(campaign: dict, sender: dict) -> int:
    return query("select count(*) as n from outreach.eo_enrollments where sequence_id = cast(:c as uuid) and "
                 "sender_account_id = cast(:s as uuid) and status = 'active' and next_run_at is not null",
                 c=campaign["id"], s=sender["id"])[0]["n"]  # fmt: skip


def test_the_panel_equals_the_setup(api, sales_api, clock) -> None:
    s1, _, a, _ = _scenario(api, sales_api, clock)
    panel = mailbox_panel(api, s1["id"])
    today = datetime.now(UTC).date()

    assert panel["mailbox"] | {"id": None, "lastCheckedAt": None} == {
        "id": None, "fromEmail": SEND1, "fromName": s1["fromName"], "provider": "custom", "label": s1["label"], "pool": "sending",
        "status": "ok", "tags": [], "lastCheckedAt": None, "lastError": None,
    }  # fmt: skip
    used = _usage_today(s1)
    assert used > 0
    assert panel["capacity"] == {"pool": "sending", "day": today.isoformat(), "used": used, "limit": 30, "left": 30 - used, "full": False, "warmup": None}

    activity = panel["activity"]
    assert (activity["today"], activity["yesterday"], activity["last7"], activity["last30"]) == (3, 1, 4, 5)
    assert [r["day"] for r in activity["daily"]] == [(today - timedelta(days=i)).isoformat() for i in range(29, -1, -1)]
    by_day = {r["day"]: (r["sent"], r["bounced"]) for r in activity["daily"]}
    assert by_day[today.isoformat()] == (3, 0)
    assert by_day[(today - timedelta(days=1)).isoformat()] == (1, 0)
    assert by_day[(today - timedelta(days=10)).isoformat()] == (1, 1)
    assert sum(sent for sent, _ in by_day.values()) == 5

    assert panel["outcomes"] == {"sent": 5, "bounced": 1, "contacted": 5, "firstContacts": 5, "replied": 1, "interested": 1,
                                 "outOfOffice": 1, "unsubscribed": 1}  # fmt: skip
    assert panel["campaigns"] == [{"id": a["id"], "name": "Panel A", "status": "active", "sent30d": 5, "waiting": _waiting(a, s1)}]
    assert panel["failures"] == {"count30d": 0, "recent": []}
    assert panel["warmup"] is None


def test_another_mailboxs_mail_is_not_in_the_panel(api, sales_api, clock) -> None:
    _, s2, _, b = _scenario(api, sales_api, clock)
    panel = mailbox_panel(api, s2["id"])
    assert (panel["activity"]["today"], panel["activity"]["last30"]) == (2, 2)
    assert panel["outcomes"] == {"sent": 2, "bounced": 0, "contacted": 2, "firstContacts": 2, "replied": 1, "interested": 0,
                                 "outOfOffice": 0, "unsubscribed": 0}  # fmt: skip
    assert [c["name"] for c in panel["campaigns"]] == ["Panel B"] and panel["campaigns"][0]["id"] == b["id"]


def test_sales_sees_the_same_panel(api, sales_api, clock) -> None:
    s1, *_ = _scenario(api, sales_api, clock)
    assert mailbox_panel(sales_api, s1["id"]) == mailbox_panel(api, s1["id"])


def test_another_workspaces_mailbox_and_bad_ids(api) -> None:
    execute("""
        with ws as (insert into outreach.eo_workspaces (name) values ('E2E Other Workspace') returning id)
        insert into outreach.eo_sender_accounts (workspace_id, from_email, smtp_host, smtp_port, smtp_security, smtp_username, status)
        select id, 'other-box@other.test', '127.0.0.1', 1, 'ssl', 'other', 'ok' from ws
    """)  # fmt: skip
    other = str(query("select id from outreach.eo_sender_accounts where from_email = 'other-box@other.test'")[0]["id"])
    assert api.get(f"/senders/{other}/panel").status_code == 404
    assert api.get(f"/senders/{uuid.uuid4()}/panel").status_code == 404
    assert api.get("/senders/not-a-uuid/panel").status_code == 422


def test_mailbox_agrees_with_analytics(api, sales_api, clock) -> None:
    """US5, SC-004: one campaign sends only from send1; its panel and the Analytics views count the same emails."""
    from conftest import analytics_overview, campaign_analytics, totals_of

    pin_morning(clock)
    s1 = add_sender(api, SEND1, smtp_port=PORTS["smtp_gate"])
    a = _campaign(api, "Agree", s1, ["lead1", "lead2", "lead3", "lead4", "nobody"])
    due_now(clock, a["id"])
    _passes(clock)
    lead_says(clock, "lead1", "reply", sender=SEND1)
    ok(set_tag(sales_api, conversation_of(api, "lead1")["id"], "interested"))
    lead_says(clock, "lead2", "reply", sender=SEND1)  # the stand-in AI tags it Neutral
    lead_says(clock, "lead3", "unsubscribe", sender=SEND1)
    align_days(clock)

    panel = mailbox_panel(api, s1["id"])
    o = panel["outcomes"]
    (row,) = [m for m in campaign_analytics(api, a["id"], "30d")["mailboxes"] if m["email"] == SEND1]
    assert (o["sent"], o["bounced"], o["replied"]) == (row["sent"], row["bounced"], row["replied"]) == (5, 1, 2)
    overview = analytics_overview(api, 30)
    totals = totals_of(overview)
    assert (o["contacted"], o["interested"], o["unsubscribed"]) == (totals["contacted"], totals["interested"], totals["unsubscribed"]) == (5, 1, 1)
    assert [d["sent"] for d in panel["activity"]["daily"]] == [d["sent"] for d in overview["daily"]]
    assert [d["day"] for d in panel["activity"]["daily"]] == [d["day"] for d in overview["daily"]]
