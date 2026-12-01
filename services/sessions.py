"""A person's own sign-in sessions (specs/008-security-team research R1), from Supabase Auth's own records
(auth.sessions: one row per sign-in, with the device it reported, its IP and when it was last refreshed). Ending one
deletes its row (its refresh tokens go with it), and get_current_user refuses its access tokens from then on.

Only ever the caller's own rows: every query is limited to their auth user id."""

import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)


async def ended(session: AsyncSession, session_id: UUID) -> bool:
    """Whether this sign-in session no longer exists. If the sessions can't be read (a missing grant), it's treated
    as live and logged, so a misconfiguration never signs everyone out."""
    try:
        found = await session.scalar(text("select 1 from auth.sessions where id = :id"), {"id": session_id})
    except DBAPIError:
        await session.rollback()
        log.warning("Couldn't read auth.sessions to check a sign-in; letting it through.", exc_info=True)
        return False
    return found is None


def _device(agent: str | None) -> str:
    """A short name for the device from its user agent, e.g. "Chrome on Windows"."""
    a = (agent or "").lower()
    if not a:
        return "Unknown device"
    browser = next((name for key, name in (("edg/", "Edge"), ("opr/", "Opera"), ("chrome/", "Chrome"), ("firefox/", "Firefox"),
                                           ("safari/", "Safari"), ("node", "A program"), ("python", "A program"), ("curl", "A program"))
                    if key in a), "A browser")  # fmt: skip
    system = next((name for key, name in (("windows", "Windows"), ("iphone", "iPhone"), ("ipad", "iPad"), ("android", "Android"),
                                          ("mac os", "Mac"), ("linux", "Linux")) if key in a), "")  # fmt: skip
    return f"{browser} on {system}" if system else browser


async def list_mine(session: AsyncSession, auth_user_id: UUID, current: UUID | None) -> list[dict]:
    rows = (await session.execute(text("""
        select id, user_agent, host(ip) as ip, created_at, coalesce(refreshed_at, updated_at, created_at) as last_used
        from auth.sessions where user_id = :me order by coalesce(refreshed_at, updated_at, created_at) desc
    """), {"me": auth_user_id})).all()  # fmt: skip
    return [{"id": r.id, "device": _device(r.user_agent), "ip": r.ip, "started_at": r.created_at,
             "last_used_at": r.last_used if isinstance(r.last_used, datetime) else r.created_at, "current": r.id == current}
            for r in rows]  # fmt: skip


async def end(session: AsyncSession, auth_user_id: UUID, session_id: UUID) -> bool:
    """End one of my sessions; False when it isn't mine (or gone)."""
    result = await session.execute(text("delete from auth.sessions where id = :id and user_id = :me"), {"id": session_id, "me": auth_user_id})
    await session.commit()
    return (result.rowcount or 0) > 0


async def end_others(session: AsyncSession, auth_user_id: UUID, current: UUID | None) -> int:
    result = await session.execute(text("delete from auth.sessions where user_id = :me and (cast(:current as uuid) is null or id <> :current)"),
                                   {"me": auth_user_id, "current": current})  # fmt: skip
    await session.commit()
    return result.rowcount or 0
