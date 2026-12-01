"""specs/003-master-inbox US3 (FR-007–FR-009, contracts/email-answer-forward.md): an answer goes from the mailbox the
lead was emailed from, in the same thread, with the signature; it's in the conversation, counted, and handled; it's
refused, with the reason and nothing stored, when it can't or mustn't be sent."""

from conftest import (
    SENDER, answer, conversation, conversation_of, enrollments, inbox_leads, lead_says, ok, query, received, start_campaign,
)
from harness import fixtures, mail
from harness.ticks import run_read

LEAD1 = fixtures.LEADS["lead1"].email


def _replied(api, clock, key: str = "lead1"):
    campaign = start_campaign(api, clock, [key])
    said = lead_says(clock, key, "reply")
    return campaign, said, conversation_of(api, key)["id"]


def _usage() -> int:
    return int(query("select coalesce(sum(sent), 0) as n from outreach.eo_sender_usage")[0]["n"])


def test_the_answer_arrives_from_the_right_mailbox_in_the_thread_with_the_signature(api, sales_api, clock) -> None:
    _, said, cid = _replied(api, clock)
    first = mail.messages(LEAD1)[0]
    res = answer(sales_api, cid, "Happy to. Does Thursday at 3pm work?")
    assert res.status_code == 201, res.text
    got = mail.wait_for(LEAD1, lambda m: "Thursday at 3pm" in m.get_content(), what="the answer")
    assert SENDER in got["From"] and "Ava Brooks" in got["From"]  # the persona's name (the mailbox has none of its own)
    assert got["Subject"] == "Re: Quick idea for Glow Med Spa"
    assert got["In-Reply-To"] == said["Message-ID"]
    refs = got["References"].split()
    assert refs[0] == first["Message-ID"] and refs[-1] == said["Message-ID"]
    body = got.get_content().replace("\r\n", "\n")
    assert body.rstrip().endswith(fixtures.PERSONA_SIGNATURE)
    assert got["List-Unsubscribe-Post"] is None and got["List-Unsubscribe"].startswith("<mailto:")
    assert "http" not in body  # no unsubscribe link, no tracking


def test_the_answer_shows_in_the_conversation_and_takes_it_out_of_smart(api, sales_api, clock) -> None:
    _, _, cid = _replied(api, clock)
    assert inbox_leads(api, view="smart") == [LEAD1]
    out = ok(answer(sales_api, cid, "Thanks Mia, sending times now."))
    assert out["message"]["kind"] == "answer" and out["message"]["sentBy"]["name"] == fixtures.SALES.name
    assert out["conversation"]["handled"] is True and out["conversation"]["unread"] is False
    thread = conversation(api, cid)
    assert [m["kind"] for m in thread["messages"]] == ["sent", "received", "answer"]
    assert thread["messages"][-1]["body"].startswith("Thanks Mia, sending times now.")
    assert thread["messages"][-1]["from"] == SENDER and thread["messages"][-1]["to"] == LEAD1
    assert inbox_leads(api, view="smart") == []
    # A newer reply from the lead needs someone again.
    clock.advance(hours=1)
    lead_says(clock, "lead1", "reply", text="Great, Thursday then.", quote=False)
    assert inbox_leads(api, view="smart") == [LEAD1]


def test_a_paused_or_removed_mailbox_refuses_the_answer_and_nothing_is_stored(api, sales_api, clock) -> None:
    _, _, cid = _replied(api, clock)
    sender_id = str(query("select id from outreach.eo_sender_accounts where from_email = :e", e=SENDER)[0]["id"])
    before = len(mail.messages(LEAD1))
    ok(api.patch(f"/senders/{sender_id}/status", json={"paused": True}))
    res = answer(sales_api, cid, "This shouldn't go.")
    assert res.status_code == 409 and "can't send right now" in res.json()["detail"]
    ok(api.delete(f"/senders/{sender_id}"))
    res = answer(sales_api, cid, "This shouldn't go either.")
    assert res.status_code == 409 and "has been removed" in res.json()["detail"]
    assert query("select count(*) as n from outreach.eo_inbox_messages")[0]["n"] == 0
    assert len(mail.messages(LEAD1)) == before


def test_an_answer_counts_toward_the_mailbox_and_never_moves_the_campaign(api, sales_api, clock) -> None:
    campaign, _, cid = _replied(api, clock)
    usage, runs = _usage(), query("select count(*) as n from outreach.eo_step_runs")[0]["n"]
    keep = {k: enrollments(campaign["id"])[LEAD1][k] for k in ("status", "stop_reason", "next_step_order", "next_run_at")}
    ok(answer(sales_api, cid, "Sure thing."))
    assert _usage() == usage + 1
    assert query("select count(*) as n from outreach.eo_step_runs")[0]["n"] == runs
    assert {k: enrollments(campaign["id"])[LEAD1][k] for k in keep} == keep


def test_an_address_on_either_list_is_refused(api, sales_api, clock) -> None:
    start_campaign(api, clock, ["lead1", "lead2"])
    lead_says(clock, "lead1", "reply")
    lead_says(clock, "lead2", "reply")
    ok(api.post("/bounces", json={"keyType": "email", "keyValue": LEAD1}))
    res = answer(sales_api, conversation_of(api, "lead1")["id"], "Hello?")
    assert res.status_code == 409 and "bounce list" in res.json()["detail"]
    lead2 = fixtures.LEADS["lead2"].email
    ok(api.post("/exclusions", json={"keyType": "email", "value": lead2, "reason": "do_not_contact"}))
    res = answer(sales_api, conversation_of(api, "lead2")["id"], "Hello?")
    assert res.status_code == 409 and "do-not-contact list" in res.json()["detail"]
    assert conversation(api, conversation_of(api, "lead2")["id"])["can"]["answer"] is False


def test_the_leads_answer_back_joins_the_same_conversation(api, sales_api, clock) -> None:
    _, _, cid = _replied(api, clock)
    ok(answer(sales_api, cid, "What day suits you?"))
    ours = mail.wait_for(LEAD1, lambda m: "What day suits you?" in m.get_content(), what="the answer")
    # Their assistant answers from another address, pointing only at our answer.
    back = fixtures.reply_from("assistant@glow-med-spa.test", SENDER, "Quick idea for Glow Med Spa", ours["Message-ID"], clock.now,
                               text="Mia is free on Friday.", quote=False)  # fmt: skip
    mail.append_at(SENDER, "INBOX", back, clock.now)
    run_read(clock.advance(minutes=5))
    row = conversation_of(api, "lead1")
    assert row["id"] == cid and row["messageCount"] == 4 and row["snippet"].startswith("Mia is free on Friday.")


def test_two_answers_in_a_row_both_go_and_both_show(api, sales_api, clock) -> None:
    _, _, cid = _replied(api, clock)
    assert answer(sales_api, cid, "First answer.").status_code == 201
    assert answer(sales_api, cid, "Second answer.").status_code == 201
    mail.wait_for(LEAD1, lambda m: "Second answer." in m.get_content(), what="the second answer")
    assert sum("answer." in m.get_content() for m in received(LEAD1)) == 2
    assert [m["kind"] for m in conversation(api, cid)["messages"]][-2:] == ["answer", "answer"]


def test_a_bounce_only_conversation_has_nothing_to_answer(api, sales_api, clock) -> None:
    start_campaign(api, clock, ["lead4"])
    lead_says(clock, "lead4", "bounce")
    cid = conversation_of(api, "lead4")["id"]
    res = answer(sales_api, cid, "Hello?")
    assert res.status_code == 409 and "no message from the lead" in res.json()["detail"]


def test_an_empty_answer_is_refused(api, sales_api, clock) -> None:
    _, _, cid = _replied(api, clock)
    assert answer(sales_api, cid, "   ").status_code == 422
