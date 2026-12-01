"""Subsequence speed check (specs/004-sequence-variants T038, plan Performance Goals): 1,000 due subsequence runs in a
throwaway workspace, then send_subsequences timed (with a delivery that does nothing) against a pass with none due.
The extra time must stay under 200 ms. Prints milliseconds and deletes the workspace.

Run from e2e\\ with the harness up:  .venv\\Scripts\\python -m harness.perf_subsequences
"""

import asyncio
import json
import os
import statistics
import time

from harness import settings

RUNS = 1_000
PASSES = 10


async def _seed() -> str:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            ws = (await conn.execute(text("insert into outreach.eo_workspaces (name) values ('E2E perf subsequences') returning id"))).scalar_one()
            box = (await conn.execute(text(
                "insert into outreach.eo_sender_accounts (workspace_id, from_email, smtp_host, smtp_port, smtp_security, smtp_username, status, daily_limit) "
                "values (:ws, 'perf-box@perf.test', '127.0.0.1', 1, 'ssl', 'perf', 'ok', 500) returning id"), {"ws": ws})).scalar_one()  # fmt: skip
            seq = (await conn.execute(text(
                "insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) values (:ws, 'Perf', 'active', 'email', "
                "'{\"timezone\": \"UTC\", \"start\": \"00:00\", \"end\": \"23:59\", \"days\": [1,2,3,4,5,6,7]}'::jsonb) returning id"), {"ws": ws})).scalar_one()  # fmt: skip
            sub = (await conn.execute(text("insert into outreach.eo_subsequences (workspace_id, sequence_id, name, trigger, tag) "
                                           "values (:ws, :s, 'Perf', 'tag', 'interested') returning id"), {"ws": ws, "s": seq})).scalar_one()  # fmt: skip
            await conn.execute(text("insert into outreach.eo_subsequence_steps (subsequence_id, step_order, body) values (:sub, 1, 'Hi')"), {"sub": sub})
            await conn.execute(text("""
                insert into outreach.eo_leads (workspace_id, first_name, last_name, email, company, origin, status)
                select :ws, 'Perf', 'Lead ' || n, 'perfsub' || n || '@perf.test', 'Co', 'manual', 'approved' from generate_series(1, :n) n
            """), {"ws": ws, "n": RUNS})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, status, sender_account_id)
                select :ws, :s, l.id, 'stopped', :box from outreach.eo_leads l where l.workspace_id = :ws
            """), {"ws": ws, "s": seq, "box": box})  # fmt: skip
            await conn.execute(text("""
                insert into outreach.eo_subsequence_runs (workspace_id, subsequence_id, enrollment_id, lead_id, next_run_at, started_at)
                select :ws, :sub, e.id, e.lead_id, now() - interval '1 minute', now() - interval '2 minutes'
                from outreach.eo_enrollments e where e.workspace_id = :ws
            """), {"ws": ws, "sub": sub})  # fmt: skip
            # The mailbox sent a moment ago: every run waits for its gap, the case a busy pass is mostly made of.
            await conn.execute(text("""
                insert into outreach.eo_step_runs (workspace_id, enrollment_id, sender_account_id, status, ran_at)
                select :ws, e.id, :box, 'sent', now() from outreach.eo_enrollments e where e.workspace_id = :ws limit 1
            """), {"ws": ws, "box": box})  # fmt: skip
        return str(ws)
    finally:
        await engine.dispose()


async def _time(empty: bool) -> list[float]:
    from database import get_engine, get_sessionmaker
    from services.subsequences import send_subsequences

    took = []
    try:
        for _ in range(PASSES):
            async with get_sessionmaker()() as session:
                start = time.perf_counter()
                await send_subsequences(session, live=True, deliver=lambda *a: None, now=None if not empty else _past())
                took.append((time.perf_counter() - start) * 1000)
    finally:
        await get_engine().dispose()
    return took


def _past():
    from datetime import UTC, datetime

    return datetime(2000, 1, 1, tzinfo=UTC)  # nothing is due this early


async def _drop(ws: str) -> None:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            await conn.execute(text("delete from outreach.eo_workspaces where id = cast(:ws as uuid)"), {"ws": ws})
    finally:
        await engine.dispose()


def main() -> None:
    values = settings.load()
    os.chdir(settings.E2E_DIR)
    settings.activate(values)
    ws = asyncio.run(_seed())
    try:
        empty = asyncio.run(_time(empty=True))
        busy = asyncio.run(_time(empty=False))
        print(json.dumps({"runs_due": RUNS, "empty_pass_ms": round(statistics.median(empty), 1),
                          "busy_pass_ms": round(statistics.median(busy), 1),
                          "extra_ms": round(statistics.median(busy) - statistics.median(empty), 1)}))  # fmt: skip
    finally:
        asyncio.run(_drop(ws))


if __name__ == "__main__":
    main()
