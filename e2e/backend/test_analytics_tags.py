"""specs/005-sending-analytics US4 (FR-010, SC-001): conversations by tag, overall and per campaign, split by who set the
tag (a person, or automatically: the AI), for conversations whose latest answer falls in the range.

Campaign A: the stand-in AI tags lead1 Interested and lead2 Not interested; lead3's reply (Neutral) is re-tagged
Interested by a person; lead4 is out of the office. Campaign B: lead5 replies (Neutral).
"""

from conftest import (
    FIRST_STEP, add_sender, align_days, analytics_tags, conversation_of, due_now, enroll, execute, fast_rules, follow_up, lead_says,
    make_campaign, ok, pin_morning, set_tag,
)
from harness.ticks import run_send

TAGS = ["interested", "not_interested", "neutral", "out_of_office", "unsubscribe"]


def _counts(**given) -> list[dict]:
    out = []
    for tag in TAGS:
        person, ai = given.get(tag, (0, 0))
        out.append({"tag": tag, "person": person, "ai": ai, "total": person + ai})
    return out


def _scenario(api, sales_api, clock) -> tuple[dict, dict]:
    pin_morning(clock)
    s1 = add_sender(api, "send1@coldbrew.test")
    s2 = add_sender(api, "send2@coldbrew.test")
    a = make_campaign(api, [FIRST_STEP, follow_up(2)], name="Tags A", rules=fast_rules(), mailboxes={"tags": [], "senderIds": [s1["id"]]})
    b = make_campaign(api, [FIRST_STEP, follow_up(2)], name="Tags B", rules=fast_rules(), mailboxes={"tags": [], "senderIds": [s2["id"]]})
    enroll(api, a["id"], ["lead1", "lead2", "lead3", "lead4"])
    enroll(api, b["id"], ["lead5"])
    due_now(clock, a["id"])
    due_now(clock, b["id"])
    for _ in range(6):
        run_send(clock.advance(minutes=2))
    lead_says(clock, "lead1", "interested")
    lead_says(clock, "lead2", "not_interested")
    lead_says(clock, "lead3", "reply")
    ok(set_tag(sales_api, conversation_of(api, "lead3")["id"], "interested"))
    lead_says(clock, "lead4", "out_of_office")
    lead_says(clock, "lead5", "reply", sender="send2@coldbrew.test")
    align_days(clock)
    return a, b


def test_tags_overall_and_by_campaign(api, sales_api, clock) -> None:
    a, b = _scenario(api, sales_api, clock)
    view = analytics_tags(api, 7)
    assert view["range"]["days"] == 7
    assert view["overall"] == _counts(interested=(1, 1), not_interested=(0, 1), neutral=(0, 1), out_of_office=(0, 1))
    assert view["byCampaign"] == [
        {"campaignId": a["id"], "campaign": "Tags A", "tags": _counts(interested=(1, 1), not_interested=(0, 1), out_of_office=(0, 1))},
        {"campaignId": b["id"], "campaign": "Tags B", "tags": _counts(neutral=(0, 1))},
    ]


def test_a_conversation_answered_before_the_range_drops_out(api, sales_api, clock) -> None:
    _scenario(api, sales_api, clock)
    execute("update outreach.eo_conversations set last_inbound_at = last_inbound_at - interval '10 days' "
            "where lead_id = (select id from outreach.eo_leads where email = 'lead2@leads.test')")  # fmt: skip
    assert analytics_tags(api, 7)["overall"][1] == {"tag": "not_interested", "person": 0, "ai": 0, "total": 0}
    assert analytics_tags(api, 14)["overall"][1] == {"tag": "not_interested", "person": 0, "ai": 1, "total": 1}
    assert api.get("/analytics/tags", params={"days": 9}).status_code == 422
