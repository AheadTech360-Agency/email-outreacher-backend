"""specs/005-sending-analytics US1 (FR-001–FR-005, SC-001): the workspace dashboard's totals, replies per day and
campaigns table equal a controlled setup exactly.

Campaign A (send1, through the SMTP gate) goes to lead1–lead4 and nobody@bounce.test (refused at send time).
- lead1 replies and a person tags it Interested.
- lead2 replies and the stand-in AI tags it Not interested.
- lead3 is out of the office.
- lead4 unsubscribes by reply.

Campaign B (send2) goes to lead5 and lead6. lead5 replies twice, on two days.
"""

from datetime import UTC, datetime, timedelta

from conftest import (
    FIRST_STEP, add_sender, align_days, analytics_overview, answer, backdate, conversation_of, day_row, due_now, enroll, execute,
    fast_rules, follow_up, lead_says, make_campaign, ok, pin_morning, query, set_tag, totals_of,
)
from harness import fixtures
from harness.settings import PORTS
from harness.ticks import run_send

SEND1, SEND2 = "send1@coldbrew.test", "send2@coldbrew.test"
EMPTY = {"contacted": 0, "sent": 0, "delivered": 0, "bounced": 0, "replied": 0, "interested": 0, "notInterested": 0,
         "outOfOffice": 0, "unsubscribed": 0, "answeredFromInbox": 0}  # fmt: skip


def _passes(clock, n: int = 7) -> None:
    """Send passes two minutes apart (each mailbox sends one email a pass; the gap is one minute)."""
    for _ in range(n):
        run_send(clock.advance(minutes=2))


def _campaign(api, name: str, sender: dict, keys: list[str]) -> dict:
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)], name=name, rules=fast_rules(),
                             mailboxes={"tags": [], "senderIds": [sender["id"]]})  # fmt: skip
    assert enroll(api, campaign["id"], keys)["added"] == len(keys)
    return campaign


def _scenario(api, sales_api, clock) -> tuple[dict, dict]:
    pin_morning(clock)
    s1 = add_sender(api, SEND1, smtp_port=PORTS["smtp_gate"])
    s2 = add_sender(api, SEND2)
    a = _campaign(api, "Analytics A", s1, ["lead1", "lead2", "lead3", "lead4", "nobody"])
    b = _campaign(api, "Analytics B", s2, ["lead5", "lead6"])
    due_now(clock, a["id"])
    due_now(clock, b["id"])
    _passes(clock)
    lead_says(clock, "lead1", "reply", sender=SEND1)
    ok(set_tag(sales_api, conversation_of(api, "lead1")["id"], "interested"))
    lead_says(clock, "lead2", "not_interested", sender=SEND1)
    lead_says(clock, "lead3", "out_of_office", sender=SEND1)
    lead_says(clock, "lead4", "unsubscribe", sender=SEND1)
    lead_says(clock, "lead5", "reply", sender=SEND2)
    lead_says(clock, "lead5", "reply", sender=SEND2, text="Following up on my own reply.", quote=False)
    align_days(clock)
    # lead5's first reply came the day before.
    execute("update outreach.eo_inbound_events set received_at = received_at - interval '1 day' where id = (select id from "
            "outreach.eo_inbound_events where from_email = :e and type = 'reply' order by received_at limit 1)",
            e=fixtures.LEADS["lead5"].email)  # fmt: skip
    return a, b


def _rows(view: dict) -> dict[str, dict]:
    return {r["name"]: r for r in view["campaigns"]}


def test_the_dashboard_equals_the_setup(api, sales_api, clock) -> None:
    a, b = _scenario(api, sales_api, clock)
    view = analytics_overview(api, 7)
    assert totals_of(view) == EMPTY | {"contacted": 7, "sent": 7, "delivered": 6, "bounced": 1, "replied": 3, "interested": 1,
                                       "notInterested": 1, "outOfOffice": 1, "unsubscribed": 1}  # fmt: skip
    today = datetime.now(UTC).date()
    assert view["range"] == {"days": 7, "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    assert [r["day"] for r in view["daily"]] == [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    assert day_row(view, today) == {"day": today.isoformat(), "sent": 7, "replied": 3, "interested": 1, "bounced": 1, "unsubscribed": 1}
    assert day_row(view, today - timedelta(days=1)) == {"day": (today - timedelta(days=1)).isoformat(), "sent": 0, "replied": 1,
                                                       "interested": 0, "bounced": 0, "unsubscribed": 0}  # fmt: skip
    assert all(r["sent"] == r["replied"] == 0 for r in view["daily"][:5])
    rows = _rows(view)
    assert rows["Analytics A"] | {"id": None} == {"id": None, "name": "Analytics A", "status": "active", "channel": "email", "sent": 5,
                                                  "replied": 2, "interested": 1, "bounced": 1, "enrolled": 5, "finished": 4}  # fmt: skip
    assert rows["Analytics B"] | {"id": None} == {"id": None, "name": "Analytics B", "status": "active", "channel": "email", "sent": 2,
                                                  "replied": 1, "interested": 0, "bounced": 0, "enrolled": 2, "finished": 1}  # fmt: skip
    assert [r["name"] for r in view["campaigns"]][:2] == ["Analytics A", "Analytics B"]  # by sent, most first
    assert rows["Analytics A"]["id"] == a["id"] and rows["Analytics B"]["id"] == b["id"]


def test_inbox_answers_dry_runs_notices_and_other_workspaces(api, sales_api, clock) -> None:
    _scenario(api, sales_api, clock)
    before = totals_of(analytics_overview(api, 7))
    # An answer from the Master Inbox is counted apart, never as a send.
    ok(answer(sales_api, conversation_of(api, "lead1")["id"], "Thursday at 3pm works."))
    # A dry run (live sending off) sends nothing and counts nothing.
    s3 = add_sender(api, "spare1@coldbrew.test")
    c = _campaign(api, "Analytics C", s3, ["lead7"])
    due_now(clock, c["id"])
    run_send(clock.advance(minutes=2), live=False)
    assert query("select count(*) as n from outreach.eo_step_runs where status = 'dry_run'")[0]["n"] == 1
    # Two bounce notices for lead6's email: one bounced email.
    lead_says(clock, "lead6", "bounce", sender=SEND2)
    lead_says(clock, "lead6", "bounce", sender=SEND2)
    # Another workspace's activity (rows written directly: the test accounts aren't members) isn't ours.
    execute("""
        with ws as (insert into outreach.eo_workspaces (name) values ('E2E Other Workspace') returning id),
        lead as (insert into outreach.eo_leads (workspace_id, first_name, last_name, email, company, origin, status)
                 select id, 'Otto', 'Other', 'otto@other.test', 'Other Co', 'manual', 'approved' from ws returning id, workspace_id),
        seq as (insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule)
                select workspace_id, 'Other campaign', 'active', 'email', '{}'::jsonb from lead returning id, workspace_id),
        enr as (insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, status)
                select seq.workspace_id, seq.id, lead.id, 'active' from lead, seq returning id, workspace_id, lead_id),
        run as (insert into outreach.eo_step_runs (workspace_id, enrollment_id, status, message_id, ran_at)
                select workspace_id, id, 'sent', '<other@other.test>', now() from enr returning workspace_id)
        insert into outreach.eo_inbound_events (workspace_id, enrollment_id, lead_id, type, message_id, received_at)
        select workspace_id, id, lead_id, 'reply', '<other-reply@other.test>', now() from enr
    """)  # fmt: skip
    align_days(clock)
    view = analytics_overview(api, 7)
    assert totals_of(view) == before | {"bounced": 2, "delivered": 5, "answeredFromInbox": 1}
    rows = _rows(view)
    assert rows["Analytics B"]["bounced"] == 1 and rows["Analytics B"]["finished"] == 2  # the bounce stopped lead6
    assert rows["Analytics C"] | {"id": None} == {"id": None, "name": "Analytics C", "status": "active", "channel": "email", "sent": 0,
                                                  "replied": 0, "interested": 0, "bounced": 0, "enrolled": 1, "finished": 0}  # fmt: skip
    assert "Other campaign" not in rows


def test_old_activity_counts_in_30_days_not_7(api, sales_api, clock) -> None:
    _, b = _scenario(api, sales_api, clock)
    every = totals_of(analytics_overview(api, 30))
    backdate(10)
    enroll(api, b["id"], ["lead7"])
    due_now(clock, b["id"], "lead7")
    _passes(clock, 2)
    align_days(clock)
    assert totals_of(analytics_overview(api, 7)) == EMPTY | {"contacted": 1, "sent": 1, "delivered": 1}
    assert totals_of(analytics_overview(api, 14)) == totals_of(analytics_overview(api, 30))
    assert totals_of(analytics_overview(api, 30)) == every | {"contacted": 8, "sent": 8, "delivered": 7}


def test_only_7_14_or_30_days(api) -> None:
    for days in (0, 8, 31):
        assert api.get("/analytics/overview", params={"days": days}).status_code == 422


def test_analytics_list(api, sales_api, clock) -> None:
    """US5 (FR-011): the campaign list's all-time numbers agree with each campaign's own analytics, and say who made it."""
    from conftest import campaign_analytics

    a, b = _scenario(api, sales_api, clock)
    listed = {c["id"]: c for c in ok(api.get("/campaigns"))}
    for campaign in (a, b):
        t = campaign_analytics(api, campaign["id"], "all")["totals"]
        assert listed[campaign["id"]]["analytics"] == {k: t[k] for k in ("sent", "replied", "bounced", "enrolled", "finished")}
        assert listed[campaign["id"]]["createdBy"] == "E2E Manager"
    assert listed[a["id"]]["analytics"] == {"sent": 5, "replied": 2, "bounced": 1, "enrolled": 5, "finished": 4}
    icp = [c for c in listed.values() if c["icpId"]]
    assert icp and all(c["createdBy"] is None for c in icp)
    assert all("stats" in c for c in listed.values())  # the existing lead-based stats stay as they were
