"""US3, FR-018: a reply, bounce, unsubscribe or out-of-office that comes back is recognised by the inbox reader, and the
lead's campaigns stop (or carry on, for an auto-reply). Afterwards nothing more is sent to a stopped lead."""

import pytest

from conftest import FIRST_STEP, add_sender, enroll, enrollments, follow_up, make_campaign, query, send_rounds
from harness import fixtures, mail
from harness.ticks import run_read

SENDER = "send1@coldbrew.test"
LEAD1 = fixtures.LEADS["lead1"].email
LEAD2 = fixtures.LEADS["lead2"].email


@pytest.fixture
def emailed(api, clock):
    """A two-step campaign whose first email has gone to lead1 and lead2. Returns (campaign, lead1's first email)."""
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)])
    enroll(api, campaign["id"], ["lead1", "lead2"])
    send_rounds(clock, 2, campaign_id=campaign["id"])
    first = mail.wait_for(LEAD1, lambda m: True, what="email 1")
    return campaign, first


def _events(lead_email: str) -> list[dict]:
    return query("select i.type, i.folder from outreach.eo_inbound_events i join outreach.eo_leads l on l.id = i.lead_id "
                 "where l.email = :e order by i.created_at", e=lead_email)  # fmt: skip


def _answer(kind: str, first, when):
    subject, mid = first["Subject"], mail.message_id(first)
    if kind == "reply":
        return fixtures.reply_from(LEAD1, SENDER, subject, mid, when)
    if kind == "bounce":
        return fixtures.bounce_for(LEAD1, SENDER, mid, subject, when)
    if kind == "unsubscribe":
        return fixtures.unsubscribe_from(LEAD1, SENDER, subject, mid, when)
    return fixtures.out_of_office_from(LEAD1, SENDER, subject, mid, when)


@pytest.mark.parametrize(("kind", "recorded", "stop_reason"), [
    ("reply", "reply", "replied"),
    ("bounce", "bounce", "bounced"),
    ("unsubscribe", "unsubscribe", "unsubscribed"),
])  # fmt: skip
def test_an_answer_stops_the_lead_and_nothing_more_is_sent(emailed, clock, kind, recorded, stop_reason) -> None:
    campaign, first = emailed
    mail.append_at(SENDER, "INBOX", _answer(kind, first, clock.now), clock.now)
    run_read(clock.advance(minutes=5))

    assert [e["type"] for e in _events(LEAD1)] == [recorded]
    row = enrollments(campaign["id"])[LEAD1]
    assert (row["status"], row["stop_reason"]) == ("stopped", stop_reason)

    # Follow-up time: lead2 (no answer) gets it, lead1 gets nothing more.
    send_rounds(clock, 1, campaign_id=campaign["id"])
    assert len(mail.messages(LEAD2)) == 2
    assert len(mail.messages(LEAD1)) == 1


def test_an_out_of_office_reply_is_recorded_and_the_campaign_goes_on(emailed, clock) -> None:
    campaign, first = emailed
    mail.append_at(SENDER, "INBOX", _answer("ooo", first, clock.now), clock.now)
    run_read(clock.advance(minutes=5))

    assert [e["type"] for e in _events(LEAD1)] == ["auto_reply"]
    assert enrollments(campaign["id"])[LEAD1]["status"] == "active"
    send_rounds(clock, 2, campaign_id=campaign["id"])
    assert len(mail.messages(LEAD1)) == 2  # the follow-up still went out


def test_an_answer_read_twice_is_recorded_once(emailed, clock) -> None:
    _, first = emailed
    mail.append_at(SENDER, "INBOX", _answer("reply", first, clock.now), clock.now)
    run_read(clock.advance(minutes=5))
    run_read(clock.advance(minutes=5))
    assert len(_events(LEAD1)) == 1


def test_an_answer_in_the_spam_folder_is_still_found(emailed, clock) -> None:
    campaign, first = emailed
    mail.append_at(SENDER, "Junk", _answer("reply", first, clock.now), clock.now)
    run_read(clock.advance(minutes=5))

    events = _events(LEAD1)
    assert [e["type"] for e in events] == ["reply"]
    assert events[0]["folder"].lower() == "junk"
    assert enrollments(campaign["id"])[LEAD1]["status"] == "stopped"


def test_warm_up_mail_in_a_sending_mailbox_is_never_an_answer(emailed, clock) -> None:
    mail.append_at(SENDER, "INBOX", fixtures.warmup_like("warm1@coldbrew.test", SENDER, clock.now), clock.now)
    run_read(clock.advance(minutes=5))
    assert query("select count(*) as n from outreach.eo_inbound_events")[0]["n"] == 0
