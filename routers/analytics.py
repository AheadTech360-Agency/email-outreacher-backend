"""Sending analytics (specs/005-sending-analytics contracts/api.md): read-only views of how Coldbrew's own campaigns
do. Everyone in the workspace sees the same numbers (FR-012); Prospectors are refused by limit_prospectors. Counts
only: the browser works out shares (and shows "–" with nothing to divide by)."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from dependencies import require_workspace_id
from schemas import ApiModel
from services import analytics

router = APIRouter(prefix="/analytics", tags=["analytics"])


class Totals(ApiModel):
    contacted: int
    sent: int
    delivered: int
    bounced: int
    replied: int
    interested: int
    not_interested: int
    out_of_office: int
    unsubscribed: int
    answered_from_inbox: int


class DayRow(ApiModel):
    day: str
    sent: int
    replied: int
    interested: int
    bounced: int
    unsubscribed: int


class CampaignRow(ApiModel):
    id: UUID
    name: str
    status: str
    channel: str
    sent: int
    replied: int
    interested: int
    bounced: int
    enrolled: int
    finished: int


class Overview(ApiModel):
    range: dict
    totals: Totals
    daily: list[DayRow]
    campaigns: list[CampaignRow]


def _days(days: int) -> int:
    if days not in analytics.DASHBOARD_DAYS:
        raise HTTPException(422, "Pick 7, 14 or 30 days.")
    return days


@router.get("/overview", response_model=Overview)
async def overview(days: int = Query(7), workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):
    """The dashboard (US1): totals, replies per day and the campaigns table for the last 7, 14 or 30 UTC days."""
    return await analytics.overview(session, workspace_id, _days(days), datetime.now(UTC))


class CampaignTotals(Totals):
    enrolled: int
    queued: int
    finished: int


class CampaignInfo(ApiModel):
    id: UUID
    name: str
    status: str
    channel: str
    timezone: str


class ReplyBreakdown(ApiModel):
    interested: int
    not_interested: int
    neutral: int
    untagged: int
    out_of_office: int


class HourRow(ApiModel):
    hour: int
    sent: int


class StepRow(ApiModel):
    kind: str
    order: int
    label: str
    sent: int
    delivered: int
    bounced: int
    replied: int


class VariantRow(ApiModel):
    letter: str
    paused: bool
    sent: int
    delivered: int
    replied: int
    interested: int


class StepVariants(ApiModel):
    step: int
    rows: list[VariantRow]


class SubsequenceRow(ApiModel):
    id: UUID
    name: str
    started: int
    active: int
    completed: int
    stopped: dict[str, int]
    sent: int
    replied_after: int


class MailboxRow(ApiModel):
    id: UUID
    email: str
    provider: str
    sent: int
    bounced: int
    replied: int


class CampaignAnalytics(ApiModel):
    campaign: CampaignInfo
    range: dict
    totals: CampaignTotals
    daily: list[DayRow]
    reply_breakdown: ReplyBreakdown
    hours: list[HourRow]
    steps: list[StepRow]
    variants: list[StepVariants]
    subsequences: list[SubsequenceRow]
    mailboxes: list[MailboxRow]


@router.get("/campaigns/{campaign_id}", response_model=CampaignAnalytics)
async def campaign(campaign_id: UUID, range: str = Query("7d"), workspace_id: UUID = Depends(require_workspace_id),  # noqa: A002
                   session: AsyncSession = Depends(get_session)):  # fmt: skip
    """One campaign's analytics (US2, US3) for the last 7 or 30 days, or all its life."""
    if range not in ("7d", "30d", "all"):
        raise HTTPException(422, "Pick 7d, 30d or all.")
    view = await analytics.campaign_view(session, workspace_id, campaign_id, range, datetime.now(UTC))
    if view is None:
        raise HTTPException(404, "Campaign not found")
    return view


class TagCount(ApiModel):
    tag: str
    person: int
    ai: int
    total: int


class CampaignTags(ApiModel):
    campaign_id: UUID
    campaign: str
    tags: list[TagCount]


class TagsView(ApiModel):
    range: dict
    overall: list[TagCount]
    by_campaign: list[CampaignTags]


@router.get("/tags", response_model=TagsView)
async def tags(days: int = Query(30), workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):
    """The Master Inbox's tags as counts (US4) for the last 7, 14 or 30 UTC days."""
    return await analytics.tags(session, workspace_id, _days(days), datetime.now(UTC))
