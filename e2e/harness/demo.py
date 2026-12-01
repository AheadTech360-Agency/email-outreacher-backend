"""Demo data for looking around the sending dashboard by hand (not used by any test).

Resets the harness, then, all on the local mail server (nothing leaves this machine):
- sending mailboxes send1 (limit 30) and send2 (limit 20, keeps warming while sending), warming mailboxes warm1, warm2;
- a week of warm-up history between them (mostly inbox, some spam rescued);
- a campaign "Demo: Med spas" with an A/B first email, a follow-up, and a "Booking link" subsequence on Interested,
  sent to lead1–lead6;
- replies: lead1 interested (the subsequence answers), lead2 not interested, lead3 out of office, lead4 unsubscribes,
  lead5 a plain reply;
- one webhook endpoint (https://hooks.example.com/demo, nothing is delivered: no worker runs in the harness) and one
  read-only API key.

Run from e2e\\ with the harness up:  .venv\\Scripts\\python -m harness.demo
Then sign in at http://localhost:3100/config/login (admin@, manager@ or sales@coldbrew.test, harness password)."""

import json
import os
from datetime import UTC, datetime, timedelta

import httpx

from harness import settings

ALL_DAY = {"timezone": "UTC", "start": "00:00", "end": "23:59", "days": [1, 2, 3, 4, 5, 6, 7]}
LEADS = ["lead1", "lead2", "lead3", "lead4", "lead5", "lead6"]


def _client(workspace_id: str, email: str) -> httpx.Client:
    token = httpx.post(f"{os.environ['SUPABASE_URL']}/auth/v1/token", params={"grant_type": "password"},
                       headers={"apikey": os.environ["HARNESS_SUPABASE_PUBLISHABLE_KEY"]},
                       json={"email": email, "password": os.environ["HARNESS_ACCOUNT_PASSWORD"]}, timeout=20).json()["access_token"]  # fmt: skip
    return httpx.Client(base_url=f"http://127.0.0.1:{settings.PORTS['api']}/api/v1", timeout=60, headers={
        "X-Coldbrew-Secret": os.environ["API_SECRET"], "Authorization": f"Bearer {token}", "X-Workspace-Id": workspace_id})  # fmt: skip


def _ok(res: httpx.Response):
    if res.status_code >= 400:
        raise SystemExit(f"{res.request.method} {res.request.url} -> {res.status_code}: {res.text}")
    return res.json() if res.content else None


def _mailbox(c: httpx.Client, address: str, **more) -> dict:
    pw = os.environ["HARNESS_MAILBOX_PASSWORD"]
    body = {"fromEmail": address, "fromName": "", "provider": "custom", "smtpHost": "127.0.0.1", "smtpPort": settings.PORTS["smtps"],
            "smtpSecurity": "ssl", "smtpUsername": address, "smtpPassword": pw, "imapHost": "127.0.0.1", "imapPort": settings.PORTS["imaps"],
            "imapSecurity": "ssl", "imapUsername": address, "imapPassword": pw} | more  # fmt: skip
    sender = _ok(c.post("/senders", json=body))
    _ok(c.post(f"/senders/{sender['id']}/test"))
    return sender


def _sql(statement: str, **params) -> list:
    import asyncio

    from sqlalchemy import text

    from database import get_engine

    async def run():
        engine = get_engine()
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text(statement), params)
                return result.mappings().all() if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _says(clock, key: str, kind: str) -> None:
    from harness import fixtures, mail, ticks

    lead = fixtures.LEADS[key]
    got = [m for m in mail.messages(lead.email) if "@coldbrew.test" in (m["From"] or "")]
    sender = got[-1]["From"].split("<")[-1].rstrip(">").strip()
    builders = {"reply": fixtures.reply_from, "interested": fixtures.interested_reply, "not_interested": fixtures.not_interested_reply,
                "out_of_office": fixtures.out_of_office_from, "unsubscribe": fixtures.unsubscribe_from}  # fmt: skip
    now = clock.advance(minutes=1)
    msg = builders[kind](lead.email, sender, got[-1]["Subject"].removeprefix("Re: "), mail.message_id(got[-1]), now)
    mail.append_at(sender, "INBOX", msg, now)
    ticks.run_read(clock.advance(minutes=2))


def main() -> None:
    values = settings.load()
    os.chdir(settings.E2E_DIR)
    settings.activate(values)
    from harness import db, fixtures, mail, seed, ticks
    from harness.clock import TestClock

    db.reset()
    mail.purge_all()
    TestClock().reset()
    ws = seed.seed()["workspace_id"]
    admin = _client(ws, fixtures.ACCOUNTS[0].email)

    send1 = _mailbox(admin, "send1@coldbrew.test", dailyLimit=30)
    send2 = _mailbox(admin, "send2@coldbrew.test", dailyLimit=20, warmupDailyTarget=10)
    _ok(admin.patch(f"/senders/{send2['id']}/warm-while-sending", json={"on": True}))
    for box in ("warm1@coldbrew.test", "warm2@coldbrew.test"):
        _mailbox(admin, box, pool="warming", warmupDailyTarget=20)

    # A week of warm-up history (most in the inbox, some rescued from spam); ramps started some days ago.
    _sql("update outreach.eo_sender_accounts set warmup_started_at = now() - interval '6 days' where pool = 'warming' or warm_while_sending")
    _sql("""
        with boxes as (select id, row_number() over (order by from_email) as n, count(*) over () as total from outreach.eo_sender_accounts
                       where pool = 'warming' or warm_while_sending)
        insert into outreach.eo_warmup_messages (workspace_id, from_account_id, to_account_id, message_id, subject, status, sent_at, landed_in,
                                                 rescued_from_spam, opened_at, replied_at)
        select :ws, f.id, t.id, '<demo-warm-' || g || '@warm.test>', 'Quick question', 'sent', now() - (g * interval '37 minutes'),
               case when g % 9 = 0 then 'spam' else 'inbox' end, g % 9 = 0, now() - (g * interval '37 minutes') + interval '20 minutes',
               case when g % 4 = 0 then now() - (g * interval '37 minutes') + interval '1 hour' end
        from generate_series(1, 240) g
        join boxes f on f.n = 1 + g % 3 join boxes t on t.n = 1 + (g + 1) % 3
    """, ws=ws)  # fmt: skip

    first = {"delayDays": 0, "action": "email", "threadMode": "new", "subject": "{{email1Subject}}", "body": "{{email1Body}}", "split": "equal",
             "variants": [{"letter": "A", "subject": "{Quick|Short} idea for {{company}}", "body": "{Hi|Hello} {{firstName}},\n\n{{email1Body}}",
                           "weight": 1, "paused": False},
                          {"letter": "B", "subject": "A question for {{company}}", "body": "Hi {{firstName}}, one question about {{company}}.\n\n{{email1Body}}",
                           "weight": 1, "paused": False}]}  # fmt: skip
    follow = {"delayDays": 2, "action": "email", "threadMode": "reply", "subject": "", "body": "{{followUp}}"}
    campaign = _ok(admin.post("/campaigns", json={"name": "Demo: Med spas", "channel": "email", "schedule": ALL_DAY, "steps": [first, follow],
                                                  "rules": {"minGapMinutes": 1, "maxGapMinutes": 1, "stopCompany": False},
                                                  "mailboxes": {"tags": [], "senderIds": [send1["id"], send2["id"]]}}))  # fmt: skip
    _ok(admin.post(f"/campaigns/{campaign['id']}/subsequences", json={"name": "Booking link", "trigger": "tag", "tag": "interested", "aiTags": True,
                                                                      "steps": [{"delayDays": 0, "body": "Great to hear! Here is my calendar: cal.test/ava"}]}))  # fmt: skip
    found = _ok(admin.get(f"/campaigns/{campaign['id']}/candidates", params={"q": "leads.test"}))
    _ok(admin.post(f"/campaigns/{campaign['id']}/enrollments", json={"leadIds": [l["id"] for l in found if l["email"] in
                                                                                 {fixtures.LEADS[k].email for k in LEADS}]}))  # fmt: skip
    _ok(admin.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"}))

    clock = TestClock()
    clock.catch_up()
    _sql("update outreach.eo_enrollments set next_run_at = :t where sequence_id = cast(:c as uuid)", t=clock.now, c=campaign["id"])
    for _ in range(8):
        ticks.run_send(clock.advance(minutes=2))
    _says(clock, "lead1", "interested")
    _says(clock, "lead2", "not_interested")
    _says(clock, "lead3", "out_of_office")
    _says(clock, "lead4", "unsubscribe")
    _says(clock, "lead5", "reply")
    for _ in range(3):  # the Booking link subsequence answers lead1
        ticks.run_send(clock.advance(minutes=3))
    db.align_days(clock.now.date())

    _ok(admin.post("/webhooks", json={"url": "https://hooks.example.com/demo", "events": ["reply", "interested", "unsubscribe"]}))
    _ok(admin.post("/api-keys", json={"name": "Demo reports"}))
    sent = _sql("select count(*) as n from outreach.eo_step_runs where status = 'sent'")[0]["n"]
    print(json.dumps({"workspace_id": ws, "emails_sent": sent, "dashboard": f"http://localhost:{settings.PORTS['web']}/config/login",
                      "accounts": [a.email for a in fixtures.ACCOUNTS if a.role != "prospector"],
                      "note": "The password is HARNESS_ACCOUNT_PASSWORD in e2e/.state/harness.env (not printed here)."}, indent=2))  # fmt: skip


if __name__ == "__main__":
    main()
