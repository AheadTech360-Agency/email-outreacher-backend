"""specs/002-sending-rules US6 (FR-025–FR-028): mailbox tags, and a campaign sending only from its chosen mailboxes."""

from email.utils import parseaddr

from conftest import FIRST_STEP, add_sender, enroll, enrollments, follow_up, make_campaign, ok, query, send_rounds, set_tags
from harness import fixtures, mail

A, B, C = "send1@coldbrew.test", "send2@coldbrew.test", "spare1@coldbrew.test"
RULES = {"stopCompany": False}


def _senders_of(campaign_id: str) -> dict[str, str]:
    """lead email -> the mailbox it's assigned to."""
    rows = query("select l.email, a.from_email from outreach.eo_enrollments e join outreach.eo_leads l on l.id = e.lead_id "
                 "join outreach.eo_sender_accounts a on a.id = e.sender_account_id where e.sequence_id = :c", c=campaign_id)  # fmt: skip
    return {r["email"]: r["from_email"] for r in rows}


def _address(key: str) -> str:
    return fixtures.LEADS[key].email


def test_a_campaign_uses_only_mailboxes_with_its_tag(api, clock) -> None:
    add_sender(api, A, tags=["x"])
    add_sender(api, B, tags=["y"])
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES, mailboxes={"tags": ["x"], "senderIds": []})
    assert ok(api.get(f"/campaigns/{campaign['id']}"))["mailboxCount"] == 1
    enroll(api, campaign["id"], ["lead1", "lead2", "lead3"])
    assert set(_senders_of(campaign["id"]).values()) == {A}
    send_rounds(clock, 3, campaign_id=campaign["id"])
    for key in ("lead1", "lead2", "lead3"):
        assert parseaddr(mail.messages(_address(key))[0]["From"])[1] == A


def test_a_mailbox_tagged_later_joins_for_new_leads(api, clock) -> None:
    a = add_sender(api, A, tags=["x"])
    b = add_sender(api, B, tags=["y"])
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES, mailboxes={"tags": ["x"], "senderIds": []})
    enroll(api, campaign["id"], ["lead1", "lead2"])
    set_tags(api, b["id"], ["y", "x"])
    enroll(api, campaign["id"], ["lead3", "lead4"])
    senders = _senders_of(campaign["id"])
    assert senders[_address("lead1")] == A and senders[_address("lead2")] == A
    assert B in {senders[_address("lead3")], senders[_address("lead4")]}  # spread to the mailbox with room
    assert a["id"] != b["id"]


def test_a_tag_plus_a_picked_mailbox(api, clock) -> None:
    add_sender(api, A, tags=["x"])
    add_sender(api, B, tags=["y"])
    c = add_sender(api, C)
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES, mailboxes={"tags": ["x"], "senderIds": [c["id"]]})
    assert ok(api.get(f"/campaigns/{campaign['id']}"))["mailboxCount"] == 2
    enroll(api, campaign["id"], ["lead1", "lead2", "lead3", "lead4"])
    assert set(_senders_of(campaign["id"]).values()) == {A, C}


def test_a_selection_with_no_connected_mailbox_cannot_start_or_take_leads(api, clock) -> None:
    add_sender(api, A, tags=["x"])
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES, mailboxes={"tags": ["nothing-has-this"], "senderIds": []}, activate=False)
    res = api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"})
    assert res.status_code == 409 and "No connected mailbox in this campaign" in res.text
    assert enroll(api, campaign["id"], ["lead1"])["skipped"] == {"No connected mailbox in this campaign": 1}


def test_a_lead_keeps_its_mailbox_for_the_whole_thread(api, clock) -> None:
    add_sender(api, A, tags=["x"])
    b = add_sender(api, B, tags=["x"])
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)], rules=RULES, mailboxes={"tags": ["x"], "senderIds": []})
    enroll(api, campaign["id"], ["lead1", "lead2"])
    senders = _senders_of(campaign["id"])
    on_b = next(e for e, s in senders.items() if s == B)
    send_rounds(clock, 2, campaign_id=campaign["id"])
    set_tags(api, b["id"], [])  # B leaves the campaign's selection
    send_rounds(clock, 2, campaign_id=campaign["id"])  # follow-ups
    inbox = mail.messages(on_b)
    assert len(inbox) == 2 and {parseaddr(m["From"])[1] for m in inbox} == {B}  # the thread stayed on B
    enroll(api, campaign["id"], ["lead3"])
    assert _senders_of(campaign["id"])[_address("lead3")] == A  # new leads only on A now
    assert enrollments(campaign["id"])[on_b]["status"] == "completed"


def test_no_selection_uses_every_connected_mailbox(api, clock) -> None:
    add_sender(api, A, tags=["x"])
    add_sender(api, B)
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES)  # no mailboxes given
    assert ok(api.get(f"/campaigns/{campaign['id']}"))["mailboxCount"] == 2
    enroll(api, campaign["id"], ["lead1", "lead2", "lead3", "lead4"])
    assert set(_senders_of(campaign["id"]).values()) == {A, B}


def test_tags_are_cleaned_and_only_managers_change_them(api, sales_api) -> None:
    sender = add_sender(api, A)
    tagged = set_tags(api, sender["id"], [" Batch-Nov ", "agency a", "batch-nov"])
    assert tagged["tags"] == ["agency a", "batch-nov"]
    assert ok(api.get("/sender-tags")) == ["agency a", "batch-nov"]
    assert [s["fromEmail"] for s in ok(api.get("/senders", params={"tag": "agency a"}))] == [A]
    assert api.patch(f"/senders/{sender['id']}/tags", json={"tags": ["bad/tag!"]}).status_code == 422
    assert sales_api.patch(f"/senders/{sender['id']}/tags", json={"tags": ["x"]}).status_code == 403
