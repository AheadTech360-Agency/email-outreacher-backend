"""specs/003-master-inbox US1 (FR-001–FR-003): one conversation per lead in a campaign; Smart, Non-warmup and All;
filters that combine; search; each workspace sees only its own."""

from conftest import (
    SENDER, add_sender, execute, inbox, inbox_leads, lead_says, query, start_campaign,
)
from harness import fixtures, mail
from harness.ticks import run_read

L = {k: fixtures.LEADS[k].email for k in ("lead1", "lead2", "lead3", "lead4", "lead5", "lead6")}


def _three_answers(api, clock) -> dict:
    """lead1 replies, lead2 is out of the office, lead3 unsubscribes."""
    campaign = start_campaign(api, clock, ["lead1", "lead2", "lead3"])
    lead_says(clock, "lead1", "reply")
    lead_says(clock, "lead2", "out_of_office")
    lead_says(clock, "lead3", "unsubscribe")
    return campaign


def test_a_reply_is_a_row_with_everything_the_list_shows(api, clock) -> None:
    campaign = start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    rows = inbox(api, view="nonwarmup")["items"]
    assert len(rows) == 1
    row = rows[0]
    assert row["lead"]["email"] == L["lead1"] and row["lead"]["name"] == "Mia Lopez" and row["lead"]["company"] == "Glow Med Spa"
    assert row["campaign"] == {"id": campaign["id"], "name": "E2E campaign"}
    assert row["mailbox"]["email"] == SENDER
    assert row["messageCount"] == 2  # email 1 and the reply
    assert row["subject"] == "Re: Quick idea for Glow Med Spa"
    assert row["snippet"].startswith("Thanks, this sounds interesting.")
    assert row["tag"] in ("interested", "not_interested", "neutral") and row["tagSource"] == "auto"
    assert row["unread"] is True and row["archived"] is False and row["handled"] is False
    assert row["latestKind"] == "received" and row["latestType"] == "reply"
    assert row["lastMessageAt"]


def test_smart_shows_only_real_replies_non_warmup_shows_every_answer(api, clock) -> None:
    _three_answers(api, clock)
    assert inbox_leads(api, view="smart") == [L["lead1"]]
    assert sorted(inbox_leads(api, view="nonwarmup")) == sorted([L["lead1"], L["lead2"], L["lead3"]])
    assert sorted(inbox_leads(api)) == [L["lead1"]]  # Smart is the default view
    counts = inbox(api, view="all")["counts"]
    assert counts == {"smart": 1, "unread": 3}
    tags = {r["lead"]["email"]: r["tag"] for r in inbox(api, view="nonwarmup")["items"]}
    assert tags[L["lead2"]] == "out_of_office" and tags[L["lead3"]] == "unsubscribe"


def test_a_bounce_is_listed_without_a_tag_never_in_smart_and_a_delay_notice_is_no_conversation(api, clock) -> None:
    start_campaign(api, clock, ["lead4", "lead5"])
    lead_says(clock, "lead4", "bounce")
    lead_says(clock, "lead5", "bounce", status="4.2.0")
    rows = {r["lead"]["email"]: r for r in inbox(api, view="nonwarmup")["items"]}
    assert list(rows) == [L["lead4"]]
    assert rows[L["lead4"]]["tag"] is None and rows[L["lead4"]]["latestType"] == "bounce"
    assert inbox_leads(api, view="smart") == []


def test_warm_up_mail_is_never_a_conversation_and_all_has_the_warm_up_section(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    warm1 = add_sender(api, "warm1@coldbrew.test", pool="warming")
    warm2 = add_sender(api, "warm2@coldbrew.test", pool="warming")
    # Warm-up mail landing in the sending mailbox (another tool's, recognised by its header) is skipped as today.
    mail.append_at(SENDER, "INBOX", fixtures.warmup_like("warm1@coldbrew.test", SENDER, clock.now), clock.now)
    run_read(clock.advance(minutes=5))
    for view in ("smart", "nonwarmup", "all"):
        assert inbox(api, view=view)["items"] == [], view
    # Coldbrew's own warmer's mail is the All view's warm-up section.
    execute("insert into outreach.eo_warmup_messages (workspace_id, from_account_id, to_account_id, message_id, subject, status, landed_in) "
            "values (cast(:ws as uuid), cast(:a as uuid), cast(:b as uuid), '<w1@coldbrew.test>', 'Catching up next week', 'sent', 'inbox')",
            ws=str(query("select workspace_id from outreach.eo_sender_accounts where id = cast(:a as uuid)", a=warm1["id"])[0]["workspace_id"]),
            a=warm1["id"], b=warm2["id"])  # fmt: skip
    warm = api.get("/inbox/warmup").json()
    assert [(w["from"], w["to"], w["subject"], w["landedIn"]) for w in warm] == [
        ("warm1@coldbrew.test", "warm2@coldbrew.test", "Catching up next week", "inbox")]
    assert warm[0]["sentAt"]


def test_filters_narrow_and_combine(api, clock) -> None:
    first = _three_answers(api, clock)
    add_sender(api, "send2@coldbrew.test")
    second = start_campaign(api, clock, ["lead6"], name="Second campaign", add_mailbox=False)
    lead_says(clock, "lead6", "reply", sender=query(
        "select a.from_email from outreach.eo_enrollments e join outreach.eo_sender_accounts a on a.id = e.sender_account_id "
        "where e.sequence_id = cast(:c as uuid)", c=second["id"])[0]["from_email"])  # fmt: skip
    rows = {r["lead"]["email"]: r for r in inbox(api, view="nonwarmup")["items"]}
    assert set(rows) == {L["lead1"], L["lead2"], L["lead3"], L["lead6"]}

    # Campaign, mailbox and tag.
    assert inbox_leads(api, view="nonwarmup", campaign_id=second["id"]) == [L["lead6"]]
    assert sorted(inbox_leads(api, view="nonwarmup", campaign_id=first["id"])) == sorted([L["lead1"], L["lead2"], L["lead3"]])
    lead6_box = rows[L["lead6"]]["mailbox"]["id"]
    assert L["lead6"] in inbox_leads(api, view="nonwarmup", mailbox_id=lead6_box)
    assert inbox_leads(api, view="nonwarmup", tag="out_of_office") == [L["lead2"]]

    # Unread, and archived (set here directly; the buttons are US5's).
    execute("update outreach.eo_conversations set read_at = now() where lead_id = (select id from outreach.eo_leads where email = :e)", e=L["lead2"])
    assert L["lead2"] not in inbox_leads(api, view="nonwarmup", unread=True)
    execute("update outreach.eo_conversations set archived_at = now() where lead_id = (select id from outreach.eo_leads where email = :e)", e=L["lead3"])
    assert L["lead3"] not in inbox_leads(api, view="nonwarmup")
    assert inbox_leads(api, view="nonwarmup", archived=True) == [L["lead3"]]
    # Combined: unread replies in the first campaign.
    assert inbox_leads(api, view="smart", unread=True, campaign_id=first["id"]) == [L["lead1"]]
    assert inbox_leads(api, view="nonwarmup", campaign_id=second["id"], tag="out_of_office") == []


def test_search_finds_a_name_company_address_or_a_word(api, clock) -> None:
    _three_answers(api, clock)
    assert inbox_leads(api, view="nonwarmup", q="lopez") == [L["lead1"]]  # Mia Lopez
    assert inbox_leads(api, view="nonwarmup", q="Pure Skin") == [L["lead2"]]  # lead2's company
    assert inbox_leads(api, view="nonwarmup", q="lead3@leads") == [L["lead3"]]
    assert inbox_leads(api, view="nonwarmup", q="Thursday") == [L["lead1"]]  # in the reply's text
    assert inbox_leads(api, view="nonwarmup", q="nothing like this") == []


def test_two_replies_are_one_conversation_and_the_latest_sets_the_row(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    clock.advance(hours=2)
    lead_says(clock, "lead1", "reply", text="One more thing: is there a trial?", quote=False)
    rows = inbox(api, view="nonwarmup")["items"]
    assert len(rows) == 1
    assert rows[0]["messageCount"] == 3
    assert rows[0]["snippet"].startswith("One more thing: is there a trial?")


def test_each_workspace_sees_only_its_own(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    # Another workspace with a conversation of its own (rows written directly: the test accounts aren't members).
    execute("""
        with ws as (insert into outreach.eo_workspaces (name) values ('E2E Other Workspace') returning id),
        lead as (insert into outreach.eo_leads (workspace_id, first_name, last_name, email, company, origin, status)
                 select id, 'Otto', 'Other', 'otto@other.test', 'Other Co', 'manual', 'approved' from ws returning id, workspace_id),
        seq as (insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule)
                select id, 'Other campaign', 'active', 'email', '{}'::jsonb from ws returning id),
        enr as (insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, status)
                select lead.workspace_id, seq.id, lead.id, 'stopped' from lead, seq returning id, workspace_id, lead_id, sequence_id)
        insert into outreach.eo_conversations (workspace_id, enrollment_id, lead_id, sequence_id, tag, tag_source, last_message_at, last_reply_at)
        select workspace_id, id, lead_id, sequence_id, 'neutral', 'auto', now(), now() from enr
    """)  # fmt: skip
    assert inbox_leads(api, view="all") == [L["lead1"]]
    assert inbox(api, view="all", q="otto")["items"] == []
    assert inbox(api, view="all")["counts"] == {"smart": 1, "unread": 1}
