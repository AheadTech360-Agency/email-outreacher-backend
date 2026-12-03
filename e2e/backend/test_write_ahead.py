"""Follow-ups written a day ahead (specs/010-coldbrew-own-sending US3): each one is written once, within the lead time
before it's due (Settings, a day unless changed), never for a lead who answered, and the stored text is what goes out."""

from datetime import timedelta

from harness import fixtures, mail
from harness.ticks import run_send, stand_in_text

from backend.conftest import (
    SENDER, add_sender, all_day, enrollments, first_email, icp_campaign, lead_id, lead_says, ok, query, queue_leads, send_events,
    send_rounds,
)  # fmt: skip


def _started(api, clock, fresh, keys: list[str]) -> str:
    """A mailbox, the ICP campaign all day, these leads queued, and their first emails sent."""
    add_sender(api, SENDER)
    ok(api.get("/campaigns"))
    campaign_id = str(icp_campaign(fresh["icp_id"])["id"])
    all_day(campaign_id)
    assert queue_leads(api, keys)["queued"] == len(keys)
    send_rounds(clock, len(keys), campaign_id=campaign_id)
    return campaign_id


def _written(key: str, step: int) -> list[dict]:
    return query("select body, status from outreach.eo_emails where lead_id = :l and step = :s", l=lead_id(key), s=step)


def test_a_follow_up_is_written_a_day_ahead_once_and_sent_as_written(api, clock, fresh) -> None:
    campaign_id = _started(api, clock, fresh, ["lead1", "lead2"])
    lead_says(clock, "lead2", "reply")  # lead2 answered: their emails stop, and nothing more is written for them
    due = enrollments(campaign_id)[fixtures.LEADS["lead1"].email]["next_run_at"]

    clock.set(due - timedelta(hours=30))
    assert run_send(clock.now)["written_ahead"] == 0 and _written("lead1", 2) == []
    clock.set(due - timedelta(hours=20))
    assert run_send(clock.now)["written_ahead"] == 1
    assert _written("lead1", 2) == [{"body": stand_in_text(2, "Mia"), "status": "queued"}]
    clock.advance(minutes=30)
    assert run_send(clock.now)["written_ahead"] == 0 and len(_written("lead1", 2)) == 1  # written once
    assert _written("lead2", 2) == []

    send_rounds(clock, 1, campaign_id=campaign_id)
    second = mail.messages(fixtures.LEADS["lead1"].email)[-1]
    assert stand_in_text(2, "Mia") in second.get_content()
    assert _written("lead1", 2)[0]["status"] == "sent"
    assert first_email("lead1")["sequence_sent_count"] == 2 and send_events("lead1") == ["queued", "sent", "sent"]


def test_the_lead_time_comes_from_settings(api, clock, fresh) -> None:
    current = ok(api.get("/sending/settings"))
    ok(api.put("/sending/settings", json={k: v for k, v in current.items() if k != "templates"} | {"followupLeadHours": 48}))
    campaign_id = _started(api, clock, fresh, ["lead1"])
    due = enrollments(campaign_id)[fixtures.LEADS["lead1"].email]["next_run_at"]
    clock.set(due - timedelta(hours=30))  # inside 48 hours
    assert run_send(clock.now)["written_ahead"] == 1 and len(_written("lead1", 2)) == 1
