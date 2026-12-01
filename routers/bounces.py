"""The bounce list (specs/002-sending-rules US2, contracts/api.md): addresses and domains the receiving server refused
for good. No campaign, in any workspace, ever enrolls or emails one. Everyone signed in can see it; Management and admins
add and remove entries. Entries are also added by the sending engine (a 5xx at send time, a 5.x.x delivery notice)."""

import re
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from crud import BounceRepo
from database import get_session
from dependencies import require_manager
from models import Bounce, Lead, Sequence
from schemas import ApiModel, ExclusionRef
from services.auth import CurrentUser

router = APIRouter(prefix="/bounces", tags=["bounce list"])

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DOMAIN = re.compile(r"^(?!-)[a-z0-9-]+(\.[a-z0-9-]+)+$")


class BounceIn(ApiModel):
    key_type: str = Field(pattern="^(email|domain)$")
    key_value: str = Field(min_length=3, max_length=254)

    @field_validator("key_value")
    @classmethod
    def clean(cls, value: str) -> str:
        return value.strip().lower().removeprefix("@")


class BounceOut(ApiModel):
    id: UUID
    key_type: str
    key_value: str
    source: str
    detail: str
    campaign: ExclusionRef | None = None
    lead: ExclusionRef | None = None
    created_at: datetime


class BounceList(ApiModel):
    items: list[BounceOut]
    total: int


async def refs(session: AsyncSession, rows: list) -> tuple[dict[UUID, ExclusionRef], dict[UUID, ExclusionRef]]:
    """The campaigns and leads some list entries point at, as small references for the dashboard."""
    seq_ids = {getattr(r, "sequence_id", None) for r in rows} - {None}
    lead_ids = {getattr(r, "lead_id", None) for r in rows} - {None}
    campaigns = {i: ExclusionRef(id=i, name=n) for i, n in (await session.execute(select(Sequence.id, Sequence.name).where(Sequence.id.in_(seq_ids)))).all()} if seq_ids else {}
    leads = {i: ExclusionRef(id=i, name=f"{f} {l}".strip() or (e or ""), email=e)
             for i, f, l, e in (await session.execute(select(Lead.id, Lead.first_name, Lead.last_name, Lead.email).where(Lead.id.in_(lead_ids)))).all()} if lead_ids else {}  # fmt: skip
    return campaigns, leads


def _out(b: Bounce, campaigns: dict, leads: dict) -> BounceOut:
    return BounceOut(id=b.id, key_type=b.key_type, key_value=b.key_value, source=b.source, detail=b.detail,
                     campaign=campaigns.get(b.sequence_id), lead=leads.get(b.lead_id), created_at=b.created_at)  # fmt: skip


@router.get("", response_model=BounceList)
async def list_bounces(q: str = "", limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                       session: AsyncSession = Depends(get_session)):  # fmt: skip
    rows, total = await BounceRepo(session).list(q, limit, offset)
    campaigns, leads = await refs(session, rows)
    return BounceList(items=[_out(b, campaigns, leads) for b in rows], total=total)


@router.post("", response_model=BounceOut, status_code=201)
async def add_bounce(body: BounceIn, user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):
    if not (EMAIL if body.key_type == "email" else DOMAIN).match(body.key_value):
        raise HTTPException(422, "That isn't an email address, like owner@inkco.com." if body.key_type == "email"
                            else "That isn't a domain, like inkco.com.")  # fmt: skip
    row = await BounceRepo(session).add(body.key_type, body.key_value, "manual", added_by=user.id)
    if row is None:
        raise HTTPException(409, f"{body.key_value} is already on the bounce list.")
    return _out(row, {}, {})


@router.delete("/{bounce_id}", status_code=204, response_class=Response)
async def remove_bounce(bounce_id: UUID, _: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):
    repo = BounceRepo(session)
    row = await repo.get(bounce_id)
    if row is None:
        raise HTTPException(404, "Not on the bounce list")
    await repo.delete(row)
    return Response(status_code=204)
