"""Coldbrew's queue on its own sending (specs/010-coldbrew-own-sending US1, US2): an ICP gets its campaign at once,
with four emails (the first and three follow-ups), and Queue on the Drafts page puts approved emails into it and starts it."""

from harness import fixtures, mail
from harness.settings import PORTS

from backend.conftest import (
    SENDER, add_sender, all_day, enrollments, execute, first_email, icp_campaign, lead_id, ok, query, queue_leads, send_events,
    send_rounds,
)  # fmt: skip

FOUR = [(1, 0, "new", "{{email1Body}}"), (2, 2, "reply", "{{followUp}}"), (3, 3, "reply", "{{followUp}}"),
        (4, 4, "reply", "{{followUp}}")]  # fmt: skip


def _shape(campaign: dict) -> list[tuple]:
    return [(s["step_order"], s["delay_days"], s["thread_mode"], s["body"]) for s in campaign["steps"]]


def test_an_icp_gets_its_campaign_at_once(api) -> None:
    created = ok(api.post("/icps", json={"name": "E2E Sign Shops", "industry": "Printing"}))
    assert created["campaignNote"].startswith('Campaign "E2E Sign Shops" is ready in Sending, with its four emails.')
    campaign = icp_campaign(created["id"])
    assert (campaign["name"], campaign["status"], campaign["bounce_streak"]) == ("E2E Sign Shops", "draft", 0)
    assert _shape(campaign) == FOUR  # day 1, 3, 6 and 10

    # Renamed with the ICP; archived, a sending campaign pauses; restored, it's a draft again.
    edited = ok(api.put(f"/icps/{created['id']}", json={"name": "E2E Sign Makers", "industry": "Printing"}))
    assert edited["campaignNote"] == 'Its campaign was renamed to "E2E Sign Makers".'
    execute("update outreach.eo_sequences set status = 'active' where id = :c", c=str(campaign["id"]))
    archived = ok(api.post(f"/icps/{created['id']}/archive"))
    assert archived["campaignNote"] == 'Its campaign "E2E Sign Makers" was paused.'
    assert (icp_campaign(created["id"])["status"], icp_campaign(created["id"])["pause_reason"]) == ("paused", "Its ICP is archived")
    ok(api.post(f"/icps/{created['id']}/restore"))
    assert (icp_campaign(created["id"])["status"], icp_campaign(created["id"])["pause_reason"]) == ("draft", None)


def test_older_icp_campaigns_end_up_with_four_emails(api, fresh) -> None:
    ok(api.get("/campaigns"))  # makes the seed ICP's campaign
    campaign = icp_campaign(fresh["icp_id"])
    c = str(campaign["id"])

    # Made with three: email 4 is added.
    execute("delete from outreach.eo_sequence_steps where sequence_id = :c and step_order > 3", c=c)
    assert _shape(icp_campaign(fresh["icp_id"])) == FOUR[:3]
    ok(api.get("/campaigns"))
    assert _shape(icp_campaign(fresh["icp_id"])) == FOUR

    # Made with five before launch: email 5 goes.
    execute("insert into outreach.eo_sequence_steps (sequence_id, step_order, delay_days, thread_mode, subject, body) "
            "values (:c, 5, 6, 'reply', '', '{{followUp}}')", c=c)  # fmt: skip
    assert len(icp_campaign(fresh["icp_id"])["steps"]) == 5
    ok(api.get("/campaigns"))
    assert _shape(icp_campaign(fresh["icp_id"])) == FOUR

    # One someone changed is theirs: left as it is.
    execute("delete from outreach.eo_sequence_steps where sequence_id = :c and step_order > 3", c=c)
    execute("update outreach.eo_sequence_steps set body = 'My own text' where sequence_id = :c and step_order = 2", c=c)
    ok(api.get("/campaigns"))
    assert len(icp_campaign(fresh["icp_id"])["steps"]) == 3


def test_queueing_enrolls_into_the_icp_campaign_and_starts_it(api, clock, fresh) -> None:
    add_sender(api, SENDER)
    ok(api.get("/campaigns"))
    campaign = icp_campaign(fresh["icp_id"])
    all_day(campaign["id"])
    execute("insert into outreach.eo_bounces (key_type, key_value, source) values ('email', :e, 'manual')", e=fixtures.LEADS["lead5"].email)

    out = queue_leads(api, ["lead1", "lead2", "lead3", "blocked", "lead5"])
    by_email = {r["emailId"]: r for r in out["results"]}
    assert out["queued"] == 3
    for key in ("lead1", "lead2", "lead3"):
        row = by_email[str(first_email(key)["id"])]
        assert (row["status"], row["reason"], row["campaign"]) == ("queued", None, fixtures.ICP_NAME)
        email = first_email(key)
        assert (email["status"], email["sequencer_campaign_id"], email["sequence_status"], email["sequencer_inbox_email"]) == (
            "queued", f"own:{campaign['id']}", "queued", SENDER)
        assert send_events(key) == ["queued"]
    assert by_email[str(first_email("blocked")["id"])]["status"] == "skipped"  # do-not-contact, before any campaign
    bounced = by_email[str(first_email("lead5")["id"])]
    assert (bounced["status"], bounced["reason"]) == ("skipped", "On the bounce list")
    assert icp_campaign(fresh["icp_id"])["status"] == "active"  # queueing means sending
    assert set(enrollments(str(campaign["id"]))) == {fixtures.LEADS[k].email for k in ("lead1", "lead2", "lead3")}

    # Queued before: nobody twice.
    again = queue_leads(api, ["lead1"])
    assert again["queued"] == 0 and again["results"][0]["status"] == "skipped"

    # The exact approved text goes out, from the connected mailbox; the Outbox shows it.
    send_rounds(clock, 3, campaign_id=str(campaign["id"]))
    for key in ("lead1", "lead2", "lead3"):
        [got] = mail.messages(fixtures.LEADS[key].email)
        assert fixtures.LEADS[key].first_email[1].split("\n")[-3] in got.get_content()
        assert SENDER in got["From"]
    outbox = {r["email"]: r for r in ok(api.get("/sending/outbox"))}
    row = outbox[fixtures.LEADS["lead1"].email]
    assert (row["state"], row["sent"], row["campaign"], row["mailbox"]) == ("sending", 1, fixtures.ICP_NAME, SENDER)
    assert first_email("lead1")["status"] == "sent" and send_events("lead1") == ["queued", "sent"]


def test_with_no_mailbox_nothing_is_queued_and_it_can_be_queued_later(api, clock, fresh) -> None:
    out = queue_leads(api, ["lead1"])
    assert out["queued"] == 0 and out["results"][0]["reason"] == "No connected mailbox to send from"
    assert icp_campaign(fresh["icp_id"])["status"] == "draft"
    assert first_email("lead1")["status"] == "approved"  # still waiting on the Drafts page
    assert not query("select 1 from outreach.eo_queued_addresses where email = :e", e=fixtures.LEADS["lead1"].email)

    add_sender(api, SENDER, smtp_port=PORTS["smtps"])
    assert queue_leads(api, ["lead1"])["queued"] == 1
    assert icp_campaign(fresh["icp_id"])["status"] == "active"
    assert [str(r["lead_id"]) for r in query("select lead_id from outreach.eo_enrollments")] == [lead_id("lead1")]
