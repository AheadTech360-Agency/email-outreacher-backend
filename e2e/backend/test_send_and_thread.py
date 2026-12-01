"""US2 scenarios 2–3, FR-015, FR-016: real delivery of the first email, then follow-ups in the same thread."""

from email.utils import parseaddr

from conftest import FIRST_STEP, add_sender, enroll, enrollments, follow_up, make_campaign, send_rounds
from harness import fixtures, mail
from harness.ticks import run_send, stand_in_text


def _inbox(address: str) -> list:
    return mail.messages(address)


def test_first_email_then_follow_ups_arrive_in_one_thread(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2), follow_up(3)])
    assert enroll(api, campaign["id"], ["lead1", "lead2"])["added"] == 2

    # Email 1: one mailbox sends one email a pass, so two passes, a mailbox gap apart.
    send_rounds(clock, 2, campaign_id=campaign["id"])
    for key in ("lead1", "lead2"):
        lead = fixtures.LEADS[key]
        first = mail.wait_for(lead.email, lambda m: True, what="email 1")
        subject, body = lead.first_email
        assert first["Subject"] == subject
        name, address = parseaddr(first["From"])
        assert (name, address) == (fixtures.PERSONA_NAME, "send1@coldbrew.test")
        text = first.get_content()
        assert body.splitlines()[0] in text and fixtures.PERSONA_SIGNATURE.splitlines()[1] in text
        # Since specs/002-sending-rules FR-017 a new campaign also carries the one-click URL; the mailto always stays.
        assert "<mailto:send1@coldbrew.test?subject=unsubscribe>" in first["List-Unsubscribe"]
        assert len(_inbox(lead.email)) == 1

    # Follow-up 1, two days later, as a reply in the same thread.
    send_rounds(clock, 2, campaign_id=campaign["id"])
    for key in ("lead1", "lead2"):
        lead = fixtures.LEADS[key]
        first, second = _inbox(lead.email)
        assert second["Subject"] == f"Re: {first['Subject']}"
        assert second["In-Reply-To"] == first["Message-ID"]
        assert first["Message-ID"] in second["References"]
        assert stand_in_text(2, lead.first_name) in second.get_content()

    # Follow-up 2, three days after that; then the campaign is done for both.
    send_rounds(clock, 2, campaign_id=campaign["id"])
    rows = enrollments(campaign["id"])
    for key in ("lead1", "lead2"):
        lead = fixtures.LEADS[key]
        inbox = _inbox(lead.email)
        assert len(inbox) == 3
        assert inbox[2]["In-Reply-To"] == inbox[0]["Message-ID"]
        assert stand_in_text(3, lead.first_name) in inbox[2].get_content()
        assert rows[lead.email]["status"] == "completed"

    # Nothing is ever sent twice: another pass, later, sends nothing.
    assert run_send(clock.advance(days=1))["sent"] == 0
    assert all(len(_inbox(fixtures.LEADS[k].email)) == 3 for k in ("lead1", "lead2"))


def test_an_approved_first_email_is_marked_sent(api, clock) -> None:
    from conftest import query

    add_sender(api, "send1@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP])
    enroll(api, campaign["id"], ["lead4"])
    send_rounds(clock, 1, campaign_id=campaign["id"])
    row = query("select e.status, e.sent_at from outreach.eo_emails e join outreach.eo_leads l on l.id = e.lead_id "
                "where l.email = :a and e.step = 1", a=fixtures.LEADS["lead4"].email)[0]  # fmt: skip
    assert row["status"] == "sent" and row["sent_at"] is not None
