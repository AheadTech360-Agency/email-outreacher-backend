"""Analytics speed check (specs/005-sending-analytics T032, SC-002): a throwaway workspace with 100,000 sent emails over
the last 30 days, 3,000 replies (with conversations and tags), bounce notices and unsubscribes. Then each view's
service function (what the endpoint runs, minus HTTP) is timed 20 times: the dashboard for 30 days, the biggest
campaign for all time, and the Tags view for 30 days. p95 must stay under 2 s (Tags under 1 s). Prints milliseconds and
deletes the workspace.

Run from e2e\\ with the harness up:  .venv\\Scripts\\python -m harness.perf_analytics
"""

import asyncio
import json
import os
import statistics
import time

from harness import settings

LEADS = 20_000
STEPS = 5  # 100,000 sent emails
REPLIES = 3_000
NOTICES = 300
UNSUBS = 500
CAMPAIGNS = 5
RUNS = 20


async def _seed() -> tuple[str, str]:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            ws = (await conn.execute(text("insert into outreach.eo_workspaces (name) values ('E2E perf analytics') returning id"))).scalar_one()
            p = {"ws": ws}
            await conn.execute(text("""
                insert into outreach.eo_sender_accounts (workspace_id, from_email, smtp_host, smtp_port, smtp_security, smtp_username, status)
                select :ws, 'perf-box' || n || '@perf.test', '127.0.0.1', 1, 'ssl', 'perf', 'ok' from generate_series(1, 4) n
            """), p)  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule, created_at)
                select :ws, 'Perf ' || n, 'active', 'email',
                       '{"timezone": "America/Chicago", "start": "00:00", "end": "23:59", "days": [1,2,3,4,5,6,7]}'::jsonb,
                       now() - interval '40 days'
                from generate_series(1, :c) n
            """), p | {"c": CAMPAIGNS})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_sequence_steps (sequence_id, step_order, delay_days, body)
                select q.id, n, 2, 'Hi' from outreach.eo_sequences q, generate_series(1, :s) n where q.workspace_id = :ws
            """), p | {"s": STEPS})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_leads (workspace_id, first_name, last_name, email, company, origin, status)
                select :ws, 'Perf', 'Lead ' || n, 'perfan' || n || '@perf.test', 'Co', 'manual', 'approved' from generate_series(1, :n) n
            """), p | {"n": LEADS})  # fmt: skip
            # Leads shared out over the campaigns and mailboxes; most finished, some still going.
            await conn.execute(text("""
                with q as (select id, row_number() over (order by name) - 1 as i from outreach.eo_sequences where workspace_id = :ws),
                     b as (select id, row_number() over (order by from_email) - 1 as i from outreach.eo_sender_accounts where workspace_id = :ws),
                     l as (select id, row_number() over (order by email) as n from outreach.eo_leads where workspace_id = :ws)
                insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, sender_account_id, status, next_run_at)
                select :ws, q.id, l.id, b.id, case when l.n % 10 = 0 then 'active' else 'completed' end,
                       case when l.n % 10 = 0 then now() + interval '1 day' end
                from l join q on q.i = l.n % :c join b on b.i = l.n % 4
            """), p | {"c": CAMPAIGNS})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_step_runs (workspace_id, enrollment_id, step_id, sender_account_id, status, message_id, ran_at)
                select :ws, e.id, s.id, e.sender_account_id, 'sent', '<perf-' || e.id || '-' || s.step_order || '@perf.test>',
                       now() - (random() * interval '30 days')
                from outreach.eo_enrollments e join outreach.eo_sequence_steps s on s.sequence_id = e.sequence_id
                where e.workspace_id = :ws
            """), p)  # fmt: skip
            # Replies to step 1 of the first leads, each with a tagged conversation.
            await conn.execute(text("""
                insert into outreach.eo_inbound_events (workspace_id, sender_account_id, enrollment_id, lead_id, type, message_id, in_reply_to, received_at)
                select :ws, e.sender_account_id, e.id, e.lead_id, case when e.n % 10 = 0 then 'auto_reply' else 'reply' end,
                       '<perf-in-' || e.id || '@perf.test>', '<perf-' || e.id || '-1@perf.test>', now() - (random() * interval '29 days')
                from (select id, sender_account_id, lead_id, row_number() over (order by id) as n from outreach.eo_enrollments
                      where workspace_id = :ws) e
                where e.n <= :r
            """), p | {"r": REPLIES})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_conversations (workspace_id, enrollment_id, lead_id, sequence_id, tag, tag_source, last_message_at, last_inbound_at)
                select :ws, e.id, e.lead_id, e.sequence_id,
                       (array['interested', 'not_interested', 'neutral', 'out_of_office'])[1 + (abs(hashtext(e.id::text)) % 4)],
                       case when abs(hashtext(e.id::text)) % 3 = 0 then 'person' else 'auto' end, ev.received_at, ev.received_at
                from outreach.eo_inbound_events ev join outreach.eo_enrollments e on e.id = ev.enrollment_id where ev.workspace_id = :ws
            """), p)  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_inbound_events (workspace_id, enrollment_id, lead_id, type, message_id, in_reply_to, received_at)
                select :ws, r.enrollment_id, e.lead_id, 'bounce', '<perf-dsn-' || r.id || '@perf.test>', r.message_id, r.ran_at + interval '1 minute'
                from outreach.eo_step_runs r join outreach.eo_enrollments e on e.id = r.enrollment_id
                where r.workspace_id = :ws order by r.id limit :n
            """), p | {"n": NOTICES})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_exclusions (key_type, key_value, reason, source, lead_id, sequence_id, created_at)
                select 'email', l.email, 'unsubscribed', 'unsubscribe_link', l.id, e.sequence_id, now() - (random() * interval '30 days')
                from outreach.eo_enrollments e join outreach.eo_leads l on l.id = e.lead_id
                where e.workspace_id = :ws order by e.id desc limit :n
            """), p | {"n": UNSUBS})  # fmt: skip
            await conn.execute(text("analyze"))
            biggest = (await conn.execute(text("select id from outreach.eo_sequences where workspace_id = :ws order by name limit 1"), p)).scalar_one()
        return str(ws), str(biggest)
    finally:
        await engine.dispose()


async def _time(ws: str, campaign: str) -> dict[str, list[float]]:
    from datetime import UTC, datetime
    from uuid import UUID

    from database import get_engine, get_sessionmaker
    from services import analytics

    views = {
        "overview_30d": lambda s: analytics.overview(s, UUID(ws), 30, datetime.now(UTC)),
        "campaign_all": lambda s: analytics.campaign_view(s, UUID(ws), UUID(campaign), "all", datetime.now(UTC)),
        "tags_30d": lambda s: analytics.tags(s, UUID(ws), 30, datetime.now(UTC)),
    }
    took: dict[str, list[float]] = {k: [] for k in views}
    try:
        for name, view in views.items():
            for _ in range(RUNS):
                async with get_sessionmaker()() as session:
                    start = time.perf_counter()
                    await view(session)
                    took[name].append((time.perf_counter() - start) * 1000)
    finally:
        await get_engine().dispose()
    return took


async def _drop(ws: str) -> None:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            await conn.execute(text("delete from outreach.eo_exclusions where key_value like 'perfan%@perf.test'"))
            await conn.execute(text("delete from outreach.eo_workspaces where id = cast(:ws as uuid)"), {"ws": ws})
    finally:
        await engine.dispose()


def _p95(values: list[float]) -> float:
    return round(statistics.quantiles(values, n=20)[18], 1)


def main() -> None:
    values = settings.load()
    os.chdir(settings.E2E_DIR)
    settings.activate(values)
    ws, campaign = asyncio.run(_seed())
    try:
        took = asyncio.run(_time(ws, campaign))
        print(json.dumps({"sent": LEADS * STEPS, "replies": REPLIES} | {
            name: {"median_ms": round(statistics.median(v), 1), "p95_ms": _p95(v)} for name, v in took.items()}))  # fmt: skip
    finally:
        asyncio.run(_drop(ws))


if __name__ == "__main__":
    main()
