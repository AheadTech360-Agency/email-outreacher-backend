"""specs/002-sending-rules US7 (FR-029–FR-031): a campaign's "Needs attention" list, and editing locked while it runs.

Attention is worked out by the API at real time, so these tests keep the test clock at real time and make rows due
with `execute` (the same way the gap tests do)."""

from datetime import timedelta

from conftest import FIRST_STEP, add_sender, attention, enroll, enrollments, execute, make_campaign, ok
from harness import fixtures
from harness.ticks import run_send

SENDER = "send1@coldbrew.test"
RULES = {"stopCompany": False}


def _due_now(clock, campaign_id: str, email: str | None = None) -> None:
    clock.catch_up()
    sql = "update outreach.eo_enrollments set next_run_at = :t where sequence_id = :c and status = 'active'"
    params = {"t": clock.now - timedelta(minutes=1), "c": campaign_id}
    if email:
        sql += " and lead_id = (select id from outreach.eo_leads where email = :e)"
        params["e"] = email
    execute(sql, **params)


def _kinds(items: list[dict]) -> list[str]:
    return sorted(i["kind"] for i in items)


def _sender_body(sender: dict, password: str) -> dict:
    keep = ("label", "fromName", "fromEmail", "provider", "personaId", "smtpHost", "smtpPort", "smtpSecurity", "smtpUsername",
            "imapHost", "imapPort", "imapSecurity", "imapUsername", "dailyLimit", "pool", "warmupDailyTarget", "warmupReplyPercent")  # fmt: skip
    return {k: sender[k] for k in keep} | {"smtpPassword": password, "imapPassword": password}


def test_a_disconnected_mailbox_and_its_failed_sends_need_attention_until_fixed(api, clock) -> None:
    import os

    sender = add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES)
    enroll(api, campaign["id"], ["lead1"])
    ok(api.put(f"/senders/{sender['id']}", json=_sender_body(sender, "not-the-password")))  # the password was changed
    execute("update outreach.eo_sender_accounts set status = 'ok' where id = cast(:i as uuid)", i=sender["id"])  # still marked ok
    _due_now(clock, campaign["id"])
    run_send(clock.now)

    out = attention(api, campaign["id"])
    assert _kinds(out["items"]) == ["failed_send", "mailbox_disconnected"]
    box = next(i for i in out["items"] if i["kind"] == "mailbox_disconnected")
    assert box["mailbox"] == SENDER and "refused the username or password" in box["reason"]
    failed = next(i for i in out["items"] if i["kind"] == "failed_send")
    assert failed["lead"]["email"] == fixtures.LEADS["lead1"].email and failed["step"] == 1 and failed["reason"]
    listed = next(c for c in ok(api.get("/campaigns")) if c["id"] == campaign["id"])
    assert listed["attentionCount"] == 2

    # Fixed: the right password, tested; the next send goes; nothing needs attention.
    ok(api.put(f"/senders/{sender['id']}", json=_sender_body(sender, os.environ["HARNESS_MAILBOX_PASSWORD"])))
    assert ok(api.post(f"/senders/{sender['id']}/test"))["ok"] is True
    _due_now(clock, campaign["id"])
    assert run_send(clock.advance(minutes=1))["sent"] == 1
    assert attention(api, campaign["id"])["items"] == []


def test_a_missing_variable_needs_attention_until_fixed(api, clock) -> None:
    add_sender(api, SENDER)
    step = FIRST_STEP | {"body": "{{email1Body}}\n\nP.S. A note for the {{title}}."}
    campaign = make_campaign(api, [step], rules=RULES)
    enroll(api, campaign["id"], ["lead2"])
    address = fixtures.LEADS["lead2"].email
    execute("update outreach.eo_leads set title = '' where email = :e", e=address)
    _due_now(clock, campaign["id"])
    run_send(clock.now)

    items = attention(api, campaign["id"])["items"]
    assert _kinds(items) == ["missing_variable"]
    assert (items[0]["step"], items[0]["variable"], items[0]["lead"]["email"]) == (1, "title", address)

    execute("update outreach.eo_leads set title = 'Owner' where email = :e", e=address)
    enrollment = enrollments(campaign["id"])[address]
    ok(api.patch(f"/enrollments/{enrollment['id']}", json={"action": "resume"}))
    _due_now(clock, campaign["id"])
    assert run_send(clock.advance(minutes=1))["sent"] == 1
    assert attention(api, campaign["id"])["items"] == []


def test_a_lead_overdue_by_a_day_needs_attention_with_the_likely_reason(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES | {"dailyLimit": 1})
    enroll(api, campaign["id"], ["lead3", "lead4"])
    _due_now(clock, campaign["id"], fixtures.LEADS["lead3"].email)
    assert run_send(clock.now)["sent"] == 1  # today's one send for this campaign
    execute("update outreach.eo_enrollments set next_run_at = :t where lead_id = (select id from outreach.eo_leads where email = :e)",
            t=clock.now - timedelta(hours=25), e=fixtures.LEADS["lead4"].email)  # fmt: skip
    items = attention(api, campaign["id"])["items"]
    assert _kinds(items) == ["overdue"]
    assert items[0]["lead"]["email"] == fixtures.LEADS["lead4"].email and items[0]["reason"] == "daily_limit"


def test_an_active_campaign_is_locked_except_its_name_and_its_leads(api, clock) -> None:
    add_sender(api, SENDER)
    campaign = make_campaign(api, [FIRST_STEP], rules=RULES)
    current = ok(api.get(f"/campaigns/{campaign['id']}"))
    body = {"name": current["name"], "channel": "email", "schedule": current["schedule"], "rules": current["rules"],
            "mailboxes": current["mailboxes"],
            "steps": [{k: s[k] for k in ("delayDays", "action", "threadMode", "subject", "body")} for s in current["steps"]]}  # fmt: skip

    changed = body | {"steps": body["steps"] + [{"delayDays": 2, "action": "email", "threadMode": "reply", "subject": "", "body": "{{followUp}}"}]}
    res = api.put(f"/campaigns/{campaign['id']}", json=changed)
    assert res.status_code == 409 and "Pause it to edit steps, settings or mailboxes" in res.text
    res = api.put(f"/campaigns/{campaign['id']}", json=body | {"rules": body["rules"] | {"dailyLimit": 5}})
    assert res.status_code == 409

    renamed = ok(api.put(f"/campaigns/{campaign['id']}", json=body | {"name": "Renamed while running"}))
    assert renamed["name"] == "Renamed while running"
    assert enroll(api, campaign["id"], ["lead5"])["added"] == 1

    ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "paused"}))
    assert len(ok(api.put(f"/campaigns/{campaign['id']}", json=changed | {"name": "Renamed while running"}))["steps"]) == 2
