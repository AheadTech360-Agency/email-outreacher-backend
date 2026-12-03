"""Shared fixtures for the backend E2E suite (tasks T023).

Loads the harness settings into this process *before* any backend module is imported (so the backend's cached settings
are the harness's), checks the safety gate, and gives tests: a real signed-in API client, the test clock, the seed's
ids, and helpers to add mailboxes and campaigns the way the dashboard does."""

import asyncio
import os
from collections.abc import Iterator
from uuid import UUID

import httpx
import pytest

from harness import safety, settings

try:
    VALUES: dict[str, str] | None = settings.load()
except FileNotFoundError:
    VALUES = None
if VALUES is not None:
    problems = safety.check(VALUES)
    if problems:
        pytest.exit("UNSAFE SETTING: " + " ".join(problems) + " Nothing was run.", returncode=safety.EXIT_UNSAFE)
    os.chdir(settings.E2E_DIR)
    settings.activate(VALUES)

from harness import fixtures, mail  # noqa: E402
from harness.clock import TestClock  # noqa: E402
from harness.settings import MAIL_HOST, PORTS  # noqa: E402

API = f"http://127.0.0.1:{PORTS['api']}/api/v1"
# Every day, all day, in UTC: tests pass at any real time unless they are about the window itself (research R6).
ALL_DAY = {"timezone": "UTC", "start": "00:00", "end": "23:59", "days": [1, 2, 3, 4, 5, 6, 7]}


@pytest.fixture(scope="session")
def harness() -> dict[str, str]:
    if VALUES is None:
        pytest.exit("The harness isn't running: run e2e\\harness.cmd up first.", returncode=7)
    from harness import services

    down = [name for name, (ok, _) in services.status().items() if not ok and name != "dashboard"]
    if down:
        pytest.exit(f"The harness isn't fully running ({', '.join(down)} stopped): run e2e\\harness.cmd up.", returncode=7)
    return VALUES


@pytest.fixture(scope="session")
def auth_ids(harness):
    """The test sign-ins, made once per run (a reset empties Coldbrew's tables, not Supabase Auth)."""
    from harness import seed

    return seed.auth_users()


@pytest.fixture
def fresh(auth_ids) -> dict[str, str]:
    """Clean data for each test: empty tables, Vault secrets and mailboxes, a new clock, then the seed."""
    from harness import db, seed

    db.reset()
    mail.purge_all()
    TestClock().reset()
    return seed.seed(auth_ids)


@pytest.fixture
def clock(fresh) -> TestClock:
    c = TestClock()
    c.catch_up()
    return c


def _sign_in(email: str) -> str:
    res = httpx.post(f"{os.environ['SUPABASE_URL']}/auth/v1/token", params={"grant_type": "password"},
                     headers={"apikey": os.environ["HARNESS_SUPABASE_PUBLISHABLE_KEY"]},
                     json={"email": email, "password": os.environ["HARNESS_ACCOUNT_PASSWORD"]}, timeout=20)  # fmt: skip
    res.raise_for_status()
    return res.json()["access_token"]


def client_for(email: str, workspace_id: str) -> httpx.Client:
    return httpx.Client(base_url=API, timeout=60, headers={
        "X-Coldbrew-Secret": os.environ["API_SECRET"], "Authorization": f"Bearer {_sign_in(email)}", "X-Workspace-Id": workspace_id,
    })  # fmt: skip


@pytest.fixture
def api(fresh) -> Iterator[httpx.Client]:
    """The API, signed in as the Management test account, in the seed workspace."""
    with client_for(fixtures.MANAGER.email, fresh["workspace_id"]) as c:
        yield c


@pytest.fixture
def sales_api(fresh) -> Iterator[httpx.Client]:
    with client_for(fixtures.SALES.email, fresh["workspace_id"]) as c:
        yield c


def ok(res: httpx.Response) -> dict | list:
    assert res.status_code < 400, f"{res.request.method} {res.request.url.path} -> {res.status_code}: {res.text[:500]}"
    return res.json() if res.content else {}


# ---------- Database lookups (the harness database only) ----------


def query(sql: str, **params):
    """Rows from the harness database as dicts (read-only checks of what the engine wrote)."""

    async def run():
        from sqlalchemy import text

        from database import get_engine

        engine = get_engine()
        try:
            async with engine.connect() as conn:
                return [dict(r) for r in (await conn.execute(text(sql), params)).mappings()]
        finally:
            await engine.dispose()

    return asyncio.run(run())


def execute(sql: str, **params) -> None:
    """Change harness-database rows directly, for test setup the dashboard has no button for."""

    async def run():
        from sqlalchemy import text

        from database import get_engine

        engine = get_engine()
        try:
            async with engine.begin() as conn:
                await conn.execute(text(sql), params)
        finally:
            await engine.dispose()

    asyncio.run(run())


def lead_id(key: str) -> str:
    spec = fixtures.LEADS.get(key)
    if spec is None:  # a lead a test added (add_leads): its first name is its key
        rows = query("select id from outreach.eo_leads where first_name = :k", k=key)
        assert rows, f"added lead {key} not found"
        return str(rows[0]["id"])
    if spec.email:
        rows = query("select id from outreach.eo_leads where lower(email) = :e", e=spec.email)
    else:
        rows = query("select id from outreach.eo_leads where linkedin_url = :u", u=spec.linkedin_url)
    assert rows, f"seed lead {key} not found"
    return str(rows[0]["id"])


def persona_id() -> str:
    return str(query("select id from outreach.eo_personas where name = :n", n=fixtures.PERSONA_NAME)[0]["id"])


def enrollments(campaign_id: str) -> dict[str, dict]:
    """lead email -> enrollment row, for one campaign."""
    rows = query("select e.*, l.email from outreach.eo_enrollments e join outreach.eo_leads l on l.id = e.lead_id "
                 "where e.sequence_id = :c", c=campaign_id)  # fmt: skip
    return {r["email"]: r for r in rows}


# ---------- Doing things the way the dashboard does ----------


def add_sender(api: httpx.Client, address: str, *, pool: str = "sending", password: str | None = None, daily_limit: int = 30,
               warmup_daily_target: int = 10, warmup_reply_percent: int = 30, test: bool = True, smtp_port: int | None = None,
               tags: list[str] | None = None) -> dict:  # fmt: skip
    """smtp_port=PORTS["smtp_gate"] sends through the SMTP gate, which refuses @bounce.test and @later.test (Phase 1)."""
    pw = password or os.environ["HARNESS_MAILBOX_PASSWORD"]
    body = {
        "fromEmail": address, "fromName": "", "personaId": persona_id(), "provider": "custom",
        "smtpHost": MAIL_HOST, "smtpPort": smtp_port or PORTS["smtps"], "smtpSecurity": "ssl", "smtpUsername": address, "smtpPassword": pw,
        "imapHost": MAIL_HOST, "imapPort": PORTS["imaps"], "imapSecurity": "ssl", "imapUsername": address, "imapPassword": pw,
        "dailyLimit": daily_limit, "pool": pool, "warmupDailyTarget": warmup_daily_target, "warmupReplyPercent": warmup_reply_percent,
    }  # fmt: skip
    sender = ok(api.post("/senders", json=body))
    if tags:
        sender = set_tags(api, sender["id"], tags)
    if test:
        result = ok(api.post(f"/senders/{sender['id']}/test"))
        sender = result["account"] | {"_test": result}
    return sender


def make_campaign(api: httpx.Client, steps: list[dict], *, name: str = "E2E campaign", schedule: dict | None = None,
                  activate: bool = True, rules: dict | None = None, mailboxes: dict | None = None) -> dict:  # fmt: skip
    """`rules` / `mailboxes` as in specs/002-sending-rules/contracts/api.md; omitted, the API's create defaults apply."""
    body = {"name": name, "channel": "email", "schedule": schedule or ALL_DAY, "steps": steps}
    if rules is not None:
        body["rules"] = rules
    if mailboxes is not None:
        body["mailboxes"] = mailboxes
    campaign = ok(api.post("/campaigns", json=body))
    if activate:
        campaign = ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"}))
    return campaign


def enroll(api: httpx.Client, campaign_id: str, keys: list[str]) -> dict:
    return ok(api.post(f"/campaigns/{campaign_id}/enrollments", json={"leadIds": [lead_id(k) for k in keys]}))


ACME = fixtures.ACME  # three leads at one company (Phase 1)
FIRST_STEP = {"delayDays": 0, "action": "email", "threadMode": "new", "subject": "{{email1Subject}}", "body": "{{email1Body}}"}


def follow_up(delay_days: int) -> dict:
    return {"delayDays": delay_days, "action": "email", "threadMode": "reply", "subject": "", "body": "{{followUp}}"}


def next_due(campaign_id: str | None = None):
    """The earliest next send of any active enrollment (optionally one campaign's), or None."""
    sql = "select min(next_run_at) as t from outreach.eo_enrollments where status = 'active' and next_run_at is not null"
    rows = query(sql + (" and sequence_id = :c" if campaign_id else ""), **({"c": campaign_id} if campaign_id else {}))
    return rows[0]["t"]


def send_rounds(clock: TestClock, want: int, *, campaign_id: str | None = None, gap_minutes: int = 16, max_rounds: int = 60) -> list[dict]:
    """Run scheduler passes the way time would: jump to the next due send, run a pass, wait out the mailbox gap, repeat,
    until `want` emails were sent (a pass sends at most one per mailbox, and sends are spread across the window)."""
    from harness.ticks import run_send

    summaries, sent = [], 0
    for _ in range(max_rounds):
        due = next_due(campaign_id)
        if due is None:
            break
        if due > clock.now:
            clock.set(due)
        summary = run_send(clock.now)
        summaries.append(summary)
        sent += summary["sent"]
        if sent >= want:
            return summaries
        clock.advance(minutes=gap_minutes)
    raise AssertionError(f"expected {want} sends, got {sent} after {len(summaries)} passes: {summaries[-3:]}")


def set_tags(api: httpx.Client, sender_id: str, tags: list[str]) -> dict:
    return ok(api.patch(f"/senders/{sender_id}/tags", json={"tags": tags}))


def bounces(api: httpx.Client) -> list[dict]:
    return ok(api.get("/bounces"))["items"]


def blacklist(api: httpx.Client) -> list[dict]:
    """The do-not-contact list (the blacklist, specs/002-sending-rules FR-008)."""
    out = ok(api.get("/exclusions"))
    return out["items"] if isinstance(out, dict) and "items" in out else out


def attention(api: httpx.Client, campaign_id: str) -> dict:
    return ok(api.get(f"/campaigns/{campaign_id}/attention"))


def set_settings(api: httpx.Client, **changes) -> dict:
    current = ok(api.get("/own-sending/settings"))
    allowed = {k: v for k, v in current.items() if k not in ("sendingLive", "warmupLive")}  # the server's switches, read-only
    return ok(api.put("/own-sending/settings", json=allowed | changes))


def uuid(value: str) -> UUID:
    return UUID(str(value))


# ---------- Master Inbox (specs/003-master-inbox) ----------


@pytest.fixture
def prospector_api(fresh) -> Iterator[httpx.Client]:
    with client_for(fixtures.PROSPECTOR.email, fresh["workspace_id"]) as c:
        yield c


SENDER = "send1@coldbrew.test"
_SAYS = {
    "reply": fixtures.reply_from, "interested": fixtures.interested_reply, "not_interested": fixtures.not_interested_reply,
    "quoted": fixtures.quoted_reply, "long": fixtures.long_reply, "unsubscribe": fixtures.unsubscribe_from,
    "out_of_office": fixtures.out_of_office_from,
}  # fmt: skip


def lead_says(clock: TestClock, key: str, kind: str = "reply", *, sender: str = SENDER, read: bool = True, to_message=None, **kw):
    """The lead answers the latest email they got from `sender` (or `to_message`): `kind` is a fixtures builder
    (reply, interested, not_interested, quoted, long, unsubscribe, out_of_office) or "bounce"; extra keywords go to
    reply_from (text=, html_only=, attachment=, quote=, subject=). Drops it in the sending mailbox at the test clock's
    time and, unless read=False, runs an inbox pass. Returns the message the lead sent."""
    from harness.ticks import run_read

    address = fixtures.LEADS[key].email
    if to_message is None:
        got = [m for m in mail.messages(address) if sender in (m["From"] or "")]
        assert got, f"{key} has no email from {sender} to answer"
        to_message = got[-1]
    subject, ref = to_message["Subject"], mail.message_id(to_message)
    clock.advance(minutes=1)  # an answer comes after the email it answers (a Date header only has whole seconds)
    if kind == "bounce":
        msg = fixtures.bounce_for(address, sender, ref, subject, clock.now, **kw)
    elif kw:
        msg = fixtures.reply_from(address, sender, subject.removeprefix("Re: "), ref, clock.now, **kw)
    else:
        msg = _SAYS[kind](address, sender, subject.removeprefix("Re: "), ref, clock.now)
    mail.append_at(sender, "INBOX", msg, clock.now)
    if read:
        run_read(clock.advance(minutes=5))
    return msg


_QUERY_NAMES = {"campaign_id": "campaignId", "mailbox_id": "mailboxId"}


def inbox(api: httpx.Client, **filters) -> dict:
    """GET /inbox/conversations (contracts/api.md): view=, unread=, archived=, campaign_id=, mailbox_id=, tag=, q=."""
    params = {_QUERY_NAMES.get(k, k): (str(v).lower() if isinstance(v, bool) else v) for k, v in filters.items() if v is not None}
    return ok(api.get("/inbox/conversations", params=params))


def inbox_leads(api: httpx.Client, **filters) -> list[str]:
    """The lead addresses listed, in order."""
    return [row["lead"]["email"] for row in inbox(api, **filters)["items"]]


def conversation_of(api: httpx.Client, key: str, campaign_id: str | None = None) -> dict:
    """The lead's conversation row (any view, archived or not)."""
    address = fixtures.LEADS[key].email
    for archived in (False, True):
        for row in inbox(api, view="all", archived=archived, campaign_id=campaign_id, limit=100)["items"]:
            if row["lead"]["email"] == address:
                return row
    raise AssertionError(f"no conversation for {key}")


def conversation(api: httpx.Client, cid: str) -> dict:
    return ok(api.get(f"/inbox/conversations/{cid}"))


def answer(api: httpx.Client, cid: str, body: str) -> httpx.Response:
    return api.post(f"/inbox/conversations/{cid}/answer", json={"body": body})


def forward(api: httpx.Client, cid: str, source: dict, to: str, note: str = "") -> httpx.Response:
    return api.post(f"/inbox/conversations/{cid}/forward", json={"source": source, "to": to, "note": note})


def set_tag(api: httpx.Client, cid: str, tag: str) -> httpx.Response:
    return api.put(f"/inbox/conversations/{cid}/tag", json={"tag": tag})


def received(address: str) -> list:
    """Every email in a harness mailbox's inbox, oldest first."""
    return mail.messages(address)


# ---------- Spintax, variants and subsequences (specs/004-sequence-variants) ----------


def many_leads(n: int) -> list[str]:
    """The first n bulk leads (many01…), added to the seed workspace; returns their keys."""
    from harness import seed

    return seed.add_many_leads(n)


def fast_rules(**more) -> dict:
    """Rules for bulk tests: a one-minute gap between a mailbox's sends, no company stop."""
    return {"minGapMinutes": 1, "maxGapMinutes": 1, "stopCompany": False} | more


def four_mailboxes(api: httpx.Client) -> list[dict]:
    return [add_sender(api, a) for a in ("send1@coldbrew.test", "send2@coldbrew.test", "spare1@coldbrew.test", "spare2@coldbrew.test")]


def variants_step(texts: list[tuple[str, str]], *, split: str = "equal", weights: list[int] | None = None,
                  thread: str = "new", paused: list[str] | None = None, delay_days: int = 0) -> dict:  # fmt: skip
    """An email step with variants A, B… from (subject, body) pairs (contracts/api.md)."""
    letters = "ABCDE"
    variants = [{"letter": letters[i], "subject": s, "body": b, "weight": (weights or [1] * len(texts))[i],
                 "paused": letters[i] in (paused or [])} for i, (s, b) in enumerate(texts)]  # fmt: skip
    return {"delayDays": delay_days, "action": "email", "threadMode": thread, "subject": texts[0][0], "body": texts[0][1],
            "split": split, "variants": variants}  # fmt: skip


def add_subsequence(api: httpx.Client, campaign_id: str, **fields) -> httpx.Response:
    body = {"name": "E2E subsequence", "trigger": "tag", "tag": "interested", "steps": [{"delayDays": 0, "body": "Here is my calendar."}]}
    return api.post(f"/campaigns/{campaign_id}/subsequences", json=body | fields)


def campaign_with_subsequences(api: httpx.Client, clock: TestClock, keys: list[str], subsequences: list[dict], *,
                               steps: list[dict] | None = None, rules: dict | None = None, add_mailbox: bool = True,
                               send: bool = True) -> dict:  # fmt: skip
    """A campaign whose subsequences are added while it's a draft (they're locked once it runs), then started, with
    `keys` enrolled and email 1 sent to each."""
    if add_mailbox:
        add_sender(api, SENDER)
    campaign = make_campaign(api, steps or [FIRST_STEP, follow_up(2)], rules=rules, activate=False)
    for sub in subsequences:
        ok(add_subsequence(api, campaign["id"], **sub))
    campaign = ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"}))
    assert enroll(api, campaign["id"], keys)["added"] == len(keys)
    if send:
        send_rounds(clock, len(keys), campaign_id=campaign["id"])
    return campaign


def tick(clock: TestClock, **advance) -> dict:
    """One send pass (campaign steps, then subsequence emails) after moving the clock (default: 16 minutes, past any
    mailbox gap)."""
    from harness.ticks import run_send

    return run_send(clock.advance(**(advance or {"minutes": 16})))


def subsequence_runs(campaign_id: str) -> list[dict]:
    return query("select r.*, s.name, l.email from outreach.eo_subsequence_runs r join outreach.eo_subsequences s on s.id = r.subsequence_id "
                 "join outreach.eo_leads l on l.id = r.lead_id where s.sequence_id = cast(:c as uuid) order by r.started_at", c=campaign_id)  # fmt: skip


def subsequence_story(campaign_id: str, email: str, clock: TestClock, last_tick: dict | None = None) -> str:
    """Why a lead's subsequence email did or didn't go, for an assert message: the clock, the last send pass, the run
    (status, next send, step) and every step run on the lead's enrollment (sent, failed with its error, skipped)."""
    runs = [{k: r[k] for k in ("name", "status", "stop_reason", "next_step_order", "started_at", "next_run_at")}
            for r in subsequence_runs(campaign_id) if r["email"] == email]  # fmt: skip
    steps = query("select r.status, r.subsequence_step, r.ran_at, r.error from outreach.eo_step_runs r "
                  "join outreach.eo_enrollments e on e.id = r.enrollment_id join outreach.eo_leads l on l.id = e.lead_id "
                  "where e.sequence_id = cast(:c as uuid) and l.email = :e order by r.ran_at", c=campaign_id, e=email)  # fmt: skip
    return f"clock={clock.now.isoformat()} last_tick={last_tick} runs={runs} step_runs={steps}"


def sends_by_variant(campaign_id: str, step_order: int = 1) -> dict[str, int]:
    """Leads sent each variant of a step (sent runs only)."""
    rows = query("select r.variant, count(distinct r.enrollment_id) as n from outreach.eo_step_runs r "
                 "join outreach.eo_sequence_steps s on s.id = r.step_id where s.sequence_id = cast(:c as uuid) "
                 "and s.step_order = :o and r.status = 'sent' group by r.variant", c=campaign_id, o=step_order)  # fmt: skip
    return {r["variant"]: r["n"] for r in rows}


def analytics_overview(api: httpx.Client, days: int = 7) -> dict:
    return ok(api.get("/analytics/overview", params={"days": days}))


def campaign_analytics(api: httpx.Client, campaign_id: str, range: str = "7d") -> dict:  # noqa: A002
    return ok(api.get(f"/analytics/campaigns/{campaign_id}", params={"range": range}))


def analytics_tags(api: httpx.Client, days: int = 30) -> dict:
    return ok(api.get("/analytics/tags", params={"days": days}))


def totals_of(view: dict) -> dict:
    return view["totals"]


def day_row(view: dict, day) -> dict:
    """That UTC day's row of a view's `daily` list (`day` a date or YYYY-MM-DD)."""
    key = day if isinstance(day, str) else day.isoformat()
    (row,) = [r for r in view["daily"] if r["day"] == key]
    return row


# ---------- Mailbox panel (specs/006-mailbox-panel) ----------


def mailbox_panel(api: httpx.Client, sender_id: str) -> dict:
    return ok(api.get(f"/senders/{sender_id}/panel"))


def capacity(api: httpx.Client) -> dict:
    return ok(api.get("/senders/capacity"))


def sender_id(api: httpx.Client, address: str) -> str:
    (found,) = [s["id"] for s in ok(api.get("/senders")) if s["fromEmail"] == address]
    return found


def set_usage(address: str, day, sent: int) -> None:
    """What a mailbox counted against its daily limit on a UTC day (a date), set directly for capacity setups."""
    execute("""
        insert into outreach.eo_sender_usage (sender_account_id, day, sent)
        select id, :d, :n from outreach.eo_sender_accounts where from_email = :a
        on conflict (sender_account_id, day) do update set sent = excluded.sent
    """, a=address, d=day, n=sent)  # fmt: skip


def seed_warmup(from_addr: str, to_addr: str, *, sent_at, landed_in: str | None = "inbox", rescued: bool = False, replied: bool = False,
                status: str = "sent", error: str | None = None, count: int = 1) -> None:  # fmt: skip
    """`count` warm-up emails from one warming mailbox to another, as the warmer records them (statuses that would take
    days of live warming to reach)."""
    for _ in range(count):
        execute("""
            insert into outreach.eo_warmup_messages (workspace_id, from_account_id, to_account_id, message_id, subject, status, sent_at,
                                                     landed_in, rescued_from_spam, replied_at, error)
            select f.workspace_id, f.id, t.id, '<seed-' || gen_random_uuid() || '@warm.test>', 'Seeded', :status, :at,
                   :landed, :rescued, case when cast(:replied as boolean) then cast(:at as timestamptz) + interval '1 hour' end, :error
            from outreach.eo_sender_accounts f, outreach.eo_sender_accounts t where f.from_email = :f and t.from_email = :t
        """, f=from_addr, t=to_addr, status=status, at=sent_at, landed=landed_in if status == "sent" else None, rescued=rescued,
                replied=replied, error=error)  # fmt: skip


def due_now(clock: TestClock, campaign_id: str, key: str | None = None) -> None:
    """Make a campaign's active leads (or one lead) due at the test clock's time: send times are spread across the
    window, and analytics tests keep their activity close to the API's real today."""
    sql = "update outreach.eo_enrollments set next_run_at = :t where sequence_id = cast(:c as uuid) and status = 'active'"
    if key is None:
        execute(sql, t=clock.now, c=campaign_id)
    else:
        execute(sql + " and lead_id = cast(:l as uuid)", t=clock.now, c=campaign_id, l=lead_id(key))


def pin_morning(clock: TestClock) -> None:
    """Start at 10:00 UTC tomorrow, so a scenario's activity falls on one UTC day at known hours whatever the real
    time is. Call align_days before reading analytics."""
    from datetime import UTC, datetime, time, timedelta

    clock.set(datetime.combine((clock.now + timedelta(days=1)).date(), time(10, 0), UTC))


def align_days(clock: TestClock) -> None:
    """Move what was stamped on a day after the API's (real) today back to today (harness.db.align_days)."""
    from harness import db

    db.align_days(clock.now.date())


def backdate(days: int) -> None:
    """Make everything analytics reads `days` older (old activity for range tests)."""
    from harness import db

    db.backdate(days)


def start_campaign(api: httpx.Client, clock: TestClock, keys: list[str], *, steps: list[dict] | None = None, name: str = "E2E campaign",
                   sender: str = SENDER, rules: dict | None = None, add_mailbox: bool = True, gap_minutes: int = 16,
                   send: bool = True) -> dict:  # fmt: skip
    """A mailbox, an active campaign with `keys` enrolled, and (unless send=False) email 1 sent to each of them."""
    if add_mailbox:
        add_sender(api, sender)
    campaign = make_campaign(api, steps or [FIRST_STEP, follow_up(2)], name=name, rules=rules)
    assert enroll(api, campaign["id"], keys)["added"] == len(keys)
    if send:
        send_rounds(clock, len(keys), campaign_id=campaign["id"], gap_minutes=gap_minutes, max_rounds=max(60, len(keys) * 2))
    return campaign


# ---------- Security and team (specs/008-security-team) ----------


@pytest.fixture
def hooks():
    """A local webhook receiver for this test (harness.hook_receiver)."""
    from harness.hook_receiver import Receiver

    receiver = Receiver().start()
    try:
        yield receiver
    finally:
        receiver.stop()


def sign_in_token(email: str) -> str:
    """A fresh password sign-in: a new session each time (Supabase Auth)."""
    return _sign_in(email)


def client_with_token(token: str, workspace_id: str) -> httpx.Client:
    """An API client for an existing access token (one session)."""
    return httpx.Client(base_url=API, timeout=60, headers={
        "Authorization": f"Bearer {token}", "X-Coldbrew-Secret": os.environ["API_SECRET"], "X-Workspace-Id": workspace_id})  # fmt: skip


def key_client(key: str) -> httpx.Client:
    """What an outside tool does: the API with a workspace API key (the dashboard's proxy adds the server secret)."""
    return httpx.Client(base_url=API, timeout=60, headers={"Authorization": f"Bearer {key}", "X-Coldbrew-Secret": os.environ["API_SECRET"]})


# ---------- Coldbrew's flow on its own sending (specs/010-coldbrew-own-sending) ----------


def icp_campaign(icp_id: str) -> dict:
    """The ICP's own campaign row (eo_sequences), with its steps' delays and bodies."""
    [row] = query("select * from outreach.eo_sequences where lead_intel_icp_id = :i", i=icp_id)
    row["steps"] = query("select step_order, delay_days, thread_mode, body from outreach.eo_sequence_steps "
                         "where sequence_id = :s order by step_order", s=row["id"])  # fmt: skip
    return row


def all_day(campaign_id) -> None:
    """Every day, all day, in UTC: an ICP campaign is made with the default window (weekdays, New York office hours)."""
    import json

    execute("update outreach.eo_sequences set schedule = cast(:s as jsonb) where id = :c", s=json.dumps(ALL_DAY), c=str(campaign_id))


def first_email_ids(keys: list[str]) -> list[str]:
    return [str(query("select id from outreach.eo_emails where lead_id = :l and step = 1", l=lead_id(k))[0]["id"]) for k in keys]


def queue_leads(api: httpx.Client, keys: list[str], **body) -> dict:
    """What Queue on the Drafts page does: POST /jobs for /sending/queue with the leads' approved first emails. The
    harness has no Celery worker, so the job runs here, exactly as the worker runs it (background.run_job). Returns the
    queue's answer."""
    from background import run_job

    job = ok(api.post("/jobs", json={"path": "/sending/queue", "body": {"emailIds": first_email_ids(keys)} | body}))
    asyncio.run(run_job(uuid(job["id"])))
    done = ok(api.get(f"/jobs/{job['id']}"))
    assert done["status"] == "done", done
    return done["result"]


def first_email(key: str) -> dict:
    return query("select * from outreach.eo_emails where lead_id = :l and step = 1", l=lead_id(key))[0]


def send_events(key: str) -> list[str]:
    """The lead's timeline (eo_send_events) from Coldbrew's own sending, oldest first."""
    return [r["type"] for r in query("select type from outreach.eo_send_events where lead_id = :l and provider = 'coldbrew' "
                                     "order by occurred_at, received_at", l=lead_id(key))]  # fmt: skip


def add_leads(keys_and_emails: list[tuple[str, str]]) -> None:
    """Extra approved leads in the seed ICP (first name = key), each with an approved first email."""
    import uuid as uuid_module

    ws = query("select id from outreach.eo_workspaces where name = :n", n=fixtures.WORKSPACE_NAME)[0]["id"]
    icp = query("select lead_intel_icp_id from outreach.eo_leads where workspace_id = :w and lead_intel_icp_id is not null limit 1", w=ws)[0]
    for key, address in keys_and_emails:
        lid = str(uuid_module.uuid4())
        execute("insert into outreach.eo_leads (id, workspace_id, lead_intel_icp_id, first_name, last_name, email, title, company, domain, "
                "origin, status) values (:id, :w, :i, :f, 'Test', :e, 'Owner', :c, :d, 'manual', 'approved')",
                id=lid, w=ws, i=icp["lead_intel_icp_id"], f=key, e=address, c=f"{key} Clinic", d=f"{key}-clinic.test")  # fmt: skip
        execute("insert into outreach.eo_emails (workspace_id, lead_id, step, subject, body, status, approved_at, confidence) "
                "values (:w, :l, 1, :s, :b, 'approved', now(), 90)", w=ws, l=lid, s=f"Quick idea for {key}", b=f"Hi {key}, first email.")
