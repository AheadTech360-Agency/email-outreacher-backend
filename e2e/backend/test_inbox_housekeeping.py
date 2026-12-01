"""specs/003-master-inbox US5 (FR-013–FR-017): mark unread, archive and unarchive, forward, unsubscribe, remove from the
blacklist (Management and admins only), and a Prospector refused everywhere."""

from conftest import (
    SENDER, blacklist, conversation, conversation_of, enrollments, forward, inbox_leads, lead_says, ok, query, start_campaign,
)
from harness import fixtures, mail
from harness.ticks import run_send

LEAD1 = fixtures.LEADS["lead1"].email


def _replied(api, clock, keys=("lead1",)):
    campaign = start_campaign(api, clock, list(keys))
    for key in keys:
        lead_says(clock, key, "reply")
    return campaign, conversation_of(api, keys[0])["id"]


def test_mark_unread_brings_it_back_to_the_unread_filter(api, sales_api, clock) -> None:
    _, cid = _replied(api, clock)
    ok(sales_api.post(f"/inbox/conversations/{cid}/read", json={"read": True}))
    assert inbox_leads(api, view="nonwarmup", unread=True) == []
    out = ok(sales_api.post(f"/inbox/conversations/{cid}/read", json={"read": False}))
    assert out["unread"] is True
    assert inbox_leads(api, view="nonwarmup", unread=True) == [LEAD1]


def test_archive_hides_it_unarchive_and_a_new_message_bring_it_back(api, sales_api, clock) -> None:
    _, cid = _replied(api, clock)
    ok(sales_api.post(f"/inbox/conversations/{cid}/read", json={"read": True}))
    out = ok(sales_api.post(f"/inbox/conversations/{cid}/archive", json={"archived": True}))
    assert out["archived"] is True and out["handled"] is True
    assert inbox_leads(api, view="smart") == [] and inbox_leads(api, view="nonwarmup") == []
    assert inbox_leads(api, view="nonwarmup", archived=True) == [LEAD1]
    ok(sales_api.post(f"/inbox/conversations/{cid}/archive", json={"archived": False}))
    assert inbox_leads(api, view="nonwarmup") == [LEAD1]
    # Archived again, then the lead writes: back, unarchived and unread.
    ok(sales_api.post(f"/inbox/conversations/{cid}/archive", json={"archived": True}))
    clock.advance(hours=1)
    lead_says(clock, "lead1", "reply", text="Following up on my note.", quote=False)
    row = conversation_of(api, "lead1")
    assert row["archived"] is False and row["unread"] is True
    assert inbox_leads(api, view="smart") == [LEAD1]


def test_forwarding_sends_the_message_on_from_the_conversations_mailbox(api, sales_api, clock) -> None:
    _, cid = _replied(api, clock)
    reply = conversation(api, cid)["messages"][-1]
    res = forward(sales_api, cid, {"kind": "received", "id": reply["id"]}, fixtures.FORWARD_TO, note="Can you take this one?")
    assert res.status_code == 201, res.text
    assert res.json()["message"]["kind"] == "forward" and res.json()["message"]["listed"] is False
    got = mail.wait_for(fixtures.FORWARD_TO, lambda m: True, what="the forward")
    assert SENDER in got["From"]
    assert got["Subject"] == "Fwd: Re: Quick idea for Glow Med Spa"
    assert got["In-Reply-To"] is None
    body = got.get_content()
    assert body.startswith("Can you take this one?")
    assert "---------- Forwarded message ----------" in body
    assert f"From: {LEAD1}" in body or f"<{LEAD1}>" in body
    assert "Subject: Re: Quick idea for Glow Med Spa" in body and f"To: {SENDER}" in body
    assert "Thanks, this sounds interesting. Can we talk Thursday?" in body
    note = conversation(api, cid)["messages"][-1]
    assert note["kind"] == "forward" and note["to"] == fixtures.FORWARD_TO and note["note"] == "Can you take this one?"
    assert note["sentBy"]["name"] == fixtures.SALES.name


def test_a_forward_to_a_listed_address_goes_but_is_noted_and_a_foreign_source_is_refused(api, sales_api, clock) -> None:
    _, cid = _replied(api, clock, keys=("lead1", "lead2"))
    ok(api.post("/exclusions", json={"keyType": "email", "value": fixtures.FORWARD_TO, "reason": "do_not_contact"}))
    first = conversation(api, cid)["messages"][0]  # the campaign's email 1 (a sent message)
    out = forward(sales_api, cid, {"kind": "sent", "id": first["id"]}, fixtures.FORWARD_TO)
    assert out.status_code == 201 and out.json()["message"]["listed"] is True
    mail.wait_for(fixtures.FORWARD_TO, lambda m: True, what="the forward")
    other = conversation(api, conversation_of(api, "lead2")["id"])["messages"][-1]
    assert forward(sales_api, cid, {"kind": "received", "id": other["id"]}, fixtures.FORWARD_TO).status_code == 404
    assert forward(sales_api, cid, {"kind": "received", "id": first["id"]}, "not an address").status_code == 422


def test_unsubscribe_lists_the_lead_stops_their_campaigns_and_tags_it(api, sales_api, clock) -> None:
    # A campaign set not to stop on a reply: the lead is still in it after answering, until they're unsubscribed.
    campaign = start_campaign(api, clock, ["lead1"], rules={"stopOnReply": False, "stopCompany": False})
    # Asking to stop in words the reply recognition doesn't catch: a person unsubscribes them from the inbox.
    lead_says(clock, "lead1", "reply", text="We're all set, no more of these please.", quote=False)
    cid = conversation_of(api, "lead1")["id"]
    assert enrollments(campaign["id"])[LEAD1]["status"] == "active"
    out = ok(sales_api.post(f"/inbox/conversations/{cid}/unsubscribe"))
    assert out["added"] is True and out["stopped"] == 1
    assert out["conversation"]["tag"] == "unsubscribe" and out["conversation"]["tagSource"] == "person"
    entry = next(e for e in blacklist(api) if e["keyValue"] == LEAD1)
    assert entry["reason"] == "unsubscribed" and entry["source"] == "master_inbox"
    assert entry["lead"]["id"] and entry["campaign"]["id"] == campaign["id"]
    assert (enrollments(campaign["id"])[LEAD1]["status"], enrollments(campaign["id"])[LEAD1]["stop_reason"]) == ("stopped", "unsubscribed")
    before = len(mail.messages(LEAD1))
    clock.advance(days=3)
    run_send(clock.now)
    assert len(mail.messages(LEAD1)) == before
    # Again: the entry stays as it was.
    assert ok(sales_api.post(f"/inbox/conversations/{cid}/unsubscribe"))["added"] is False


def test_a_manager_removes_the_lead_from_the_blacklist_sales_cant(api, sales_api, clock) -> None:
    campaign, cid = _replied(api, clock)
    ok(sales_api.post(f"/inbox/conversations/{cid}/unsubscribe"))
    ok(api.post("/exclusions", json={"keyType": "domain", "value": "leads.test", "reason": "do_not_contact"}))
    assert conversation(api, cid)["can"]["removeFromBlacklist"] is True
    assert conversation(sales_api, cid)["can"]["removeFromBlacklist"] is False
    assert sales_api.delete(f"/inbox/conversations/{cid}/blacklist").status_code == 403
    assert ok(api.delete(f"/inbox/conversations/{cid}/blacklist")) == {"removed": 1}
    values = {e["keyValue"] for e in blacklist(api)}
    assert LEAD1 not in values and "leads.test" in values  # the domain entry stays
    assert enrollments(campaign["id"])[LEAD1]["status"] == "stopped"


def test_a_prospector_gets_nothing_from_the_inbox(api, prospector_api, clock) -> None:
    _, cid = _replied(api, clock)
    calls = [
        ("GET", "/inbox/conversations", None), ("GET", "/inbox/warmup", None), ("GET", f"/inbox/conversations/{cid}", None),
        ("POST", f"/inbox/conversations/{cid}/read", {"read": True}), ("POST", f"/inbox/conversations/{cid}/archive", {"archived": True}),
        ("PUT", f"/inbox/conversations/{cid}/tag", {"tag": "interested"}), ("POST", f"/inbox/conversations/{cid}/answer", {"body": "Hi"}),
        ("POST", f"/inbox/conversations/{cid}/forward", {"source": {"kind": "received", "id": cid}, "to": "a@b.test", "note": ""}),
        ("POST", f"/inbox/conversations/{cid}/unsubscribe", None), ("DELETE", f"/inbox/conversations/{cid}/blacklist", None),
    ]  # fmt: skip
    for method, path, body in calls:
        res = prospector_api.request(method, path, json=body)
        assert res.status_code == 403, (method, path, res.status_code)
    assert query("select count(*) as n from outreach.eo_inbox_messages")[0]["n"] == 0
