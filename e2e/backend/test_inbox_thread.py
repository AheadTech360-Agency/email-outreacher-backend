"""specs/003-master-inbox US2 (FR-004–FR-006): the whole conversation, oldest first, with full text; read on open; the
header; answers recorded before the feature; long, HTML-only and attached answers; a removed mailbox."""

import uuid

from conftest import (
    FIRST_STEP, SENDER, conversation, conversation_of, execute, follow_up, lead_says, ok, query, send_rounds, start_campaign,
)
from harness import fixtures


def _with_follow_up(api, clock, key: str = "lead1") -> dict:
    campaign = start_campaign(api, clock, [key], steps=[FIRST_STEP, follow_up(2)])
    clock.advance(days=2)
    send_rounds(clock, 1, campaign_id=campaign["id"])
    return campaign


def test_every_message_oldest_first_with_the_full_text(api, clock) -> None:
    _with_follow_up(api, clock)
    lead_says(clock, "lead1", "quoted")
    cid = conversation_of(api, "lead1")["id"]
    thread = conversation(api, cid)
    msgs = thread["messages"]
    assert [m["kind"] for m in msgs] == ["sent", "sent", "received"]
    assert [m["step"] for m in msgs] == [1, 2, None]
    assert [m["at"] for m in msgs] == sorted(m["at"] for m in msgs)
    runs = query("select subject, body from outreach.eo_step_runs where status = 'sent' order by ran_at")
    assert [(m["subject"], m["body"]) for m in msgs[:2]] == [(r["subject"], r["body"]) for r in runs]
    assert msgs[0]["from"] == SENDER and msgs[0]["to"] == fixtures.LEADS["lead1"].email
    reply = msgs[2]
    assert reply["from"] == fixtures.LEADS["lead1"].email and reply["to"] == SENDER and reply["type"] == "reply"
    assert reply["body"] == "Hi Ava,\n\nGood timing. We are looking at this for next quarter.\nCould you share pricing?\n\nBest,\nMia"
    assert reply["quoted"].startswith("On Mon, 23 Nov 2026") and "> Worth a chat?" in reply["quoted"]
    assert reply["fullTextKept"] is True and reply["truncated"] is False and reply["attachments"] is False


def test_opening_marks_it_read_for_the_workspace(api, sales_api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    row = conversation_of(api, "lead1")
    assert row["unread"] is True
    assert ok(sales_api.post(f"/inbox/conversations/{row['id']}/read", json={"read": True}))["unread"] is False
    assert conversation_of(api, "lead1")["unread"] is False  # shared: the manager sees it read too


def test_the_header_names_the_mailbox_campaign_and_the_leads_status(api, clock) -> None:
    start_campaign(api, clock, ["lead1"], name="Q4 med spas")
    lead_says(clock, "lead1", "reply")
    header = conversation(api, conversation_of(api, "lead1")["id"])["header"]
    assert header == {"mailbox": SENDER, "campaign": "Q4 med spas", "leadStatus": "Stopped: replied", "mailboxGone": False}


def test_an_answer_recorded_before_the_feature_shows_its_snippet(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    execute("update outreach.eo_inbound_events set body = null, quoted = null")
    reply = conversation(api, conversation_of(api, "lead1")["id"])["messages"][-1]
    assert reply["fullTextKept"] is False
    assert reply["body"].startswith("Thanks, this sounds interesting.") and reply["quoted"] == ""


def test_a_long_answer_is_cut_at_100_kb(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "long")
    reply = conversation(api, conversation_of(api, "lead1")["id"])["messages"][-1]
    assert reply["truncated"] is True
    assert len(reply["body"].encode()) + len(reply["quoted"].encode()) <= 100_000
    assert reply["body"].startswith("Here is everything.")


def test_an_html_only_answer_shows_as_plain_text_and_attachments_are_flagged(api, clock) -> None:
    start_campaign(api, clock, ["lead1", "lead2"])
    lead_says(clock, "lead1", "reply", text="Sounds great & timely.\nCall me.", html_only=True, quote=False)
    lead_says(clock, "lead2", "reply", text="Our brochure is attached.", attachment=True, quote=False)
    html = conversation(api, conversation_of(api, "lead1")["id"])["messages"][-1]
    assert html["body"] == "Sounds great & timely.\n\nCall me." and "<p>" not in html["body"]
    attached = conversation(api, conversation_of(api, "lead2")["id"])["messages"][-1]
    assert attached["body"] == "Our brochure is attached." and attached["attachments"] is True


def test_a_removed_mailbox_still_shows_the_conversation(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    cid = conversation_of(api, "lead1")["id"]
    sender_id = query("select id from outreach.eo_sender_accounts where from_email = :e", e=SENDER)[0]["id"]
    ok(api.delete(f"/senders/{sender_id}"))
    thread = conversation(api, cid)
    assert thread["header"]["mailboxGone"] is True and thread["header"]["mailbox"] is None
    assert thread["conversation"]["mailbox"] is None
    assert thread["can"]["answer"] is False and "removed" in thread["can"]["answerReason"]
    assert [m["kind"] for m in thread["messages"]] == ["sent", "received"]


def test_another_workspaces_conversation_is_not_found(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    assert api.get(f"/inbox/conversations/{uuid.uuid4()}").status_code == 404
    cid = conversation_of(api, "lead1")["id"]
    execute("""
        with ws as (insert into outreach.eo_workspaces (name) values ('E2E Other Workspace') returning id)
        update outreach.eo_conversations set workspace_id = (select id from ws) where id = cast(:c as uuid)
    """, c=cid)  # fmt: skip
    assert api.get(f"/inbox/conversations/{cid}").status_code == 404
    assert api.post(f"/inbox/conversations/{cid}/read", json={"read": True}).status_code == 404
