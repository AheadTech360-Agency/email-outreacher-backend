"""The harness database: Coldbrew's migrations (DB_SCHEMA=outreach, research R3), Lead Intel's tables, and reset.

Everything runs in this process after settings.activate() and safety.require(), with the working directory in e2e/,
so the backend's own .env is never read. Every function checks the safety gate itself as well.
"""

import asyncio
import os
from datetime import timedelta

from harness import safety
from harness.settings import BACKEND


def _guard() -> None:
    safety.require(dict(os.environ))


def _alembic_config():
    from alembic.config import Config

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(BACKEND))
    return cfg


def migrate() -> None:
    """alembic upgrade head, against the harness database, with absolute paths (alembic.ini's are relative)."""
    _guard()
    from alembic import command

    command.upgrade(_alembic_config(), "head")


def downgrade(revision: str) -> None:
    """alembic downgrade to `revision`, against the harness database (migration tests; `migrate()` goes back to head)."""
    _guard()
    from alembic import command

    command.downgrade(_alembic_config(), revision)


async def _create_lead_intel_tables() -> None:
    from sqlalchemy import text

    from database import get_engine
    from lead_intel import lead_intel_metadata

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lead_intel_metadata.create_all)
            await conn.execute(text(ICPS_DEFAULTS))
    finally:
        await engine.dispose()


# Lead Intel's own icps table stamps a new ICP's id and times itself; Coldbrew's definitions don't say so, so the
# harness copy is told here (specs/010-coldbrew-own-sending: tests create ICPs through POST /icps).
ICPS_DEFAULTS = ("alter table public.icps alter column id set default gen_random_uuid(), "
                 "alter column created_at set default now(), alter column updated_at set default now()")  # fmt: skip


def create_lead_intel_tables() -> None:
    """Lead Intel's four tables in `public`, from the definitions Coldbrew reads them with (harness database only)."""
    _guard()
    asyncio.run(_create_lead_intel_tables())


async def _reset() -> None:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            tables = (await conn.execute(text(
                "select tablename from pg_tables where schemaname = 'outreach' and tablename like 'eo\\_%' "
                "and tablename <> 'eo_alembic_version'"
            ))).scalars().all()  # fmt: skip
            if tables:
                await conn.execute(text("truncate " + ", ".join(f'outreach."{t}"' for t in tables) + " restart identity cascade"))
            await conn.execute(text("delete from vault.secrets where name like 'coldbrew/sender/%'"))
            await conn.execute(text("delete from vault.secrets where name like 'coldbrew/webhook/%'"))  # specs/008-security-team
            for table in ("identity_keys", "field_metadata", "businesses", "icps"):
                await conn.execute(text(f'truncate public."{table}" cascade'))
            await conn.execute(text(ICPS_DEFAULTS))  # a harness made before these defaults gets them too
    finally:
        await engine.dispose()


def reset() -> None:
    """Empty Coldbrew's tables (not the migration history), the harness's Vault secrets and Lead Intel's tables."""
    _guard()
    asyncio.run(_reset())


# The times analytics reads (specs/005-sending-analytics). The API counts days by its own real clock, while send passes
# and the leads' answers carry the test clock's time (and an inbox answer is stamped after the message it answers).
ANALYTICS_TIMES = [
    ("eo_step_runs", "ran_at"), ("eo_inbound_events", "received_at"), ("eo_conversations", "last_inbound_at"),
    ("eo_conversations", "last_reply_at"), ("eo_conversations", "last_message_at"), ("eo_subsequence_runs", "started_at"),
    ("eo_exclusions", "created_at"), ("eo_inbox_messages", "sent_at"),
    ("eo_sequences", "created_at"),  # where a campaign's "all time" starts
    # specs/006-mailbox-panel: warm-up mail (the panel's Warm-up tab)
    ("eo_warmup_messages", "sent_at"), ("eo_warmup_messages", "opened_at"), ("eo_warmup_messages", "replied_at"),
]


async def _shift_usage(conn, days: int, after) -> None:
    """eo_sender_usage is one row per mailbox per day, so moved days are taken out and added back onto whatever is
    already there (a send pass stamps the test clock's day, a Master Inbox answer the real one)."""
    from sqlalchemy import text

    only = "where day > :after" if after is not None else ""
    moved = (await conn.execute(text(f"delete from outreach.eo_sender_usage {only} returning sender_account_id, day, sent"),
                                {"after": after})).all()  # fmt: skip
    for account_id, day, sent in moved:
        await conn.execute(text("""
            insert into outreach.eo_sender_usage (sender_account_id, day, sent) values (:a, :d, :n)
            on conflict (sender_account_id, day) do update set sent = outreach.eo_sender_usage.sent + excluded.sent
        """), {"a": account_id, "d": day + timedelta(days=days), "n": sent})  # fmt: skip


async def _shift_times(days: int, after) -> None:
    from sqlalchemy import text

    from database import get_engine

    engine = get_engine()
    try:
        async with engine.begin() as conn:
            for table, column in ANALYTICS_TIMES:
                only = f"and ({column} at time zone 'UTC')::date > :after" if after is not None else ""
                await conn.execute(text(f"update outreach.{table} set {column} = {column} + make_interval(days => :d) "
                                        f"where {column} is not null {only}"), {"d": days, "after": after})  # fmt: skip
            await _shift_usage(conn, days, after)
    finally:
        await engine.dispose()


def align_days(clock_day) -> int:
    """Move what was stamped on a day after the real UTC today back by whole days (today minus the test clock's day),
    so the API's ranges find it on today. Hours of day are kept; anything on or before today is left alone. Returns the
    days moved (0: nothing to do)."""
    from datetime import UTC, datetime

    _guard()
    today = datetime.now(UTC).date()
    days = (today - clock_day).days
    if days < 0:
        asyncio.run(_shift_times(days, today))
    return days


def backdate(days: int) -> None:
    """Make everything analytics reads `days` older (old activity for range tests)."""
    _guard()
    asyncio.run(_shift_times(-days, None))
