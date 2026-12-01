"""specs/002-sending-rules US2 (FR-006–FR-011): the bounce list and the blacklist (Coldbrew's do-not-contact list).

Bounces at send time need a server that refuses recipients: these tests send through the harness's SMTP gate
(127.0.0.1:3466), which answers 550 5.1.1 for @bounce.test and 451 4.2.0 for @later.test."""

from datetime import timedelta

from conftest import (
    FIRST_STEP, add_sender, blacklist, bounces, enroll, enrollments, execute, follow_up, make_campaign, ok, query, send_rounds,
)  # fmt: skip
from harness import fixtures, mail
from harness.settings import PORTS
from harness.ticks import run_read, run_send

SENDER = "send1@coldbrew.test"


def _due_now(clock, campaign_id: str) -> None:
    clock.catch_up()
    execute("update outreach.eo_enrollments set next_run_at = :t where sequence_id = :c and status = 'active'", t=clock.now, c=campaign_id)


def _runs(lead_email: str) -> list[dict]:
    return query("select r.status, r.error from outreach.eo_step_runs r join outreach.eo_enrollments e on e.id = r.enrollment_id "
                 "join outreach.eo_leads l on l.id = e.lead_id where l.email = :e order by r.ran_at", e=lead_email)  # fmt: skip


def _status(campaign_id: str, email: str) -> tuple[str, str | None]:
    row = enrollments(campaign_id)[email]
    return row["status"], row["stop_reason"]


def test_a_recipient_refused_for_good_at_send_time_is_a_bounce(api, clock) -> None:
    add_sender(api, SENDER, smtp_port=PORTS["smtp_gate"])
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)])
    enroll(api, campaign["id"], ["nobody"])
    _due_now(clock, campaign["id"])
    run_send(clock.now)

    address = fixtures.LEADS["nobody"].email
    assert [r["status"] for r in _runs(address)] == ["bounced"]
    entry = next(b for b in bounces(api) if b["keyValue"] == address)
    assert entry["keyType"] == "email" and entry["source"] == "send_refused"
    assert "550" in entry["detail"] and entry["campaign"]["id"] == campaign["id"]
    assert _status(campaign["id"], address) == ("stopped", "bounced")


def test_a_temporary_refusal_is_retried_and_not_listed(api, clock) -> None:
    add_sender(api, SENDER, smtp_port=PORTS["smtp_gate"])
    campaign = make_campaign(api, [FIRST_STEP])
    enroll(api, campaign["id"], ["slow"])
    _due_now(clock, campaign["id"])
    run_send(clock.now)

    address = fixtures.LEADS["slow"].email
    assert [r["status"] for r in _runs(address)] == ["failed"]
    assert all(b["keyValue"] != address for b in bounces(api))
    row = enrollments(campaign["id"])[address]
    assert row["status"] == "active" and row["next_run_at"] > clock.now  # tried again later, as today


def _emailed(api, clock, key: str = "lead1"):
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)])
    enroll(api, campaign["id"], [key])
    send_rounds(clock, 1, campaign_id=campaign["id"])
    return campaign, mail.wait_for(fixtures.LEADS[key].email, lambda m: True, what="email 1")


def test_a_permanent_delivery_notice_puts_the_address_on_the_bounce_list(api, clock) -> None:
    campaign, first = _emailed(api, clock)
    address = fixtures.LEADS["lead1"].email
    mail.append_at(SENDER, "INBOX", fixtures.bounce_for(address, SENDER, mail.message_id(first), first["Subject"], clock.now), clock.now)
    run_read(clock.advance(minutes=5))
    entry = next(b for b in bounces(api) if b["keyValue"] == address)
    assert entry["source"] == "delivery_notice"
    assert _status(campaign["id"], address) == ("stopped", "bounced")


def test_a_delayed_delivery_notice_stops_nothing_and_lists_nothing(api, clock) -> None:
    campaign, first = _emailed(api, clock)
    address = fixtures.LEADS["lead1"].email
    notice = fixtures.bounce_for(address, SENDER, mail.message_id(first), first["Subject"], clock.now, status="4.2.0")
    mail.append_at(SENDER, "INBOX", notice, clock.now)
    run_read(clock.advance(minutes=5))
    assert [r["type"] for r in query("select type from outreach.eo_inbound_events")] == ["deferred"]
    assert bounces(api) == []
    assert _status(campaign["id"], address)[0] == "active"


def test_an_address_on_the_bounce_list_is_never_enrolled_or_emailed(api, clock) -> None:
    add_sender(api, SENDER)
    first = make_campaign(api, [FIRST_STEP, follow_up(2)], name="First")
    enroll(api, first["id"], ["lead2"])
    address = fixtures.LEADS["lead2"].email
    # Listed by hand while already enrolled: checked again just before the send.
    ok(api.post("/bounces", json={"keyType": "email", "keyValue": address}))
    _due_now(clock, first["id"])
    assert run_send(clock.now)["sent"] == 0
    assert mail.messages(address) == []
    assert _status(first["id"], address) == ("stopped", "bounce_list")

    second = make_campaign(api, [FIRST_STEP], name="Second")
    assert enroll(api, second["id"], ["lead2"])["skipped"] == {"On the bounce list": 1}


def test_an_unsubscribe_reply_goes_on_the_do_not_contact_list(api, clock) -> None:
    campaign, first = _emailed(api, clock)
    address = fixtures.LEADS["lead1"].email
    msg = fixtures.unsubscribe_from(address, SENDER, first["Subject"], mail.message_id(first), clock.now)
    mail.append_at(SENDER, "INBOX", msg, clock.now)
    run_read(clock.advance(minutes=5))
    entry = next(e for e in blacklist(api) if e["keyValue"] == address)
    assert (entry["keyType"], entry["reason"], entry["source"]) == ("email", "unsubscribed", "reply_classification")
    assert entry["campaign"]["id"] == campaign["id"] and entry["lead"]["email"] == address


def test_a_domain_entry_blocks_everyone_there_until_removed(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP])
    entry = ok(api.post("/exclusions", json={"keyType": "domain", "value": fixtures.COMPANY_DOMAIN, "reason": "do_not_contact"}))
    assert enroll(api, campaign["id"], ["ana", "ben"])["skipped"] == {"On the do-not-contact list": 2}
    assert api.delete(f"/exclusions/{entry['id']}").status_code == 204
    assert enroll(api, campaign["id"], ["ana", "ben"])["added"] == 2


def test_a_bounce_list_entry_can_be_removed(api, clock) -> None:
    add_sender(api, SENDER)
    entry = ok(api.post("/bounces", json={"keyType": "domain", "keyValue": "leads.test"}))
    campaign = make_campaign(api, [FIRST_STEP])
    assert enroll(api, campaign["id"], ["lead3"])["skipped"] == {"On the bounce list": 1}
    assert api.delete(f"/bounces/{entry['id']}").status_code == 204
    assert enroll(api, campaign["id"], ["lead3"])["added"] == 1


def test_sales_see_both_lists_but_cannot_change_them(api, sales_api) -> None:
    ok(api.post("/bounces", json={"keyType": "email", "keyValue": "gone@leads.test"}))
    assert [b["keyValue"] for b in ok(sales_api.get("/bounces"))["items"]] == ["gone@leads.test"]
    assert isinstance(ok(sales_api.get("/exclusions")), list)
    assert sales_api.post("/bounces", json={"keyType": "email", "keyValue": "x@leads.test"}).status_code == 403
    assert sales_api.post("/exclusions", json={"keyType": "email", "value": "x@leads.test"}).status_code == 403
