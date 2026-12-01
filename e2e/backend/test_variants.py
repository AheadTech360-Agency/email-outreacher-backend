"""specs/004-sequence-variants US2 (FR-006–FR-011, SC-002): variants of a step split leads exactly by the split, a lead
keeps its variant, a paused variant gets no new leads, edits follow the lock, and each send says which variant it was."""

from conftest import (
    SENDER, conversation, conversation_of, enroll, execute, fast_rules, follow_up, four_mailboxes, lead_says, make_campaign,
    many_leads, ok, query, send_rounds, sends_by_variant, start_campaign, variants_step,
)
from harness import fixtures, mail
from harness.ticks import stand_in_text

AB = [("A: idea for {{company}}", "Variant A body for {{firstName}}."), ("B: question for {{company}}", "Variant B body for {{firstName}}.")]


def _bulk(api, clock, step: dict, n: int = 40) -> dict:
    keys = many_leads(n)
    four_mailboxes(api)
    return start_campaign(api, clock, keys, steps=[step], rules=fast_rules(), add_mailbox=False, gap_minutes=1)


def test_an_equal_split_sends_each_variant_to_half_and_the_text_is_the_variants(api, clock) -> None:
    campaign = _bulk(api, clock, variants_step(AB))
    assert sends_by_variant(campaign["id"]) == {"A": 20, "B": 20}
    runs = query("select r.variant, l.email from outreach.eo_step_runs r join outreach.eo_enrollments e on e.id = r.enrollment_id "
                 "join outreach.eo_leads l on l.id = e.lead_id where r.status = 'sent'")  # fmt: skip
    for r in runs:
        (got,) = mail.messages(r["email"])
        assert got["Subject"].startswith(f"{r['variant']}: ")
        assert got.get_content().startswith(f"Variant {r['variant']} body for Pat.")


def test_a_percent_split_is_followed(api, clock) -> None:
    campaign = _bulk(api, clock, variants_step(AB, split="percent", weights=[70, 30]))
    assert sends_by_variant(campaign["id"]) == {"A": 28, "B": 12}


def test_a_retried_send_keeps_its_variant(api, clock) -> None:
    """lead1's first attempt was given B (and failed): the next attempt is B too, though the split alone would say A."""
    campaign = start_campaign(api, clock, ["lead1"], steps=[variants_step(AB)], send=False)
    step = query("select s.id from outreach.eo_sequence_steps s where s.sequence_id = cast(:c as uuid)", c=campaign["id"])[0]["id"]
    b = query("select id from outreach.eo_step_variants where step_id = :s and letter = 'B'", s=step)[0]["id"]
    enrollment = query("select id, workspace_id from outreach.eo_enrollments where sequence_id = cast(:c as uuid)", c=campaign["id"])[0]
    execute("insert into outreach.eo_step_runs (workspace_id, enrollment_id, step_id, status, error, variant_id, variant) "
            "values (:ws, :e, :s, 'failed', 'Earlier attempt', :v, 'B')", ws=enrollment["workspace_id"], e=enrollment["id"], s=step, v=b)  # fmt: skip
    send_rounds(clock, 1, campaign_id=campaign["id"])
    assert mail.messages(fixtures.LEADS["lead1"].email)[0]["Subject"].startswith("B: ")


def test_a_paused_variant_gets_no_new_leads_and_can_be_paused_while_running(api, clock) -> None:
    keys = many_leads(10)
    four_mailboxes(api)
    campaign = make_campaign(api, [variants_step(AB)], rules=fast_rules())
    enroll(api, campaign["id"], keys[:4])
    send_rounds(clock, 4, campaign_id=campaign["id"], gap_minutes=1)
    assert sends_by_variant(campaign["id"]) == {"A": 2, "B": 2}
    out = ok(api.patch(f"/campaigns/{campaign['id']}/steps/1/variants/B", json={"paused": True}))
    assert {v["letter"]: v["paused"] for v in out} == {"A": False, "B": True}
    enroll(api, campaign["id"], keys[4:])
    send_rounds(clock, 6, campaign_id=campaign["id"], gap_minutes=1)
    assert sends_by_variant(campaign["id"]) == {"A": 8, "B": 2}
    assert api.patch(f"/campaigns/{campaign['id']}/steps/1/variants/A", json={"paused": True}).status_code == 422


def test_saving_checks_the_split_and_the_lock(api, clock) -> None:
    def create(step: dict):
        return api.post("/campaigns", json={"name": "Variant checks", "channel": "email", "steps": [step]})

    assert create(variants_step(AB, paused=["A", "B"])).status_code == 422
    res = create(variants_step(AB, split="percent", weights=[60, 30]))
    assert res.status_code == 422 and "90%" in res.text
    assert create(variants_step(AB + [("C {Hi|", "x")])).status_code == 422  # broken spintax in a variant

    campaign = start_campaign(api, clock, ["lead1", "lead2"], steps=[variants_step(AB)])
    assert sends_by_variant(campaign["id"]) == {"A": 1, "B": 1}
    edited = {"name": campaign["name"], "channel": "email", "steps": [variants_step([AB[0], ("B: changed", "Changed body.")])]}
    assert api.put(f"/campaigns/{campaign['id']}", json=edited).status_code == 409  # running: locked
    ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "paused"}))
    assert ok(api.put(f"/campaigns/{campaign['id']}", json=edited))["steps"][0]["variants"][1]["body"] == "Changed body."
    only_a = {"name": campaign["name"], "channel": "email", "steps": [variants_step([AB[0]])]}
    res = api.put(f"/campaigns/{campaign['id']}", json=only_a)  # B was sent to lead2: it can't go
    assert res.status_code == 409 and "Pause it instead" in res.text


def test_one_variant_is_a_plain_step(api, clock) -> None:
    campaign = start_campaign(api, clock, ["lead1"], steps=[variants_step([AB[0]])])
    assert ok(api.get(f"/campaigns/{campaign['id']}"))["steps"][0]["variants"] == []
    assert query("select variant from outreach.eo_step_runs where status = 'sent'") == [{"variant": None}]
    assert mail.messages(fixtures.LEADS["lead1"].email)[0]["Subject"] == "A: idea for Glow Med Spa"


def test_variants_can_wrap_a_written_follow_up(api, clock) -> None:
    wrap = variants_step([("", "Hey again.\n\n{{followUp}}"), ("", "Following up.\n\n{{followUp}}")], thread="reply", delay_days=2)
    campaign = start_campaign(api, clock, ["lead1", "lead2"], steps=[{**variants_step([AB[0]])}, wrap])
    clock.advance(days=2)
    send_rounds(clock, 2, campaign_id=campaign["id"])
    assert sends_by_variant(campaign["id"], 2) == {"A": 1, "B": 1}
    for key in ("lead1", "lead2"):
        second = mail.messages(fixtures.LEADS[key].email)[1].get_content()
        assert second.startswith(("Hey again.", "Following up."))
        assert stand_in_text(2, fixtures.LEADS[key].first_name) in second


def test_activity_and_the_inbox_say_which_variant(api, clock) -> None:
    campaign = start_campaign(api, clock, ["lead1", "lead2"], steps=[variants_step(AB)])
    rows = [r for r in ok(api.get("/own-sending/activity", params={"campaignId": campaign["id"]})) if r.get("kind") == "sent"]
    assert sorted(r["variant"] for r in rows) == ["A", "B"]
    lead_says(clock, "lead1", "reply")
    sent = [m for m in conversation(api, conversation_of(api, "lead1")["id"])["messages"] if m["kind"] == "sent"]
    assert sent[0]["variant"] in ("A", "B")


def test_social_campaigns_cant_have_variants(api) -> None:
    step = {"delayDays": 0, "action": "message", "threadMode": "reply", "subject": "", "body": "Hi {{firstName}}",
            "variants": [{"letter": "A", "subject": "", "body": "Hi", "weight": 1, "paused": False},
                         {"letter": "B", "subject": "", "body": "Hey", "weight": 1, "paused": False}]}  # fmt: skip
    res = api.post("/campaigns", json={"name": "Social variants", "channel": "linkedin", "steps": [step]})
    assert res.status_code == 422 and "LinkedIn and Instagram" in res.text


def test_sent_from_the_right_mailbox_still(api, clock) -> None:
    start_campaign(api, clock, ["lead1"], steps=[variants_step(AB)])
    assert SENDER in mail.messages(fixtures.LEADS["lead1"].email)[0]["From"]
