"""specs/002-sending-rules US1 (FR-001–FR-005): each campaign's stop rules, and stopping the rest of the company."""

import pytest

from conftest import ACME, FIRST_STEP, add_sender, enroll, enrollments, execute, follow_up, make_campaign, query, send_rounds
from harness import fixtures, mail
from harness.ticks import run_read

SENDER = "send1@coldbrew.test"
STEPS = [FIRST_STEP, follow_up(2)]


def _address(key: str) -> str:
    return fixtures.LEADS[key].email


def _start(api, clock, keys: list[str], rules: dict | None = None, name: str = "E2E campaign") -> dict:
    """A two-step campaign whose first email has gone to every lead in `keys`."""
    campaign = make_campaign(api, STEPS, rules=rules, name=name)
    assert enroll(api, campaign["id"], keys)["added"] == len(keys)
    send_rounds(clock, len(keys), campaign_id=campaign["id"])
    return campaign


def _first_email(key: str):
    return mail.wait_for(_address(key), lambda m: True, what="email 1")


def _answer(clock, key: str, kind: str = "reply") -> None:
    first = _first_email(key)
    build = {"reply": fixtures.reply_from, "unsubscribe": fixtures.unsubscribe_from}.get(kind)
    msg = (build(_address(key), SENDER, first["Subject"], mail.message_id(first), clock.now) if build
           else fixtures.bounce_for(_address(key), SENDER, mail.message_id(first), first["Subject"], clock.now))  # fmt: skip
    mail.append_at(SENDER, "INBOX", msg, clock.now)
    run_read(clock.advance(minutes=5))


def _status(campaign: dict, key: str) -> tuple[str, str | None]:
    row = enrollments(campaign["id"])[_address(key)]
    return row["status"], row["stop_reason"]


def _follow_ups_go(clock, campaign: dict, expected: int) -> None:
    if expected:
        send_rounds(clock, expected, campaign_id=campaign["id"])


def test_a_reply_stops_the_whole_company(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = _start(api, clock, ACME, rules={"stopCompany": True})
    _answer(clock, "ana")
    assert _status(campaign, "ana") == ("stopped", "replied")
    assert _status(campaign, "ben") == ("stopped", "company_replied")
    assert _status(campaign, "cy") == ("stopped", "company_replied")
    # Nobody at the company gets another email.
    clock.advance(days=3)
    from harness.ticks import run_send

    assert run_send(clock.now)["sent"] == 0
    assert all(len(mail.messages(_address(k))) == 1 for k in ACME)


def test_with_company_stop_off_only_the_replier_stops(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = _start(api, clock, ACME, rules={"stopCompany": False})
    _answer(clock, "ana")
    assert _status(campaign, "ana") == ("stopped", "replied")
    assert _status(campaign, "ben")[0] == "active" and _status(campaign, "cy")[0] == "active"
    _follow_ups_go(clock, campaign, 2)
    assert len(mail.messages(_address("ben"))) == 2 and len(mail.messages(_address("ana"))) == 1


def test_with_stop_on_reply_off_the_replier_keeps_getting_the_campaign(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = _start(api, clock, ["lead1"], rules={"stopOnReply": False, "stopCompany": False})
    _answer(clock, "lead1")
    assert [r["type"] for r in query("select type from outreach.eo_inbound_events")] == ["reply"]
    assert _status(campaign, "lead1")[0] == "active"
    _follow_ups_go(clock, campaign, 1)
    assert len(mail.messages(_address("lead1"))) == 2


def test_with_stop_on_bounce_off_a_bounced_address_is_still_never_emailed(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = _start(api, clock, ["lead1"], rules={"stopOnBounce": False})
    _answer(clock, "lead1", kind="bounce")
    assert [r["type"] for r in query("select type from outreach.eo_inbound_events")] == ["bounce"]
    clock.advance(days=3)
    from harness.ticks import run_send

    run_send(clock.now)
    assert len(mail.messages(_address("lead1"))) == 1
    assert _status(campaign, "lead1") == ("stopped", "bounce_list")


def test_with_stop_on_unsubscribe_off_an_unsubscribed_lead_is_still_never_emailed(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = _start(api, clock, ["lead1"], rules={"stopOnUnsubscribe": False})
    _answer(clock, "lead1", kind="unsubscribe")
    clock.advance(days=3)
    from harness.ticks import run_send

    run_send(clock.now)
    assert len(mail.messages(_address("lead1"))) == 1
    assert _status(campaign, "lead1") == ("stopped", "do_not_contact")


def test_a_free_mail_domain_is_not_a_company(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = _start(api, clock, ["freelancer1", "freelancer2"], rules={"stopCompany": True})
    _answer(clock, "freelancer1")
    assert _status(campaign, "freelancer1") == ("stopped", "replied")
    assert _status(campaign, "freelancer2")[0] == "active"


@pytest.mark.parametrize(("b_company", "cy_after"), [(True, "stopped"), (False, "active")])
def test_each_campaign_follows_its_own_company_setting(api, clock, b_company, cy_after) -> None:
    add_sender(api, SENDER)
    a = make_campaign(api, STEPS, name="A", rules={"stopCompany": True})
    b = make_campaign(api, STEPS, name="B", rules={"stopCompany": b_company})
    enroll(api, a["id"], ["ana", "ben"])
    enroll(api, b["id"], ["cy"])
    send_rounds(clock, 3)
    _answer(clock, "ana")
    assert _status(a, "ben") == ("stopped", "company_replied")
    assert _status(b, "cy")[0] == cy_after


def test_a_campaign_made_before_the_rules_keeps_todays_behaviour(api, clock, fresh) -> None:
    add_sender(api, SENDER)
    # The way code before migration 0046 made a campaign: none of the new columns given.
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) values (cast(:ws as uuid), "
            "'Old campaign', 'active', 'email', cast(:s as jsonb))",
            ws=fresh["workspace_id"], s='{"timezone": "UTC", "start": "00:00", "end": "23:59", "days": [1,2,3,4,5,6,7]}')  # fmt: skip
    cid = str(query("select id from outreach.eo_sequences where name = 'Old campaign'")[0]["id"])
    execute("insert into outreach.eo_sequence_steps (sequence_id, step_order, delay_days, thread_mode, subject, body) values "
            "(cast(:c as uuid), 1, 0, 'new', '{{email1Subject}}', '{{email1Body}}'), (cast(:c as uuid), 2, 2, 'reply', '', '{{followUp}}')",
            c=cid)  # fmt: skip
    campaign = {"id": cid}
    assert enroll(api, cid, ACME)["added"] == 3
    send_rounds(clock, 3, campaign_id=cid)
    _answer(clock, "ana")
    assert _status(campaign, "ana") == ("stopped", "replied")  # stop on reply: on, as today
    assert _status(campaign, "ben")[0] == "active"  # company stop: off, as today
