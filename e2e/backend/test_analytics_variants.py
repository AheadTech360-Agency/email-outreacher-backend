"""specs/005-sending-analytics US3 (FR-008, FR-009, SC-001): variants side by side and subsequence outcomes, exactly as
set up. A reply counts for the variant (or subsequence) of the email it answers."""

from email.utils import parseaddr

from conftest import (
    align_days, campaign_analytics, campaign_with_subsequences, conversation_of, due_now, enroll, fast_rules, four_mailboxes,
    lead_says, make_campaign, many_leads, ok, pin_morning, query, set_tag, tick, variants_step,
)
from harness import fixtures, mail
from harness.ticks import run_send

AB = [("A: idea for {{company}}", "Variant A body for {{firstName}}."), ("B: question for {{company}}", "Variant B body for {{firstName}}.")]


def _answer(clock, key: str) -> None:
    got = mail.messages(fixtures.LEADS[key].email)[-1]
    lead_says(clock, key, "reply", sender=parseaddr(got["From"])[1])


def test_variants_side_by_side(api, sales_api, clock) -> None:
    pin_morning(clock)
    keys = many_leads(40)
    four_mailboxes(api)
    campaign = make_campaign(api, [variants_step(AB)], rules=fast_rules())
    assert enroll(api, campaign["id"], keys)["added"] == 40
    due_now(clock, campaign["id"])
    for _ in range(14):
        run_send(clock.advance(minutes=2))
    by_variant: dict[str, list[str]] = {"A": [], "B": []}
    for r in query("select r.variant, l.email from outreach.eo_step_runs r join outreach.eo_enrollments e on e.id = r.enrollment_id "
                   "join outreach.eo_leads l on l.id = e.lead_id where r.status = 'sent' order by l.email"):  # fmt: skip
        by_variant[r["variant"]].append(r["email"].split("@")[0])
    assert {k: len(v) for k, v in by_variant.items()} == {"A": 20, "B": 20}
    for key in by_variant["A"][:3] + by_variant["B"][:5]:
        _answer(clock, key)
    ok(set_tag(sales_api, conversation_of(api, by_variant["B"][0])["id"], "interested"))
    align_days(clock)
    view = campaign_analytics(api, campaign["id"], "all")
    assert view["variants"] == [{"step": 1, "rows": [
        {"letter": "A", "paused": False, "sent": 20, "delivered": 20, "replied": 3, "interested": 0},
        {"letter": "B", "paused": False, "sent": 20, "delivered": 20, "replied": 5, "interested": 1},
    ]}]  # fmt: skip
    ok(api.patch(f"/campaigns/{campaign['id']}/steps/1/variants/B", json={"paused": True}))
    rows = campaign_analytics(api, campaign["id"], "all")["variants"][0]["rows"]
    assert [(r["letter"], r["paused"], r["sent"]) for r in rows] == [("A", False, 20), ("B", True, 20)]  # still shown, marked


def test_subsequence_outcomes(api, sales_api, clock) -> None:
    pin_morning(clock)
    booking = {"name": "Booking", "trigger": "tag", "tag": "interested", "steps": [
        {"delayDays": 0, "body": "Here is my calendar."}, {"delayDays": 2, "body": "Did a time work?"}]}  # fmt: skip
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2", "lead3"], [booking])
    for key in ("lead1", "lead2", "lead3"):
        lead_says(clock, key, "reply")
        ok(set_tag(sales_api, conversation_of(api, key)["id"], "interested"))
    for _ in range(4):
        tick(clock)
    assert all(len(mail.messages(fixtures.LEADS[k].email)) == 2 for k in ("lead1", "lead2", "lead3"))  # email 1, then the calendar
    lead_says(clock, "lead1", "reply", text="Thanks, I'll pick a time.", quote=False)  # after it started: stops it
    tick(clock, days=2, minutes=5)
    for _ in range(3):
        tick(clock)
    align_days(clock)
    # 30 days, not "all": the scenario spans three test-clock days, moved back to end today, so its first day falls
    # before the campaign's real creation date.
    view = campaign_analytics(api, campaign["id"], "30d")
    (sub,) = view["subsequences"]
    assert sub | {"id": None} == {"id": None, "name": "Booking", "started": 3, "active": 0, "completed": 2, "stopped": {"replied": 1},
                                  "sent": 5, "repliedAfter": 1}  # fmt: skip
    assert view["steps"][-1] == {"kind": "subsequence", "order": 1, "label": "Booking", "sent": 5, "delivered": 5, "bounced": 0, "replied": 1}
    assert [s["label"] for s in view["steps"]] == ["Email 1", "Email 2", "Booking"]
    assert view["variants"] == []  # plain steps aren't compared
    assert view["totals"]["sent"] == 3 + 5  # subsequence emails are the campaign's sends
