"""FR-014: enrolling leads, and every reason a lead is skipped."""

from conftest import FIRST_STEP, add_sender, enroll, follow_up, make_campaign, send_rounds
from harness import fixtures, mail
from harness.ticks import run_read


def test_leads_are_added_and_each_skip_has_its_reason(api) -> None:
    add_sender(api, "send1@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)])
    out = enroll(api, campaign["id"], ["lead1", "lead2", "no_email", "blocked", "lead10"])
    assert out["added"] == 2
    assert out["skipped"] == {
        "No email address": 1,
        "On the do-not-contact list": 1,
        "No approved Coldbrew email for them yet": 1,
    }


def test_a_lead_is_never_in_one_campaign_twice_or_in_two_at_once(api) -> None:
    add_sender(api, "send1@coldbrew.test")
    first = make_campaign(api, [FIRST_STEP], name="First")
    second = make_campaign(api, [FIRST_STEP], name="Second")
    assert enroll(api, first["id"], ["lead1"])["added"] == 1
    assert enroll(api, first["id"], ["lead1"])["skipped"] == {"Already in this campaign": 1}
    assert enroll(api, second["id"], ["lead1"])["skipped"] == {"In another running campaign": 1}


def test_a_lead_who_replied_is_not_enrolled_again(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    first = make_campaign(api, [FIRST_STEP, follow_up(2)], name="First")
    enroll(api, first["id"], ["lead3"])
    send_rounds(clock, 1)
    sent = mail.wait_for("lead3@leads.test", lambda m: True, what="the first email")
    reply = fixtures.reply_from("lead3@leads.test", "send1@coldbrew.test", sent["Subject"], mail.message_id(sent), clock.now)
    mail.append_at("send1@coldbrew.test", "INBOX", reply, clock.now)
    run_read(clock.advance(minutes=5))

    second = make_campaign(api, [FIRST_STEP], name="Second")
    assert enroll(api, second["id"], ["lead3"])["skipped"] == {"Already replied, bounced or unsubscribed": 1}


def test_without_a_connected_mailbox_nothing_starts_and_nobody_is_added(api) -> None:
    campaign = make_campaign(api, [FIRST_STEP], activate=False)
    # The dashboard won't start a campaign with nothing to send from...
    res = api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"})
    assert res.status_code == 409 and "No connected sending mailbox" in res.text
    # ...and leads put into the draft are skipped, with the reason, rather than queued with no mailbox.
    out = enroll(api, campaign["id"], ["lead1"])
    assert out["added"] == 0
    assert out["skipped"] == {"No connected mailbox to send from": 1}
