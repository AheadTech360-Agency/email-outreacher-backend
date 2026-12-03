"""One scheduler, inbox-reader or warmer pass, run on demand at the test clock's time (research R6, R7).

These mirror jobs.own_send / own_read / own_warm for email, with three differences, all for the harness:
- `now` is given (the test clock), never the wall clock;
- AI follow-ups come from a fixed stand-in writer, so no outside service is ever called (FR-008);
- sending and warm-up are live: the harness's whole point is real SMTP/IMAP against its own mail server.
LinkedIn and Instagram steps are not run (Unipile can't run locally; out of scope).

Import this only after settings.activate(), so the backend's cached settings are the harness's.
"""

import asyncio
from datetime import datetime
from typing import Any

STAND_IN_CONFIDENCE = 80


def stand_in_text(step: int, first_name: str) -> str:
    return f"E2E follow-up {step} for {first_name}."


async def stand_in_writer(session, lead, first, step: int, earlier: dict[int, str]) -> tuple[str | None, str | None]:
    """Same contract as services.own_sending.coldbrew_writer's writer, and like it the follow-up is kept on the lead
    (eo_emails, step 2–5) so a later pass reuses it. Records nothing with outside providers."""
    from crud import SendingRepo

    body = stand_in_text(step, lead.first_name or "there")
    await SendingRepo(session).add_follow_up(first, step, body, None, STAND_IN_CONFIDENCE, 0.0)
    return body, None


async def _no_alert(lead) -> bool:
    return False  # the team-notification email has nowhere to go in the harness


STAND_IN_MODEL = "stand-in"
STAND_IN_TOKENS = (40, 3)


async def stand_in_tagger(reply_text: str, answered_text: str):
    """The Master Inbox's AI tagger in the harness (specs/003-master-inbox FR-011, FR-019): fixed rules, no network,
    the same TagResult as services.reply_tagger. "not interested" -> not_interested; "interested" -> interested;
    "[ai-unsure]" -> Neutral (not sure); "[ai-fails]" -> a failed call (Neutral); anything else -> neutral."""
    from services.reply_tagger import TagResult

    text = reply_text.lower()
    tokens = {"input_tokens": STAND_IN_TOKENS[0], "output_tokens": STAND_IN_TOKENS[1]}
    if "[ai-fails]" in text:
        return TagResult("neutral", STAND_IN_MODEL, error="The stand-in tagger failed on purpose.")
    if "[ai-unsure]" in text:
        return TagResult("neutral", STAND_IN_MODEL, **tokens)
    if "not interested" in text:
        return TagResult("not_interested", STAND_IN_MODEL, **tokens)
    if "interested" in text:
        return TagResult("interested", STAND_IN_MODEL, **tokens)
    return TagResult("neutral", STAND_IN_MODEL, **tokens)


async def _send(now: datetime, live: bool = True) -> dict[str, Any]:
    from sqlalchemy import select

    from database import get_engine, get_sessionmaker
    from lead_intel import LeadIntelRepo
    from models import Workspace
    from services.own_sending import ensure_icp_campaigns, send_due, write_ahead

    try:
        async with get_sessionmaker()() as session, get_engine().connect() as conn:
            await conn.execution_options(postgresql_readonly=True)
            try:
                icps = await LeadIntelRepo(conn).icp_names()
                for workspace_id in await session.scalars(select(Workspace.id)):
                    await ensure_icp_campaigns(session, workspace_id, icps)
                ahead = await write_ahead(session, stand_in_writer, now=now)  # like jobs.own_send: written a day ahead
                s = await send_due(session, live=live, now=now, write_follow_up=stand_in_writer)
                from services.subsequences import send_subsequences

                b = await send_subsequences(session, live=live, now=now)
            finally:
                await conn.rollback()
        return {"kind": "send", "now": now.isoformat(), "live": live, "sent": s.sent, "dry_run": s.dry_run, "failed": s.failed, "bounced": s.bounced,
                "skipped": s.skipped, "notes": s.notes, "subsequences_sent": b.sent, "written_ahead": ahead.written}  # fmt: skip
    finally:
        await get_engine().dispose()


async def _read(now: datetime, tag=None) -> dict[str, Any]:
    """`tag`: the AI tagger to use instead of the stand-in (a test that checks what the tagger sees)."""
    from config import get_settings
    from database import get_engine, get_sessionmaker
    from services.own_sending import read_inboxes

    try:
        async with get_sessionmaker()() as session:
            r = await read_inboxes(session, now=now, alert=_no_alert, warmup_markers=get_settings().warmup_marker_list,
                                   tag=tag or stand_in_tagger)  # fmt: skip
        return {"kind": "read", "now": now.isoformat(), "read": r.read, "recorded": r.recorded, "failed": r.failed}
    finally:
        await get_engine().dispose()


async def _warm(now: datetime, tick_minutes: int = 5) -> dict[str, Any]:
    from database import get_engine, get_sessionmaker
    from services.warmup import warm_engage, warm_send

    try:
        async with get_sessionmaker()() as session:
            sent = await warm_send(session, live=True, now=now, tick_minutes=tick_minutes)
            engaged = await warm_engage(session, live=True, now=now)
        return {"kind": "warm", "now": now.isoformat(), "sent": sent.sent, "dry_run": sent.dry_run, "failed": sent.failed,
                "opened": engaged.opened, "rescued": engaged.rescued, "replied": engaged.replied,
                "notes": sent.notes + engaged.notes}  # fmt: skip
    finally:
        await get_engine().dispose()


def run_send(now: datetime, live: bool = True) -> dict[str, Any]:
    """live=False is the engine's dry run (FR-020); the harness is otherwise always live."""
    return asyncio.run(_send(now, live))


def run_read(now: datetime, tag=None) -> dict[str, Any]:
    return asyncio.run(_read(now, tag))


def run_warm(now: datetime, tick_minutes: int = 5) -> dict[str, Any]:
    return asyncio.run(_warm(now, tick_minutes))


async def _warm_part(part: str, now: datetime, tick_minutes: int) -> dict[str, Any]:
    from database import get_engine, get_sessionmaker
    from services.warmup import warm_engage, warm_send

    try:
        async with get_sessionmaker()() as session:
            if part == "send":
                r = await warm_send(session, live=True, now=now, tick_minutes=tick_minutes)
            else:
                r = await warm_engage(session, live=True, now=now)
        return {"kind": f"warm-{part}", "now": now.isoformat(), "sent": r.sent, "failed": r.failed, "opened": r.opened,
                "rescued": r.rescued, "replied": r.replied, "notes": r.notes}  # fmt: skip
    finally:
        await get_engine().dispose()


def run_warm_send(now: datetime, tick_minutes: int = 5) -> dict[str, Any]:
    """Only the warmer's sending half (a full warm pass engages right after): lets a test act between the two."""
    return asyncio.run(_warm_part("send", now, tick_minutes))


def run_warm_engage(now: datetime) -> dict[str, Any]:
    """Only the warmer's engaging half: open, rescue from spam, star, reply."""
    return asyncio.run(_warm_part("engage", now, 5))


async def _hooks(now: datetime) -> dict[str, Any]:
    from database import get_engine, get_sessionmaker
    from services.webhooks_out import deliver_due

    try:
        async with get_sessionmaker()() as session:
            return {"kind": "hooks", "now": now.isoformat()} | await deliver_due(session, now=now)
    finally:
        await get_engine().dispose()


def run_hooks(now: datetime) -> dict[str, Any]:
    """One outbound webhook delivery pass (specs/008-security-team)."""
    return asyncio.run(_hooks(now))


RUNNERS = {"send": run_send, "read": run_read, "warm": run_warm, "hooks": run_hooks}
