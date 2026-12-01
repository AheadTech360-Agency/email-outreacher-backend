"""Master Inbox speed check (specs/003-master-inbox T045, plan Performance Goals): 10,000 conversations in a throwaway
workspace, then the list (Smart, a search, a tag filter) and one 200-message thread timed through the real API, 50 times
each, as the admin test account (admins open every workspace). Prints p50/p95 in milliseconds and deletes the workspace.

Run from e2e\\ with the harness up:  .venv\\Scripts\\python -m harness.perf_inbox
"""

import asyncio
import json
import os
import statistics
import time

import httpx

from harness import fixtures, settings

CONVERSATIONS = 10_000
THREAD_MESSAGES = 200
RUNS = 50


async def _seed() -> tuple[str, str]:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            ws = (await conn.execute(text("insert into outreach.eo_workspaces (name) values ('E2E perf inbox') returning id"))).scalar_one()
            seq = (await conn.execute(text("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
                                           "values (:ws, 'Perf campaign', 'active', 'email', '{}'::jsonb) returning id"), {"ws": ws})).scalar_one()  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_leads (workspace_id, first_name, last_name, email, company, origin, status)
                select :ws, 'Lead', 'Number ' || n, 'perf' || n || '@perf.test', 'Company ' || (n % 500), 'manual', 'approved'
                from generate_series(1, :n) n
            """), {"ws": ws, "n": CONVERSATIONS})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, status, stop_reason)
                select :ws, :seq, l.id, 'stopped', 'replied' from outreach.eo_leads l where l.workspace_id = :ws
            """), {"ws": ws, "seq": seq})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_step_runs (workspace_id, enrollment_id, status, message_id, subject, body, ran_at)
                select :ws, e.id, 'sent', '<perf-s-' || e.id || '@perf.test>', 'Quick idea', 'Hi, a quick idea for you. Worth a chat?',
                       now() - interval '2 days'
                from outreach.eo_enrollments e where e.workspace_id = :ws
            """), {"ws": ws})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_inbound_events (workspace_id, enrollment_id, lead_id, type, message_id, from_email, subject,
                                                        snippet, body, received_at)
                select :ws, e.id, e.lead_id, 'reply', '<perf-r-' || e.id || '@perf.test>', 'perf@perf.test', 'Re: Quick idea',
                       'Thanks, tell me more about pricing.', 'Thanks, tell me more about pricing.',
                       now() - (random() * interval '2 days')
                from outreach.eo_enrollments e where e.workspace_id = :ws
            """), {"ws": ws})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_conversations (workspace_id, enrollment_id, lead_id, sequence_id, tag, tag_source, tag_event_id,
                                                       last_message_at, last_inbound_at, last_reply_at)
                select ev.workspace_id, ev.enrollment_id, ev.lead_id, :seq,
                       (array['interested', 'not_interested', 'neutral'])[1 + (abs(hashtext(ev.id::text)) % 3)], 'auto', ev.id,
                       ev.received_at, ev.received_at, ev.received_at
                from outreach.eo_inbound_events ev where ev.workspace_id = :ws
            """), {"ws": ws, "seq": seq})  # fmt: skip
            # One long conversation for the thread timing.
            long_id = (await conn.execute(text("select id from outreach.eo_conversations where workspace_id = :ws limit 1"), {"ws": ws})).scalar_one()
            await conn.execute(text("""
                insert into outreach.eo_inbound_events (workspace_id, enrollment_id, lead_id, type, message_id, from_email, subject, snippet,
                                                        body, received_at)
                select c.workspace_id, c.enrollment_id, c.lead_id, 'reply', '<perf-long-' || n || '@perf.test>', 'perf@perf.test',
                       'Re: Quick idea', 'More', repeat('More questions. ', 40), now() - n * interval '1 minute'
                from outreach.eo_conversations c, generate_series(1, :n) n where c.id = :c
            """), {"c": long_id, "n": THREAD_MESSAGES - 2})  # fmt: skip
        # As autovacuum would on a real database: fresh statistics for the planner.
        async with engine.connect() as conn:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            for table in ("eo_leads", "eo_enrollments", "eo_step_runs", "eo_inbound_events", "eo_conversations"):
                await conn.execute(text(f"analyze outreach.{table}"))
        return str(ws), str(long_id)
    finally:
        await engine.dispose()


async def _drop(ws: str) -> None:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            await conn.execute(text("delete from outreach.eo_workspaces where id = cast(:ws as uuid)"), {"ws": ws})
    finally:
        await engine.dispose()


def _time(client: httpx.Client, path: str, params: dict | None = None) -> dict[str, float]:
    client.get(path, params=params).raise_for_status()  # warm
    took = []
    for _ in range(RUNS):
        start = time.perf_counter()
        client.get(path, params=params).raise_for_status()
        took.append((time.perf_counter() - start) * 1000)
    took.sort()
    return {"p50": round(statistics.median(took), 1), "p95": round(took[int(len(took) * 0.95) - 1], 1)}


def main() -> None:
    values = settings.load()
    os.chdir(settings.E2E_DIR)
    settings.activate(values)
    from harness.settings import PORTS

    ws, long_id = asyncio.run(_seed())
    try:
        auth = httpx.post(f"{os.environ['SUPABASE_URL']}/auth/v1/token", params={"grant_type": "password"},
                          headers={"apikey": os.environ["HARNESS_SUPABASE_PUBLISHABLE_KEY"]},
                          json={"email": fixtures.ACCOUNTS[0].email, "password": os.environ["HARNESS_ACCOUNT_PASSWORD"]}, timeout=20)  # fmt: skip
        auth.raise_for_status()
        headers = {"X-Coldbrew-Secret": os.environ["API_SECRET"], "Authorization": f"Bearer {auth.json()['access_token']}", "X-Workspace-Id": ws}
        with httpx.Client(base_url=f"http://127.0.0.1:{PORTS['api']}/api/v1", headers=headers, timeout=60) as c:
            out = {
                "conversations": CONVERSATIONS,
                "list_smart": _time(c, "/inbox/conversations", {"view": "smart"}),
                "list_search": _time(c, "/inbox/conversations", {"view": "nonwarmup", "q": "Number 4242"}),
                "list_tag": _time(c, "/inbox/conversations", {"view": "nonwarmup", "tag": "interested"}),
                "thread_200": _time(c, f"/inbox/conversations/{long_id}"),
            }
        print(json.dumps(out))
    finally:
        asyncio.run(_drop(ws))


if __name__ == "__main__":
    main()
