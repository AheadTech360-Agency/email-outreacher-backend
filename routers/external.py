"""The read-only API for a workspace's own tools (specs/008-security-team US3, contracts/api.md). Reached through the
dashboard's proxy (which adds the server secret) with a workspace API key; every route only reads, with the same
services the dashboard uses, so the numbers are the dashboard's. Any other method is refused (405)."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from dependencies import require_api_key, require_api_secret
from models import ApiKey, SenderAccount, Sequence
from routers.analytics import CampaignAnalytics
from routers.senders import Capacity
from schemas import ApiModel
from services import analytics

router = APIRouter(prefix="/external", tags=["external"], dependencies=[Depends(require_api_secret)])


class Totals(ApiModel):
    sent: int
    replied: int
    bounced: int
    enrolled: int
    finished: int


class CampaignOut(ApiModel):
    id: UUID
    name: str
    status: str
    channel: str
    created_at: datetime
    analytics: Totals


class MailboxOut(ApiModel):
    id: UUID
    from_email: str
    pool: str
    status: str
    daily_limit: int
    sent_today: int


class Mailboxes(ApiModel):
    capacity: Capacity
    mailboxes: list[MailboxOut]


class LeadOut(ApiModel):
    email: str | None
    name: str | None
    status: str
    stop_reason: str | None
    next_run_at: datetime | None


async def _campaign(session: AsyncSession, key: ApiKey, campaign_id: UUID) -> Sequence:
    row = await session.get(Sequence, campaign_id)
    if row is None or row.workspace_id != key.workspace_id:
        raise HTTPException(404, "Campaign not found")
    return row


@router.get("/campaigns", response_model=list[CampaignOut])
async def campaigns(key: ApiKey = Depends(require_api_key), session: AsyncSession = Depends(get_session)):
    rows = list(await session.scalars(select(Sequence).where(Sequence.workspace_id == key.workspace_id).order_by(Sequence.created_at)))
    totals = await analytics.campaign_totals(session, key.workspace_id, [r.id for r in rows])
    zero = {"sent": 0, "replied": 0, "bounced": 0, "enrolled": 0, "finished": 0}
    return [{"id": r.id, "name": r.name, "status": r.status, "channel": r.channel, "created_at": r.created_at,
             "analytics": totals.get(r.id, zero)} for r in rows]  # fmt: skip


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
async def campaign(campaign_id: UUID, key: ApiKey = Depends(require_api_key), session: AsyncSession = Depends(get_session)):
    r = await _campaign(session, key, campaign_id)
    totals = (await analytics.campaign_totals(session, key.workspace_id, [r.id])).get(r.id) or {"sent": 0, "replied": 0, "bounced": 0,
                                                                                                "enrolled": 0, "finished": 0}  # fmt: skip
    return {"id": r.id, "name": r.name, "status": r.status, "channel": r.channel, "created_at": r.created_at, "analytics": totals}


@router.get("/campaigns/{campaign_id}/analytics", response_model=CampaignAnalytics)
async def campaign_analytics(campaign_id: UUID, range: str = Query("7d"), key: ApiKey = Depends(require_api_key),  # noqa: A002
                             session: AsyncSession = Depends(get_session)):  # fmt: skip
    if range not in ("7d", "30d", "all"):
        raise HTTPException(422, "Pick 7d, 30d or all.")
    view = await analytics.campaign_view(session, key.workspace_id, campaign_id, range, datetime.now(UTC))
    if view is None:
        raise HTTPException(404, "Campaign not found")
    return view


@router.get("/campaigns/{campaign_id}/leads", response_model=list[LeadOut])
async def campaign_leads(campaign_id: UUID, key: ApiKey = Depends(require_api_key), session: AsyncSession = Depends(get_session)):
    from models import OUTREACH_SCHEMA

    await _campaign(session, key, campaign_id)
    rows = (await session.execute(text(f"""
        select l.email, nullif(trim(coalesce(l.first_name, '') || ' ' || coalesce(l.last_name, '')), '') as name, e.status, e.stop_reason,
               e.next_run_at
        from "{OUTREACH_SCHEMA}".eo_enrollments e join "{OUTREACH_SCHEMA}".eo_leads l on l.id = e.lead_id
        where e.sequence_id = :c and e.workspace_id = :ws order by l.email
    """), {"c": campaign_id, "ws": key.workspace_id})).all()  # fmt: skip
    return [dict(r._mapping) for r in rows]


@router.get("/mailboxes", response_model=Mailboxes)
async def mailboxes(key: ApiKey = Depends(require_api_key), session: AsyncSession = Depends(get_session)):
    now = datetime.now(UTC)
    rows = list(await session.scalars(select(SenderAccount).where(SenderAccount.workspace_id == key.workspace_id).order_by(SenderAccount.from_email)))
    used = await analytics._usage(session, [r.id for r in rows], now.date())
    return {"capacity": await analytics.capacity(session, key.workspace_id, now),
            "mailboxes": [{"id": r.id, "from_email": r.from_email, "pool": r.pool, "status": r.status, "daily_limit": r.daily_limit,
                           "sent_today": used.get(r.id, 0)} for r in rows]}  # fmt: skip
