"""Everything mirrored in Coldbrew (specs/010-coldbrew-own-sending US5): what own sending does to a queued lead shows on
their Coldbrew email, in the Outbox and on their timeline, as CheapSequencer's check and webhooks used to write it."""

from harness import fixtures

from backend.conftest import (
    SENDER, add_sender, all_day, first_email, icp_campaign, lead_id, lead_says, ok, query, queue_leads, send_events, send_rounds,
)  # fmt: skip

KEYS = ["lead1", "lead2", "lead3", "lead4"]


def test_replies_bounces_unsubscribes_and_finishing_show_in_coldbrew(api, clock, fresh) -> None:
    add_sender(api, SENDER)
    ok(api.get("/campaigns"))
    campaign_id = str(icp_campaign(fresh["icp_id"])["id"])
    all_day(campaign_id)
    assert queue_leads(api, KEYS)["queued"] == 4
    assert all(first_email(k)["sequence_status"] == "queued" for k in KEYS)
    send_rounds(clock, 4, campaign_id=campaign_id)
    assert all(first_email(k)["sequence_status"] == "sending" and first_email(k)["sequence_sent_count"] == 1 for k in KEYS)

    lead_says(clock, "lead1", "reply")
    lead_says(clock, "lead2", "bounce")
    lead_says(clock, "lead4", "unsubscribe")
    lead_says(clock, "lead3", "out_of_office")  # an auto-reply stops nothing
    assert icp_campaign(fresh["icp_id"])["bounce_streak"] == 1  # a bounce notice counts too

    send_rounds(clock, 3, campaign_id=campaign_id)  # lead3's emails 2 to 4, each written ahead
    assert icp_campaign(fresh["icp_id"])["bounce_streak"] == 0  # a sent email starts the count again

    stops = {k: first_email(k)["sequence_stop_reason"] for k in KEYS}
    assert stops == {"lead1": "replied", "lead2": "bounced", "lead3": None, "lead4": "unsubscribed"}
    done = first_email("lead3")
    assert (done["sequence_status"], done["sequence_sent_count"], done["status"]) == ("completed", 4, "sent")
    later = query("select step, status, sent_at from outreach.eo_emails where lead_id = :l and step > 1 order by step", l=lead_id("lead3"))
    assert [(r["step"], r["status"]) for r in later] == [(2, "sent"), (3, "sent"), (4, "sent")]
    assert all(r["sent_at"] is not None for r in later)
    assert send_events("lead1") == ["queued", "sent", "replied"]
    assert send_events("lead2") == ["queued", "sent", "bounced"]
    assert send_events("lead4") == ["queued", "sent", "unsubscribed"]
    assert send_events("lead3") == ["queued"] + ["sent"] * 4

    outbox = {r["email"]: r for r in ok(api.get("/sending/outbox"))}
    states = {k: (outbox[fixtures.LEADS[k].email]["state"], outbox[fixtures.LEADS[k].email]["sent"]) for k in KEYS}
    assert states == {"lead1": ("replied", 1), "lead2": ("bounced", 1), "lead3": ("finished", 4), "lead4": ("unsubscribed", 1)}
    assert [s["status"] for s in outbox[fixtures.LEADS["lead3"].email]["steps"]] == ["sent"] * 4
    assert [s["status"] for s in outbox[fixtures.LEADS["lead1"].email]["steps"]] == ["sent"] + ["skipped"] * 3
    assert all(outbox[fixtures.LEADS[k].email]["campaign"] == fixtures.ICP_NAME for k in KEYS)
