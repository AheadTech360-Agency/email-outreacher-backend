"""A campaign's subsequences (specs/004-sequence-variants US3, contracts/api.md): everyone who opens the sending
dashboard reads them; Management and admins add, edit, pause and delete them. Their content is locked while the campaign
runs (as its steps are, Phase 1); pausing and resuming one works any time. One that has started for a lead can't be
deleted (pause it instead), so what was sent stays attributable."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from dependencies import require_manager, require_workspace_id
from models import Sequence, Subsequence, SubsequenceRun, SubsequenceStep
from schemas import ApiModel
from services.auth import CurrentUser
from services.own_mail import VARIABLES, unknown_variables

router = APIRouter(tags=["subsequences"])

MAX_PER_CAMPAIGN = 10
LOCKED = "Pause the campaign to add or edit subsequences. Pausing one works while it runs."


class SubStepIn(ApiModel):
    delay_days: int = Field(default=0, ge=0, le=90)
    body: str = Field(min_length=1, max_length=20000)


class SubsequenceIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    trigger: Literal["tag", "no_reply", "phrase"]
    tag: Literal["interested", "not_interested", "neutral", "out_of_office"] | None = None
    ai_tags: bool = False
    phrase: str | None = Field(default=None, max_length=100)
    continue_on_reply: bool = False
    steps: list[SubStepIn] = Field(min_length=1, max_length=5)

    @field_validator("name")
    @classmethod
    def named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name it")
        return value.strip()

    @model_validator(mode="after")
    def trigger_fields(self) -> "SubsequenceIn":
        if self.trigger == "tag" and self.tag is None:
            raise ValueError("Pick the tag that starts it")
        if self.trigger == "phrase" and len((self.phrase or "").strip()) < 2:
            raise ValueError("Write the phrase a reply should contain (2 characters or more)")
        return self


class Stats(ApiModel):
    started: int = 0
    active: int = 0
    completed: int = 0
    stopped: int = 0


class SubsequenceOut(SubsequenceIn):
    id: UUID
    status: str
    position: int
    stats: Stats
    created_at: datetime


class StatusIn(ApiModel):
    status: Literal["active", "paused"]


def _check(body: SubsequenceIn) -> None:
    from services import spintax

    allowed = {k: v for k, v in VARIABLES.items() if k != "followUp"}  # written text only: no AI follow-up
    for i, step in enumerate(body.steps, 1):
        if bad := unknown_variables(step.body, allowed):
            raise HTTPException(422, f"Subsequence email {i} uses {', '.join('{{' + b + '}}' for b in bad)}, which it can't use. Use one of: "
                                     + ", ".join("{{" + v + "}}" for v in allowed) + ".")  # fmt: skip
        if error := spintax.check(step.body):
            raise HTTPException(422, f"Subsequence email {i}: {error}")


async def _campaign(session: AsyncSession, workspace_id: UUID, campaign_id: UUID, lock: bool = False) -> Sequence:
    query = select(Sequence).where(Sequence.workspace_id == workspace_id, Sequence.id == campaign_id)
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Campaign not found")
    if row.channel != "email":
        raise HTTPException(422, "LinkedIn and Instagram campaigns can't have variants, spintax or subsequences.")
    return row


async def _sub(session: AsyncSession, campaign: Sequence, sub_id: UUID) -> Subsequence:
    row = await session.scalar(select(Subsequence).where(Subsequence.id == sub_id, Subsequence.sequence_id == campaign.id))
    if row is None:
        raise HTTPException(404, "Subsequence not found")
    return row


async def _outs(session: AsyncSession, rows: list[Subsequence]) -> list[SubsequenceOut]:
    ids = [r.id for r in rows]
    steps: dict[UUID, list[SubsequenceStep]] = {i: [] for i in ids}
    for st in (await session.scalars(select(SubsequenceStep).where(SubsequenceStep.subsequence_id.in_(ids)).order_by(SubsequenceStep.step_order))) if ids else []:
        steps[st.subsequence_id].append(st)
    counts: dict[UUID, Stats] = {i: Stats() for i in ids}
    if ids:
        for sid, status, n in await session.execute(
            select(SubsequenceRun.subsequence_id, SubsequenceRun.status, func.count()).where(SubsequenceRun.subsequence_id.in_(ids))
            .group_by(SubsequenceRun.subsequence_id, SubsequenceRun.status)
        ):  # fmt: skip
            setattr(counts[sid], status, n)
            counts[sid].started += n
    return [
        SubsequenceOut(id=r.id, name=r.name, trigger=r.trigger, tag=r.tag, ai_tags=r.ai_tags, phrase=r.phrase, continue_on_reply=r.continue_on_reply,
                       status=r.status, position=r.position, created_at=r.created_at, stats=counts[r.id],
                       steps=[SubStepIn(delay_days=st.delay_days, body=st.body) for st in steps[r.id]])  # fmt: skip
        for r in rows
    ]


def _fields(body: SubsequenceIn) -> dict:
    return {"name": body.name, "trigger": body.trigger, "tag": body.tag if body.trigger == "tag" else None,
            "ai_tags": body.ai_tags if body.trigger == "tag" else False,
            "phrase": (body.phrase or "").strip() if body.trigger == "phrase" else None, "continue_on_reply": body.continue_on_reply}  # fmt: skip


async def _write_steps(session: AsyncSession, sub_id: UUID, body: SubsequenceIn) -> None:
    await session.execute(delete(SubsequenceStep).where(SubsequenceStep.subsequence_id == sub_id))
    for i, st in enumerate(body.steps, 1):
        session.add(SubsequenceStep(subsequence_id=sub_id, step_order=i, delay_days=st.delay_days, body=st.body))


async def _unique_name(session: AsyncSession, campaign: Sequence, name: str, besides: UUID | None = None) -> None:
    query = select(Subsequence.id).where(Subsequence.sequence_id == campaign.id, func.lower(Subsequence.name) == name.lower())
    if besides is not None:
        query = query.where(Subsequence.id != besides)
    if await session.scalar(query) is not None:
        raise HTTPException(409, f"This campaign already has a subsequence called {name}.")


@router.get("/campaigns/{campaign_id}/subsequences", response_model=list[SubsequenceOut])
async def list_subsequences(campaign_id: UUID, workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):
    campaign = await _campaign(session, workspace_id, campaign_id)
    rows = list(await session.scalars(select(Subsequence).where(Subsequence.sequence_id == campaign.id).order_by(Subsequence.position, Subsequence.created_at)))
    return await _outs(session, rows)


@router.post("/campaigns/{campaign_id}/subsequences", response_model=SubsequenceOut, status_code=201)
async def add_subsequence(campaign_id: UUID, body: SubsequenceIn, workspace_id: UUID = Depends(require_workspace_id),
                          _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    campaign = await _campaign(session, workspace_id, campaign_id, lock=True)
    if campaign.status == "active":
        raise HTTPException(409, LOCKED)
    _check(body)
    count = int(await session.scalar(select(func.count()).select_from(Subsequence).where(Subsequence.sequence_id == campaign.id)) or 0)
    if count >= MAX_PER_CAMPAIGN:
        raise HTTPException(409, f"A campaign can have at most {MAX_PER_CAMPAIGN} subsequences.")
    await _unique_name(session, campaign, body.name)
    row = Subsequence(workspace_id=workspace_id, sequence_id=campaign.id, position=count + 1, **_fields(body))
    session.add(row)
    await session.flush()
    await _write_steps(session, row.id, body)
    await session.commit()
    await session.refresh(row)
    return (await _outs(session, [row]))[0]


@router.put("/campaigns/{campaign_id}/subsequences/{sub_id}", response_model=SubsequenceOut)
async def edit_subsequence(campaign_id: UUID, sub_id: UUID, body: SubsequenceIn, workspace_id: UUID = Depends(require_workspace_id),
                           _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    campaign = await _campaign(session, workspace_id, campaign_id, lock=True)
    if campaign.status == "active":
        raise HTTPException(409, LOCKED)
    _check(body)
    row = await _sub(session, campaign, sub_id)
    await _unique_name(session, campaign, body.name, besides=row.id)
    for k, v in _fields(body).items():
        setattr(row, k, v)
    await _write_steps(session, row.id, body)
    await session.commit()
    await session.refresh(row)
    return (await _outs(session, [row]))[0]


@router.patch("/campaigns/{campaign_id}/subsequences/{sub_id}/status", response_model=SubsequenceOut)
async def set_subsequence_status(campaign_id: UUID, sub_id: UUID, body: StatusIn, workspace_id: UUID = Depends(require_workspace_id),
                                 _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    """Pause (nothing new starts, and its runs wait) or resume; allowed while the campaign runs."""
    campaign = await _campaign(session, workspace_id, campaign_id)
    row = await _sub(session, campaign, sub_id)
    row.status = body.status
    await session.commit()
    await session.refresh(row)
    return (await _outs(session, [row]))[0]


@router.delete("/campaigns/{campaign_id}/subsequences/{sub_id}", status_code=204)
async def delete_subsequence(campaign_id: UUID, sub_id: UUID, workspace_id: UUID = Depends(require_workspace_id),
                             _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    campaign = await _campaign(session, workspace_id, campaign_id, lock=True)
    row = await _sub(session, campaign, sub_id)
    if await session.scalar(select(SubsequenceRun.id).where(SubsequenceRun.subsequence_id == row.id).limit(1)) is not None:
        raise HTTPException(409, "It has started for some leads. Pause it instead.")
    await session.delete(row)
    await session.commit()
    return Response(status_code=204)
