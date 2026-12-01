"""specs/002-sending-rules US8 (FR-032): "Include recipient name" puts the lead's name in the To field.

Note: the code for this (Outgoing.to_name) landed with US3's build_message change (T029), so these tests were written
after it; they check the delivered email as it arrives."""

from email.utils import parseaddr

from conftest import FIRST_STEP, add_sender, enroll, execute, make_campaign, send_rounds
from harness import fixtures, mail

SENDER = "send1@coldbrew.test"


def _to(api, clock, rules: dict, key: str = "lead1") -> str:
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP], rules=rules | {"stopCompany": False})
    enroll(api, campaign["id"], [key])
    send_rounds(clock, 1, campaign_id=campaign["id"])
    return mail.messages(fixtures.LEADS[key].email)[0]["To"]


def test_the_name_goes_in_to_when_on(api, clock) -> None:
    lead = fixtures.LEADS["lead1"]
    to = _to(api, clock, {"includeRecipientName": True})
    assert parseaddr(to) == (f"{lead.first_name} {lead.last_name}", lead.email)


def test_a_lead_with_no_name_gets_the_bare_address(api, clock) -> None:
    lead = fixtures.LEADS["lead2"]
    execute("update outreach.eo_leads set first_name = '', last_name = '' where email = :e", e=lead.email)
    assert _to(api, clock, {"includeRecipientName": True}, key="lead2") == lead.email


def test_off_by_default_the_bare_address(api, clock) -> None:
    assert _to(api, clock, {}) == fixtures.LEADS["lead1"].email
