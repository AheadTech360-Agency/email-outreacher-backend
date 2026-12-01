"""specs/004-sequence-variants US3 triggers (FR-013, FR-015, FR-019): a tag (a person's; the AI's only when the
subsequence allows it), finishing the campaign without a reply, a phrase in a reply. Each lead runs each once."""

from conftest import (
    FIRST_STEP, campaign_with_subsequences, conversation_of, lead_says, ok, set_tag, subsequence_runs, subsequence_story, tick,
)
from harness import fixtures, mail

BOOKING = {"name": "Booking link", "trigger": "tag", "tag": "interested", "steps": [{"delayDays": 0, "body": "Here is my calendar: cal.test/ava"}]}


def _got(key: str, words: str) -> int:
    return sum(words in m.get_content() for m in mail.messages(fixtures.LEADS[key].email))


def test_a_person_setting_the_tag_starts_it(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1"], [BOOKING])
    lead_says(clock, "lead1", "reply")  # the stand-in AI tags it Neutral
    assert subsequence_runs(campaign["id"]) == []
    ok(set_tag(sales_api, conversation_of(api, "lead1")["id"], "interested"))
    assert [r["name"] for r in subsequence_runs(campaign["id"])] == ["Booking link"]
    tick(clock)
    assert _got("lead1", "cal.test/ava") == 1


def test_an_ai_tag_starts_it_only_when_the_subsequence_allows_it(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2"], [BOOKING, BOOKING | {"name": "Booking (AI)", "aiTags": True,
                                                                                                "tag": "not_interested"}])
    lead_says(clock, "lead1", "interested")  # the AI says Interested: "Booking link" (person only) doesn't start
    assert subsequence_runs(campaign["id"]) == []
    ok(set_tag(sales_api, conversation_of(api, "lead1")["id"], "interested"))  # a person agrees: it starts
    lead_says(clock, "lead2", "not_interested")  # the AI says Not interested: "Booking (AI)" starts
    started = {(r["email"], r["name"]) for r in subsequence_runs(campaign["id"])}
    assert started == {(fixtures.LEADS["lead1"].email, "Booking link"), (fixtures.LEADS["lead2"].email, "Booking (AI)")}


def test_finishing_without_a_reply_starts_it_after_its_delay(api, clock) -> None:
    last_try = {"name": "Last try", "trigger": "no_reply", "steps": [{"delayDays": 7, "body": "One last note before I close your file."}]}
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2"], [last_try], steps=[FIRST_STEP])
    tick(clock, days=3)
    lead_says(clock, "lead2", "reply")  # lead2 answers within the 7 days
    tick(clock, days=3)
    assert subsequence_runs(campaign["id"]) == []  # not yet: 6 days
    last = tick(clock, days=2)
    assert [r["email"] for r in subsequence_runs(campaign["id"])] == [fixtures.LEADS["lead1"].email]
    # Seen failing once in 6 full runs and never alone: the message says why, if it happens again.
    assert _got("lead1", "One last note") == 1, subsequence_story(campaign["id"], fixtures.LEADS["lead1"].email, clock, last)
    assert _got("lead2", "One last note") == 0


def test_a_phrase_in_a_reply_starts_it_whole_words_any_case(api, clock) -> None:
    later = {"name": "Check back", "trigger": "phrase", "phrase": "next quarter", "steps": [{"delayDays": 0, "body": "Checking back as promised."}]}
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2", "lead3"], [later])
    lead_says(clock, "lead1", "reply", text="Let's talk Next  Quarter, please.", quote=False)
    lead_says(clock, "lead2", "reply", text="Not now, thanks.", quote=False)
    lead_says(clock, "lead3", "reply", text="After our nextquarterly review.", quote=False)
    assert [r["email"] for r in subsequence_runs(campaign["id"])] == [fixtures.LEADS["lead1"].email]
    tick(clock)
    assert _got("lead1", "Checking back as promised.") == 1


def test_a_lead_runs_a_subsequence_once_and_two_subsequences_both_run(api, sales_api, clock) -> None:
    pricing = {"name": "Pricing", "trigger": "phrase", "phrase": "pricing", "steps": [{"delayDays": 0, "body": "Our pricing sheet: price.test"}]}
    campaign = campaign_with_subsequences(api, clock, ["lead1"], [BOOKING, pricing])
    lead_says(clock, "lead1", "reply", text="Could you send pricing?", quote=False)
    cid = conversation_of(api, "lead1")["id"]
    ok(set_tag(sales_api, cid, "interested"))
    ok(set_tag(sales_api, cid, "neutral"))
    ok(set_tag(sales_api, cid, "interested"))
    assert sorted(r["name"] for r in subsequence_runs(campaign["id"])) == ["Booking link", "Pricing"]
    for _ in range(3):
        tick(clock, minutes=20)
    assert _got("lead1", "cal.test/ava") == 1 and _got("lead1", "price.test") == 1
