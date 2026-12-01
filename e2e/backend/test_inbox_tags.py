"""specs/003-master-inbox US4 (FR-010–FR-012, SC-005): tags. Out of office and Unsubscribe from the reply recognition;
Interested / Not interested / Neutral from the AI (the harness's stand-in, harness.ticks.stand_in_tagger); Neutral when
the AI fails or isn't sure; every tagging on the usage ledger; a person's tag is never replaced."""

import asyncio

from conftest import (
    SENDER, conversation, conversation_of, inbox_leads, lead_says, ok, query, set_tag, start_campaign,
)
from harness import fixtures, mail
from harness.ticks import STAND_IN_MODEL, run_read

L = {k: fixtures.LEADS[k].email for k in ("lead1", "lead2", "lead3", "lead4", "lead5")}


def _tag(api, key: str) -> str | None:
    return conversation_of(api, key)["tag"]


def _calls() -> list[dict]:
    return query("select * from outreach.eo_provider_calls where action = 'Tag replies' order by called_at")


def test_out_of_office_and_unsubscribe_come_from_the_reply_recognition(api, clock) -> None:
    start_campaign(api, clock, ["lead1", "lead2"])
    lead_says(clock, "lead1", "out_of_office")
    lead_says(clock, "lead2", "unsubscribe")
    assert _tag(api, "lead1") == "out_of_office" and _tag(api, "lead2") == "unsubscribe"
    assert _calls() == []  # no AI for these


def test_the_ai_tags_real_replies_and_falls_back_to_neutral(api, clock) -> None:
    start_campaign(api, clock, ["lead1", "lead2", "lead3", "lead4", "lead5"])
    lead_says(clock, "lead1", "interested")
    lead_says(clock, "lead2", "not_interested")
    lead_says(clock, "lead3", "reply", text="Maybe later this year.", quote=False)
    lead_says(clock, "lead4", "reply", text="Hmm. [ai-unsure]", quote=False)
    lead_says(clock, "lead5", "reply", text="Sure. [ai-fails]", quote=False)
    tags = {k: _tag(api, k) for k in L}
    assert tags == {"lead1": "interested", "lead2": "not_interested", "lead3": "neutral", "lead4": "neutral", "lead5": "neutral"}
    assert all(conversation_of(api, k)["tagSource"] == "auto" for k in L)

    calls = _calls()
    assert len(calls) == 5
    assert {c["model"] for c in calls} == {STAND_IN_MODEL} and {c["provider"] for c in calls} == {"claude"}
    by_lead = {str(c["lead_id"]): c for c in calls}
    failed = by_lead[str(query("select id from outreach.eo_leads where email = :e", e=L["lead5"])[0]["id"])]
    assert failed["status"] == "failed"
    assert sum(c["status"] == "succeeded" for c in calls) == 4
    assert all(c["input_tokens"] == 40 and c["output_tokens"] == 3 for c in calls if c["status"] == "succeeded")

    # Another inbox pass over the same mail tags nothing twice.
    run_read(clock.advance(minutes=5))
    assert len(_calls()) == 5


def test_the_reply_is_in_the_inbox_before_the_ai_answers(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    seen: list[tuple] = []

    def conversations_now() -> list[dict]:
        """What another connection sees in the database (its own engine: the pass is using the shared one)."""

        async def run():
            from sqlalchemy import text
            from sqlalchemy.ext.asyncio import create_async_engine

            from config import get_settings
            from database import to_async_url

            url, args = to_async_url(get_settings().database_url)
            engine = create_async_engine(url, connect_args=args | {"statement_cache_size": 0})
            try:
                async with engine.connect() as conn:
                    return [dict(r) for r in (await conn.execute(text("select tag, tag_source from outreach.eo_conversations"))).mappings()]
            finally:
                await engine.dispose()

        return asyncio.run(run())

    async def checking_tagger(reply_text: str, answered_text: str):
        from harness.ticks import stand_in_tagger

        seen.append((await asyncio.to_thread(conversations_now), reply_text, answered_text))
        return await stand_in_tagger(reply_text, answered_text)

    lead_says(clock, "lead1", "interested", read=False)
    run_read(clock.advance(minutes=5), tag=checking_tagger)
    (rows, reply_text, answered_text), = seen
    assert rows == [{"tag": "neutral", "tag_source": "auto"}]
    # The AI reads what the lead wrote, without the quoted email, and the email it answers.
    assert reply_text == "Yes, I'm interested in this. Send me a time."
    assert "E2E first email number 1 for Glow Med Spa." in answered_text
    assert _tag(api, "lead1") == "interested"


def test_a_persons_tag_is_kept_with_who_and_when_and_never_replaced(api, sales_api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "reply")
    cid = conversation_of(api, "lead1")["id"]
    out = ok(set_tag(sales_api, cid, "interested"))
    assert out["tag"] == "interested" and out["tagSource"] == "person"
    row = query("select c.tag_set_by, c.tag_set_at, u.name from outreach.eo_conversations c join outreach.eo_users u on u.id = c.tag_set_by")[0]
    assert row["name"] == fixtures.SALES.name and row["tag_set_at"] is not None
    assert conversation(api, cid)["tagSetBy"] == fixtures.SALES.name
    for kind in ("not_interested", "out_of_office", "unsubscribe"):
        clock.advance(hours=1)
        lead_says(clock, "lead1", kind)
        assert _tag(api, "lead1") == "interested", kind


def test_the_newest_reply_decides_the_automatic_tag(api, clock) -> None:
    start_campaign(api, clock, ["lead1"])
    first = mail.messages(L["lead1"])[-1]
    subject = first["Subject"]
    early = fixtures.interested_reply(L["lead1"], SENDER, subject, first["Message-ID"], clock.now)
    late = fixtures.not_interested_reply(L["lead1"], SENDER, subject, first["Message-ID"], clock.advance(minutes=30))
    mail.append_at(SENDER, "INBOX", early, clock.now)
    mail.append_at(SENDER, "INBOX", late, clock.now)
    run_read(clock.advance(minutes=5))  # both in one pass
    assert _tag(api, "lead1") == "not_interested"


def test_an_unknown_tag_is_refused_and_the_tag_filter_lists_one_tag(api, sales_api, clock) -> None:
    start_campaign(api, clock, ["lead1", "lead2"])
    lead_says(clock, "lead1", "interested")
    lead_says(clock, "lead2", "not_interested")
    assert set_tag(sales_api, conversation_of(api, "lead1")["id"], "hot").status_code == 422
    assert inbox_leads(api, view="nonwarmup", tag="interested") == [L["lead1"]]
    assert inbox_leads(api, view="nonwarmup", tag="not_interested") == [L["lead2"]]


def test_without_an_ai_key_a_reply_stays_neutral_and_nothing_is_recorded(api, clock) -> None:
    """The real tagger is used when read_inboxes isn't given one; the harness has no Claude key (PROVIDER_KEYS blank)."""
    import asyncio

    start_campaign(api, clock, ["lead1"])
    lead_says(clock, "lead1", "interested", read=False)

    async def _quiet(lead) -> bool:
        return False

    async def read_with_the_default_tagger():
        from config import get_settings
        from database import get_engine, get_sessionmaker
        from services.own_sending import read_inboxes

        assert not get_settings().anthropic_api_key
        try:
            async with get_sessionmaker()() as session:
                await read_inboxes(session, now=clock.advance(minutes=5), alert=_quiet, warmup_markers=[])
        finally:
            await get_engine().dispose()

    asyncio.run(read_with_the_default_tagger())
    assert _tag(api, "lead1") == "neutral"
    assert _calls() == []
