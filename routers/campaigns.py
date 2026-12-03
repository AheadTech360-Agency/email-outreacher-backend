"""Campaigns for Coldbrew's own sending (the sending dashboard): their steps and window, the leads in each, and what
happened (sends, replies, bounces). services/own_sending.py does the sending and reading; this is the dashboard's API.

Anyone in the workspace can see them; creating, editing, starting and adding leads is for Management and admins.
Nothing here sends: the scheduler does, and only once OWN_SENDING_LIVE is on.
"""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, field_validator, model_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from database import get_session
from dependencies import get_current_user, get_lead_intel_repo, get_optional_writer, require_manager, require_workspace_id
from lead_intel import LeadIntelRepo
from models import (
    Email, Enrollment, InboundEvent, Lead, Persona, QueuedAddress, SenderAccount, Sequence, SequenceStep, SocialAccount, StepRun, StepVariant,
    Subsequence, User,
)  # fmt: skip
from schemas import ApiModel
from services.auth import CurrentUser
from services.generation import EmailWriter
from services.own_mail import FOLLOW_UP_STEPS, VARIABLES, MissingValue, clean_schedule, next_send_time, render, reply_subject, unknown_variables
from services.own_sending import campaign_mailboxes, coldbrew_writer, enroll, ensure_icp_campaigns, stored_follow_up

router = APIRouter(tags=["own sending"])

Status = Literal["draft", "active", "paused", "archived"]
Channel = Literal["email", "linkedin", "instagram"]
NETWORK = {"linkedin": "LinkedIn", "instagram": "Instagram"}


# ---------- Shapes ----------


class DayHoursIn(ApiModel):
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class ScheduleIn(ApiModel):
    timezone: str = Field(default="America/New_York", max_length=64)
    start: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(default="17:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[int] = Field(default=[1, 2, 3, 4, 5, 6], min_length=1, max_length=7)
    # Per weekday (1 = Monday ... 7 = Sunday), each its own window; days not listed are off (specs/002-sending-rules R2).
    # When given, it replaces start/end/days.
    hours: dict[str, DayHoursIn] | None = None


class RulesIn(ApiModel):
    """A campaign's rules (specs/002-sending-rules contracts/api.md). These defaults are a new campaign's; a campaign
    made before them keeps its own (migration 0047's server defaults: today's behaviour)."""

    stop_on_reply: bool = True
    stop_on_bounce: bool = True
    stop_on_unsubscribe: bool = True
    stop_company: bool = True
    send_priority: Literal["followups", "new_first"] = "followups"
    daily_limit: int | None = Field(default=None, ge=1, le=10000)
    min_gap_minutes: int | None = Field(default=None, ge=1, le=240)
    max_gap_minutes: int | None = Field(default=None, ge=1, le=240)
    unsubscribe_link: Literal["off", "all", "first"] = "all"
    unsubscribe_text: str = Field(default="Unsubscribe", min_length=1, max_length=60)
    include_recipient_name: bool = False

    @model_validator(mode="after")
    def _gaps(self):
        if (self.min_gap_minutes is None) != (self.max_gap_minutes is None):
            raise ValueError("Set both the shortest and the longest send delay, or neither (the workspace's).")
        if self.min_gap_minutes is not None and self.min_gap_minutes > self.max_gap_minutes:
            raise ValueError("The shortest send delay can't be longer than the longest.")
        self.unsubscribe_text = self.unsubscribe_text.strip() or "Unsubscribe"
        return self


RULE_FIELDS = list(RulesIn.model_fields)


class MailboxesIn(ApiModel):
    """Which mailboxes a campaign sends from: every connected sending mailbox with any of these tags, plus these ones.
    Both empty: every connected sending mailbox (today's behaviour)."""

    tags: list[str] = Field(default_factory=list, max_length=20)
    sender_ids: list[UUID] = Field(default_factory=list, max_length=200)

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value):
        return sorted({t.strip().lower() for t in value if t.strip()})


class CapacityOut(ApiModel):
    per_mailbox_per_day: int
    mailboxes: int
    per_day: int
    window_hours: float
    daily_limit: int | None


class VariantIn(ApiModel):
    """One version of an email step (specs/004-sequence-variants US2)."""

    letter: Literal["A", "B", "C", "D", "E"]
    subject: str = Field(default="", max_length=300)
    body: str = Field(min_length=1, max_length=20000)
    weight: int = Field(default=1, ge=1, le=100)  # percent split: the percentage; equal split: ignored
    paused: bool = False


class VariantOut(VariantIn):
    id: UUID
    sent: int = 0  # leads it was sent to


class StepIn(ApiModel):
    delay_days: int = Field(default=0, ge=0, le=90)
    # email (email campaigns), invite (a LinkedIn connection request, first step only) or message (LinkedIn, Instagram).
    action: Literal["email", "invite", "message"] = "email"
    thread_mode: Literal["new", "reply"] = "reply"
    subject: str = Field(default="", max_length=300)
    body: str = Field(min_length=1, max_length=20000)
    # A/B variants (specs/004-sequence-variants): two to five, or none (one is the same as none).
    split: Literal["equal", "percent"] = "equal"
    variants: list[VariantIn] | None = Field(default=None, max_length=5)


class CampaignIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    # Set when it's made; editing keeps it.
    channel: Channel = "email"
    schedule: ScheduleIn = ScheduleIn()
    steps: list[StepIn] = Field(min_length=1, max_length=10)
    # Omitted: a new campaign gets RulesIn's defaults and an edit keeps what's stored.
    rules: RulesIn | None = None
    mailboxes: MailboxesIn | None = None

    @field_validator("name")
    @classmethod
    def named(cls, value):
        if not value.strip():
            raise ValueError("Name the campaign")
        return value.strip()


class StatusIn(ApiModel):
    status: Status


class StepOut(ApiModel):
    id: UUID
    step_order: int
    delay_days: int
    action: str
    thread_mode: str
    subject: str
    body: str
    split: str = "equal"
    variants: list[VariantOut] = []


class Stats(ApiModel):
    leads: int = 0
    active: int = 0
    completed: int = 0
    stopped: int = 0
    sent: int = 0
    dry_runs: int = 0
    # Leads each variant was sent to, by step order then letter (only steps with variants).
    variants: dict[str, dict[str, int]] = {}
    failed: int = 0
    replies: int = 0
    bounces: int = 0
    unsubscribes: int = 0


class ListAnalytics(ApiModel):
    sent: int
    replied: int
    bounced: int
    enrolled: int
    finished: int


class CampaignOut(ApiModel):
    id: UUID
    name: str
    # The ICP this is the campaign of (one per ICP, made for every enabled ICP), or None for one made by hand.
    icp_id: UUID | None = None
    icp_name: str | None = None
    channel: str
    status: str
    schedule: dict
    steps: list[StepOut]
    stats: Stats
    rules: RulesIn
    mailboxes: MailboxesIn
    mailbox_count: int = 0  # connected mailboxes it sends from now
    capacity: CapacityOut | None = None
    attention_count: int = 0
    # All time, with the analytics definitions (specs/005-sending-analytics FR-011); `stats` stays as it was.
    analytics: ListAnalytics | None = None
    created_by: str | None = None  # the creator's name; None for an ICP campaign
    created_at: datetime
    updated_at: datetime


class EnrollIn(ApiModel):
    lead_ids: list[UUID] = Field(min_length=1, max_length=2000)


class EnrollOut(ApiModel):
    added: int
    skipped: dict[str, int]


class EnrollmentOut(ApiModel):
    id: UUID
    lead_id: UUID
    name: str
    email: str | None
    # LinkedIn and Instagram campaigns: their profile there.
    profile_url: str | None = None
    company: str
    # The mailbox (email) or the LinkedIn or Instagram account it sends from.
    sender: str | None
    status: str
    stop_reason: str | None
    next_step_order: int
    next_run_at: datetime | None
    sent: int
    last_activity_at: datetime | None
    created_at: datetime


class EnrollmentActionIn(ApiModel):
    action: Literal["pause", "resume", "stop"]


class CandidateOut(ApiModel):
    id: UUID
    name: str
    email: str
    company: str
    has_first_email: bool
    profile_url: str | None = None


class ActivityOut(ApiModel):
    id: UUID
    kind: str  # sent | dry_run | failed | skipped | reply | bounce | unsubscribe | auto_reply
    at: datetime
    campaign_id: UUID | None
    campaign: str | None
    lead_id: UUID | None
    lead_name: str
    lead_email: str
    mailbox: str | None
    subject: str
    detail: str
    variant: str | None = None  # which variant of the step (specs/004-sequence-variants)
    subsequence: str | None = None  # the subsequence it came from, by name


class SendingStatusOut(ApiModel):
    live: bool
    warmup_live: bool = False
    # LinkedIn and Instagram (OWN_SOCIAL_LIVE): off, their steps are only logged.
    social_live: bool = False
    variables: dict[str, str]
    social_variables: dict[str, str] = {}
    # A new LinkedIn or Instagram campaign's steps.
    social_steps: dict[str, list[dict]] = {}


# ---------- Helpers ----------


def _name(lead: Lead) -> str:
    return f"{lead.first_name} {lead.last_name}".strip() or (lead.email or "Unnamed")


async def _campaign(session: AsyncSession, workspace_id: UUID, campaign_id: UUID, lock: bool = False) -> Sequence:
    query = select(Sequence).where(Sequence.workspace_id == workspace_id, Sequence.id == campaign_id)
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Campaign not found")
    return row


NO_SOCIAL_VARIETY = "LinkedIn and Instagram campaigns can't have variants, spintax or subsequences."


def _variants(step: StepIn) -> list[VariantIn]:
    """A step's variants when it has two or more; none otherwise (one variant is a plain step)."""
    return list(step.variants) if step.variants and len(step.variants) >= 2 else []


def normalized_steps(steps: list[StepIn]) -> list[StepIn]:
    """What's stored: one variant becomes the step's own text; with variants, variant A's text is the step's (research R2)
    and an equal split weighs every variant 1."""
    out = []
    for step in steps:
        if step.variants and len(step.variants) == 1:
            only = step.variants[0]
            step = step.model_copy(update={"subject": only.subject, "body": only.body, "variants": None, "split": "equal"})
        elif variants := _variants(step):
            if step.split == "equal":
                variants = [v.model_copy(update={"weight": 1}) for v in variants]
            step = step.model_copy(update={"subject": variants[0].subject, "body": variants[0].body, "variants": variants})
        out.append(step)
    return out


def _check_variants(i: int, step: StepIn) -> None:
    variants = _variants(step)
    if not variants:
        return
    if [v.letter for v in variants] != list("ABCDE"[: len(variants)]):
        raise HTTPException(422, f"Email {i}'s variants must be lettered A, B, C… in order.")
    if all(v.paused for v in variants):
        raise HTTPException(422, f"Email {i} needs at least one variant that isn't paused.")
    if step.split == "percent" and (total := sum(v.weight for v in variants)) != 100:
        raise HTTPException(422, f"Email {i}: the split adds up to {total}%, not 100%.")


def _check_text(label: str, i: int, subject: str, body: str, needs_subject: bool) -> None:
    from services import spintax

    if needs_subject and not subject.strip():
        if label == "Email 1":
            raise HTTPException(422, "The first email needs a subject.")
        raise HTTPException(422, f"{label} starts a new thread, so it needs a subject." if i > 1 else f"{label} needs a subject.")
    if "followUp" in subject or ("followUp" in body and i not in FOLLOW_UP_STEPS):
        raise HTTPException(422, f"{{{{followUp}}}} goes in the body of emails 2 to 5 only (Coldbrew has a follow-up prompt for each). Email {i} can't use it.")
    if bad := unknown_variables(subject + body):
        raise HTTPException(422, f"{label} uses {', '.join('{{' + b + '}}' for b in bad)}, which isn't a variable. Use one of: "
                                 + ", ".join("{{" + v + "}}" for v in VARIABLES) + ".")  # fmt: skip
    for text in (subject, body):
        if error := spintax.check(text):
            raise HTTPException(422, f"{label}: {error}")


def _check_steps(steps: list[StepIn], channel: str = "email") -> None:
    if channel != "email":
        from services import spintax

        if any(_variants(s) for s in steps) or any(spintax.check(s.body) is None and spintax.versions(s.body) > 1 for s in steps):
            raise HTTPException(422, NO_SOCIAL_VARIETY)
        return _check_social_steps(steps, channel)
    for i, step in enumerate(steps, 1):
        if step.action != "email":
            raise HTTPException(422, "An email campaign's steps are emails.")
        _check_variants(i, step)
        needs_subject = i == 1 or step.thread_mode == "new"
        if variants := _variants(step):
            for v in variants:
                _check_text(f"Email {i}, variant {v.letter}", i, v.subject, v.body, needs_subject)
        else:
            _check_text(f"Email {i}", i, step.subject, step.body, needs_subject)
    return None


LINKEDIN_NOTE_MAX = 300  # LinkedIn's longest connection note (200 on free accounts)


def _check_social_steps(steps: list[StepIn], channel: str) -> None:
    """LinkedIn: a connection request can only be the first step, then messages. Instagram: messages only. No
    subjects, and only the variables a direct message can use."""
    from services.own_mail import SOCIAL_VARIABLES

    name = NETWORK[channel]
    for i, step in enumerate(steps, 1):
        if step.action == "email":
            raise HTTPException(422, f"A {name} campaign's steps are {'connection requests and ' if channel == 'linkedin' else ''}messages, not emails.")
        if step.action == "invite" and (channel != "linkedin" or i != 1):
            raise HTTPException(422, "A connection request is LinkedIn only, and only as the first step." if channel == "linkedin" else "Instagram has no connection requests: its steps are messages.")
        if bad := unknown_variables(step.body, SOCIAL_VARIABLES):
            raise HTTPException(422, f"Step {i} uses {', '.join('{{' + b + '}}' for b in bad)}, which a {name} step can't use. Use one of: "
                                     + ", ".join("{{" + v + "}}" for v in SOCIAL_VARIABLES) + ".")  # fmt: skip
        if step.action == "invite" and "aiMessage" not in step.body and len(step.body.strip()) > LINKEDIN_NOTE_MAX:
            raise HTTPException(422, f"A connection note can be at most {LINKEDIN_NOTE_MAX} characters (LinkedIn cuts it off).")


def _step_fields(i: int, s: StepIn, channel: str) -> dict:
    if channel == "email":
        return {"delay_days": 0 if i == 1 else s.delay_days, "action": "email", "thread_mode": "new" if i == 1 else s.thread_mode,
                "subject": s.subject.strip(), "body": s.body}  # fmt: skip
    return {"delay_days": 0 if i == 1 else s.delay_days, "action": s.action, "thread_mode": "reply", "subject": "", "body": s.body}


def _schedule(body: ScheduleIn) -> dict:
    """The stored schedule. Per-weekday hours are kept with the old start/end/days beside them, so anything that reads the
    old shape still works (services/own_rules.normalize_schedule reads either)."""
    from services.own_rules import legacy_fields, normalize_schedule

    try:
        if body.hours is not None:
            normalized = normalize_schedule({"timezone": body.timezone, "hours": {k: v.model_dump() for k, v in body.hours.items()}})
            return {"timezone": normalized["timezone"], **legacy_fields(normalized), "hours": normalized["hours"]}
        return clean_schedule(body.model_dump(exclude={"hours"}))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc) if isinstance(exc, ValueError) else "That timezone isn't recognised.") from exc


def _apply_rules(row: Sequence, rules: "RulesIn | None", mailboxes: "MailboxesIn | None", new: bool) -> None:
    if rules is None and new:
        rules = RulesIn()
    if rules is not None:
        for name in RULE_FIELDS:
            setattr(row, name, getattr(rules, name))
    if mailboxes is not None:
        row.sender_tags, row.sender_ids = list(mailboxes.tags), list(mailboxes.sender_ids)


def _rules_of(row: Sequence) -> RulesIn:
    return RulesIn.model_construct(**{name: getattr(row, name) for name in RULE_FIELDS})


async def _stats(session: AsyncSession, ids: list[UUID]) -> dict[UUID, Stats]:
    out = {i: Stats() for i in ids}
    if not ids:
        return out
    rows = await session.execute(
        select(Enrollment.sequence_id, func.count(),
               func.count().filter(Enrollment.status == "active"), func.count().filter(Enrollment.status == "completed"),
               func.count().filter(Enrollment.status == "stopped"))
        .where(Enrollment.sequence_id.in_(ids)).group_by(Enrollment.sequence_id)
    )  # fmt: skip
    for sid, leads, active, completed, stopped in rows:
        out[sid].leads, out[sid].active, out[sid].completed, out[sid].stopped = leads, active, completed, stopped
    runs = await session.execute(
        select(Enrollment.sequence_id, StepRun.status, func.count()).join(Enrollment, Enrollment.id == StepRun.enrollment_id)
        .where(Enrollment.sequence_id.in_(ids)).group_by(Enrollment.sequence_id, StepRun.status)
    )  # fmt: skip
    for sid, status, n in runs:
        if status == "sent":
            out[sid].sent = n
        elif status == "dry_run":
            out[sid].dry_runs = n
        elif status == "failed":
            out[sid].failed = n
    events = await session.execute(
        select(Enrollment.sequence_id, InboundEvent.type, func.count(func.distinct(InboundEvent.lead_id)))
        .join(Enrollment, Enrollment.id == InboundEvent.enrollment_id)
        .where(Enrollment.sequence_id.in_(ids)).group_by(Enrollment.sequence_id, InboundEvent.type)
    )  # fmt: skip
    for sid, kind, n in events:
        if kind == "reply":
            out[sid].replies = n
        elif kind == "bounce":
            out[sid].bounces = n
        elif kind == "unsubscribe":
            out[sid].unsubscribes = n
    return out


async def _social_names(session: AsyncSession, ids: set) -> dict[UUID, str]:
    """A LinkedIn or Instagram account as the dashboard shows it: its name, or @username."""
    if not ids:
        return {}
    rows = await session.execute(select(SocialAccount.id, SocialAccount.name, SocialAccount.username).where(SocialAccount.id.in_(ids)))
    return {i: name or (f"@{username}" if username else "Social account") for i, name, username in rows}


async def _icp_names(lead_intel: LeadIntelRepo) -> dict[UUID, str]:
    return {i["id"]: i["name"] for i in await lead_intel.icp_names()}


async def _variants_of(session: AsyncSession, step_ids: list[UUID]) -> tuple[dict[UUID, list[StepVariant]], dict[UUID, int]]:
    """Each step's variants (A first) and how many leads each was sent to."""
    if not step_ids:
        return {}, {}
    by_step: dict[UUID, list[StepVariant]] = {}
    for v in await session.scalars(select(StepVariant).where(StepVariant.step_id.in_(step_ids)).order_by(StepVariant.letter)):
        by_step.setdefault(v.step_id, []).append(v)
    ids = [v.id for vs in by_step.values() for v in vs]
    sent = dict((await session.execute(
        select(StepRun.variant_id, func.count(func.distinct(StepRun.enrollment_id)))
        .where(StepRun.variant_id.in_(ids), StepRun.status == "sent").group_by(StepRun.variant_id)
    )).all()) if ids else {}  # fmt: skip
    return by_step, sent


def _variant_out(v: StepVariant, sent: dict[UUID, int]) -> VariantOut:
    return VariantOut(id=v.id, letter=v.letter, subject=v.subject, body=v.body, weight=v.weight, paused=v.paused, sent=sent.get(v.id, 0))


async def _save_variants(session: AsyncSession, step: SequenceStep, order: int, s: StepIn) -> None:
    """Store a step's variants by letter (A mirrored into the step already). A variant already sent can't be removed:
    pause it instead (FR-010)."""
    existing = {v.letter: v for v in await session.scalars(select(StepVariant).where(StepVariant.step_id == step.id))}
    wanted = {v.letter: v for v in (s.variants or [])} if s.variants and len(s.variants) >= 2 else {}
    gone = [v for letter, v in existing.items() if letter not in wanted]
    if gone:
        used = set(await session.scalars(select(StepRun.variant_id).where(StepRun.variant_id.in_([v.id for v in gone]), StepRun.status == "sent")))
        for v in gone:
            if v.id in used:
                raise HTTPException(409, f"Email {order}, variant {v.letter} was already sent to some leads. Pause it instead of removing it.")
            await session.delete(v)
    for letter, v in wanted.items():
        row = existing.get(letter)
        if row is None:
            session.add(StepVariant(step_id=step.id, letter=letter, subject=v.subject.strip(), body=v.body, weight=v.weight, paused=v.paused))
        else:
            row.subject, row.body, row.weight, row.paused = v.subject.strip(), v.body, v.weight, v.paused
    step.split = s.split if wanted else "equal"


async def _out(session: AsyncSession, rows: list[Sequence], icp_names: dict[UUID, str] | None = None) -> list[CampaignOut]:
    icp_names = icp_names or {}
    ids = [r.id for r in rows]
    stats = await _stats(session, ids)
    steps: dict[UUID, list[SequenceStep]] = {i: [] for i in ids}
    for s in (await session.scalars(select(SequenceStep).where(SequenceStep.sequence_id.in_(ids)).order_by(SequenceStep.step_order))) if ids else []:
        steps[s.sequence_id].append(s)
    variants, variant_sent = await _variants_of(session, [s.id for group in steps.values() for s in group])
    for r in rows:
        stats[r.id].variants = {str(s.step_order): {v.letter: variant_sent.get(v.id, 0) for v in variants.get(s.id, [])}
                                for s in steps[r.id] if variants.get(s.id)}  # fmt: skip
    from services import own_settings
    from services.own_rules import capacity, normalize_schedule
    from services.own_sending import campaign_mailboxes

    extra: dict[UUID, dict] = {}
    for r in rows:
        boxes = await campaign_mailboxes(session, r) if r.channel == "email" else []
        cap = None
        if r.channel == "email":
            ws = await own_settings.load(session, r.workspace_id)
            lo, hi = (r.min_gap_minutes, r.max_gap_minutes) if r.min_gap_minutes else (ws.min_gap_minutes, ws.max_gap_minutes)
            try:
                hours = normalize_schedule(r.schedule)["hours"]
            except ValueError:
                hours = {}
            c = capacity(hours, lo, hi, [b.daily_limit for b in boxes])
            cap = CapacityOut(per_mailbox_per_day=c["perMailboxPerDay"], mailboxes=c["mailboxes"], per_day=c["perDay"],
                              window_hours=c["windowHours"], daily_limit=r.daily_limit)  # fmt: skip
        from services.attention import campaign_attention

        attention = len(await campaign_attention(session, r, datetime.now(UTC))) if r.channel == "email" else 0
        extra[r.id] = {"rules": _rules_of(r), "mailboxes": MailboxesIn.model_construct(tags=list(r.sender_tags or []), sender_ids=list(r.sender_ids or [])),
                       "mailbox_count": len(boxes), "capacity": cap, "attention_count": attention}  # fmt: skip
    from services.analytics import campaign_totals

    numbers: dict[UUID, dict] = {}
    for ws in {r.workspace_id for r in rows}:
        numbers |= await campaign_totals(session, ws, [r.id for r in rows if r.workspace_id == ws])
    makers = [r.created_by for r in rows if r.created_by]
    names = dict((await session.execute(select(User.id, User.name).where(User.id.in_(makers)))).all()) if makers else {}
    for r in rows:
        extra[r.id] |= {"analytics": ListAnalytics(**numbers[r.id]) if r.id in numbers else None, "created_by": names.get(r.created_by)}
    return [
        CampaignOut(id=r.id, name=r.name, icp_id=r.lead_intel_icp_id, icp_name=icp_names.get(r.lead_intel_icp_id), channel=r.channel, status=r.status, schedule=r.schedule, stats=stats[r.id], created_at=r.created_at, updated_at=r.updated_at,
                    **extra[r.id],
                    steps=[StepOut(id=s.id, step_order=s.step_order, delay_days=s.delay_days, action=s.action, thread_mode=s.thread_mode, subject=s.subject, body=s.body,
                                   split=s.split, variants=[_variant_out(v, variant_sent) for v in variants.get(s.id, [])])
                           for s in steps[r.id]])  # fmt: skip
        for r in rows
    ]


# ---------- Campaigns ----------


@router.get("/own-sending/status", response_model=SendingStatusOut)
async def sending_status():
    """Whether the scheduler really sends (OWN_SENDING_LIVE, OWN_SOCIAL_LIVE), and the variables a step can use."""
    from services.own_mail import SOCIAL_VARIABLES
    from services.own_social import DEFAULT_STEPS

    s = get_settings()
    return SendingStatusOut(live=s.own_sending_live, warmup_live=s.own_warmup_live, social_live=s.own_social_live, variables=VARIABLES,
                            social_variables=SOCIAL_VARIABLES, social_steps=DEFAULT_STEPS)  # fmt: skip


@router.get("/campaigns", response_model=list[CampaignOut])
async def list_campaigns(workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session),
                         lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo)):  # fmt: skip
    """The workspace's campaigns: one for every enabled ICP (any missing is made now, as a draft), then the ones made
    by hand. ICP campaigns come first, in the ICPs' order."""
    icps = await lead_intel.icp_names()
    await ensure_icp_campaigns(session, workspace_id, icps)
    order = {i["id"]: n for n, i in enumerate(icps)}
    rows = list(await session.scalars(select(Sequence).where(Sequence.workspace_id == workspace_id).order_by(Sequence.created_at.desc())))
    rows.sort(key=lambda r: (r.lead_intel_icp_id is None, order.get(r.lead_intel_icp_id, len(order))))
    return await _out(session, rows, {i["id"]: i["name"] for i in icps})


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
async def get_campaign(campaign_id: UUID, workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session),
                       lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo)):  # fmt: skip
    return (await _out(session, [await _campaign(session, workspace_id, campaign_id)], await _icp_names(lead_intel)))[0]


@router.get("/campaigns/{campaign_id}/attention")
async def campaign_attention_list(campaign_id: UUID, workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):
    """What's stopping the campaign from sending (specs/002-sending-rules US7): worked out now, so fixed problems are gone."""
    from services.attention import campaign_attention

    row = await _campaign(session, workspace_id, campaign_id)
    items = await campaign_attention(session, row, datetime.now(UTC)) if row.channel == "email" else []
    return {"items": items, "count": len(items)}


def _changes_beyond_name(row: Sequence, body: CampaignIn, current: list[SequenceStep],
                         variants: dict[UUID, list[StepVariant]] | None = None) -> bool:  # fmt: skip
    """Whether an edit changes anything but the name: what an active campaign refuses (FR-031). Variants count too,
    except pausing or resuming one, which works while it runs (specs/004-sequence-variants FR-010)."""
    from services.own_rules import normalize_schedule

    want = [tuple(_step_fields(i, s, row.channel).values()) for i, s in enumerate(body.steps, 1)]
    have = [(s.delay_days, s.action, s.thread_mode, s.subject, s.body) for s in current]
    if want != have:
        return True
    variants = variants or {}
    want_v = [(s.split if s.variants else "equal", [(v.letter, v.subject.strip(), v.body, v.weight) for v in (s.variants or [])]) for s in body.steps]
    have_v = [(s.split if variants.get(s.id) else "equal", [(v.letter, v.subject, v.body, v.weight) for v in variants.get(s.id, [])]) for s in current]
    if want_v != have_v:
        return True
    try:
        if normalize_schedule(_schedule(body.schedule)) != normalize_schedule(row.schedule):
            return True
    except ValueError:
        return True
    if body.rules is not None and body.rules.model_dump() != _rules_of(row).model_dump():
        return True
    if body.mailboxes is not None and (sorted(body.mailboxes.tags), sorted(map(str, body.mailboxes.sender_ids))) != (
        sorted(row.sender_tags or []), sorted(map(str, row.sender_ids or []))
    ):
        return True
    return False


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
async def add_campaign(body: CampaignIn, workspace_id: UUID = Depends(require_workspace_id),
                       user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    """A new campaign starts as a draft: nothing is sent from it until it's started."""
    _check_steps(body.steps, body.channel)
    body = body.model_copy(update={"steps": normalized_steps(body.steps)})
    row = Sequence(workspace_id=workspace_id, name=body.name, channel=body.channel, status="draft", schedule=_schedule(body.schedule), created_by=user.id)
    _apply_rules(row, body.rules, body.mailboxes, new=True)
    session.add(row)
    await session.flush()
    for i, s in enumerate(body.steps, 1):
        step = SequenceStep(sequence_id=row.id, step_order=i, **_step_fields(i, s, body.channel))
        session.add(step)
        await session.flush()
        await _save_variants(session, step, i, s)
    await session.commit()
    await session.refresh(row)
    return (await _out(session, [row]))[0]


@router.put("/campaigns/{campaign_id}", response_model=CampaignOut)
async def edit_campaign(campaign_id: UUID, body: CampaignIn, workspace_id: UUID = Depends(require_workspace_id),
                        _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session),
                        lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo)):  # fmt: skip
    """Name, window and steps. Steps already sent stay as they went; leads part-way through carry on with the new text
    from their next step. A step can't be removed once a lead has received it."""
    row = await _campaign(session, workspace_id, campaign_id, lock=True)
    if body.channel != row.channel:
        raise HTTPException(409, "A campaign's channel can't change. Make a new campaign for another channel.")
    _check_steps(body.steps, row.channel)
    body = body.model_copy(update={"steps": normalized_steps(body.steps)})
    current = list(await session.scalars(select(SequenceStep).where(SequenceStep.sequence_id == row.id).order_by(SequenceStep.step_order)))
    variants, _ = await _variants_of(session, [s.id for s in current])
    if row.status == "active" and _changes_beyond_name(row, body, current, variants):
        # Half-edited campaigns never send: pause first. Renaming and adding leads still work (specs/002-sending-rules FR-031).
        raise HTTPException(409, "Pause it to edit steps, settings or mailboxes. You can still add leads and rename it while it runs.")
    used = set(await session.scalars(select(StepRun.step_id).where(StepRun.step_id.in_([s.id for s in current]), StepRun.status == "sent"))) if current else set()
    if any(s.id in used for s in current[len(body.steps):]):
        raise HTTPException(409, "A removed step was already sent to some leads. Keep it, or start a new campaign.")
    row.name, row.schedule = body.name, _schedule(body.schedule)
    _apply_rules(row, body.rules, body.mailboxes, new=False)
    for s in current[len(body.steps):]:
        await session.delete(s)
    for i, s in enumerate(body.steps, 1):
        fields = _step_fields(i, s, row.channel)
        if i <= len(current):
            step = current[i - 1]
            for k, v in fields.items():
                setattr(step, k, v)
        else:
            step = SequenceStep(sequence_id=row.id, step_order=i, **fields)
            session.add(step)
            await session.flush()
        await _save_variants(session, step, i, s)
    await session.commit()
    await session.refresh(row)
    return (await _out(session, [row], await _icp_names(lead_intel)))[0]


class VariantPauseIn(ApiModel):
    paused: bool


@router.patch("/campaigns/{campaign_id}/steps/{order}/variants/{letter}", response_model=list[VariantOut])
async def pause_variant(campaign_id: UUID, order: int, letter: Literal["A", "B", "C", "D", "E"], body: VariantPauseIn,
                        workspace_id: UUID = Depends(require_workspace_id), _user: CurrentUser = Depends(require_manager),
                        session: AsyncSession = Depends(get_session)):  # fmt: skip
    """Pause or resume one variant of a step: a paused one gets no new leads. Allowed while the campaign runs
    (specs/004-sequence-variants FR-010); leads already given it keep it."""
    row = await _campaign(session, workspace_id, campaign_id, lock=True)
    step = await session.scalar(select(SequenceStep).where(SequenceStep.sequence_id == row.id, SequenceStep.step_order == order))
    if step is None:
        raise HTTPException(404, "Step not found")
    variants, sent = await _variants_of(session, [step.id])
    rows = variants.get(step.id, [])
    target = next((v for v in rows if v.letter == letter), None)
    if target is None:
        raise HTTPException(404, f"Email {order} has no variant {letter}.")
    if body.paused and all(v.paused or v.id == target.id for v in rows):
        raise HTTPException(422, f"Email {order} needs at least one variant that isn't paused.")
    target.paused = body.paused
    await session.commit()
    return [_variant_out(v, sent) for v in rows]


class SpintaxIn(ApiModel):
    text: str = Field(max_length=20000)
    seed: int | None = None


@router.post("/campaigns/spintax")
async def check_spintax(body: SpintaxIn, _user: CurrentUser = Depends(get_current_user)) -> dict:
    """For the editor (FR-002, FR-003): whether the text's spintax is right, how many versions it makes (at most
    10,000) and one of them, with {{variables}} left as they are."""
    import random

    from services import spintax

    if error := spintax.check(body.text):
        return {"valid": False, "error": error, "versions": 0, "sample": ""}
    return {"valid": True, "error": None, "versions": spintax.versions(body.text),
            "sample": spintax.spin(body.text, random.Random(body.seed) if body.seed is not None else None)}  # fmt: skip


@router.patch("/campaigns/{campaign_id}/status", response_model=CampaignOut)
async def set_status(campaign_id: UUID, body: StatusIn, workspace_id: UUID = Depends(require_workspace_id),
                     _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session),
                     lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo)):  # fmt: skip
    """Start (active), pause, or archive. Starting needs a connected mailbox; each lead's next email is timed again
    inside the window."""
    row = await _campaign(session, workspace_id, campaign_id, lock=True)
    if body.status == "active":
        if row.channel != "email":
            if not await session.scalar(select(SocialAccount.id).where(SocialAccount.workspace_id == workspace_id, SocialAccount.provider == row.channel,
                                                                       SocialAccount.status == "ok").limit(1)):  # fmt: skip
                raise HTTPException(409, f"No connected {NETWORK[row.channel]} account yet. Connect one under Social accounts first.")
        elif not await session.scalar(select(SenderAccount.id).where(SenderAccount.workspace_id == workspace_id, SenderAccount.status == "ok", SenderAccount.pool == "sending").limit(1)):
            raise HTTPException(409, "No connected sending mailbox yet. Add one under Sending accounts and test it first.")
        elif (row.sender_tags or row.sender_ids) and not await campaign_mailboxes(session, row):
            raise HTTPException(409, "No connected mailbox in this campaign. Add one or change its mailboxes first.")
        now = datetime.now(UTC)
        for e in await session.scalars(select(Enrollment).where(Enrollment.sequence_id == row.id, Enrollment.status == "active")):
            if e.next_run_at is None or e.next_run_at < now:
                e.next_run_at = next_send_time(row.schedule, now)
        # Started again by a person: the bounces in a row count starts over (specs/010-coldbrew-own-sending US4).
        row.bounce_streak, row.pause_reason = 0, None
    row.status = body.status
    await session.commit()
    await session.refresh(row)
    return (await _out(session, [row], await _icp_names(lead_intel)))[0]


@router.delete("/campaigns/{campaign_id}", status_code=204)
async def delete_campaign(campaign_id: UUID, workspace_id: UUID = Depends(require_workspace_id),
                          _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    """Only one that has sent nothing: its leads are freed to be added elsewhere. Archive a campaign that has sent."""
    row = await _campaign(session, workspace_id, campaign_id, lock=True)
    if row.lead_intel_icp_id is not None:
        raise HTTPException(409, "Every ICP keeps its campaign, so it can't be deleted. Archive it to stop it for good.")
    sent = await session.scalar(select(StepRun.id).join(Enrollment, Enrollment.id == StepRun.enrollment_id)
                                .where(Enrollment.sequence_id == row.id, StepRun.status == "sent").limit(1))  # fmt: skip
    if sent is not None:
        raise HTTPException(409, "It has sent emails, so it's kept for its history. Archive it instead.")
    await _release(session, row.id, None)
    await session.delete(row)
    await session.commit()


async def _release(session: AsyncSession, campaign_id: UUID, lead_ids: list[UUID] | None) -> None:
    """Give back the address claims of leads who were never sent anything, so they can be queued again."""
    query = select(Enrollment).where(Enrollment.sequence_id == campaign_id)
    if lead_ids is not None:
        query = query.where(Enrollment.lead_id.in_(lead_ids))
    for e in await session.scalars(query):
        if await session.scalar(select(StepRun.id).where(StepRun.enrollment_id == e.id, StepRun.status == "sent").limit(1)) is None:
            lead = await session.get(Lead, e.lead_id)
            if lead and lead.email:
                await session.execute(delete(QueuedAddress).where(QueuedAddress.email == lead.email.strip().lower(),
                                                                  QueuedAddress.campaign_id == f"own:{campaign_id}"))  # fmt: skip
            if e.email_id:
                email = await session.get(Email, e.email_id)
                if email is not None and email.status == "queued" and email.sent_at is None:
                    email.status, email.queued_at = "approved", None


# ---------- Leads in a campaign ----------


@router.get("/campaigns/{campaign_id}/candidates", response_model=list[CandidateOut])
async def candidates(campaign_id: UUID, q: str = Query(default="", max_length=200), approved_only: bool = Query(default=True, alias="approvedOnly"),
                     icp_only: bool = Query(default=True, alias="icpOnly"),
                     workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):  # fmt: skip
    """Leads that could be added: an email address, not in a running campaign, never queued. With approvedOnly, only
    those with an approved Coldbrew first email (what step 1's {{email1Body}} sends). With icpOnly, an ICP's campaign
    offers that ICP's leads."""
    campaign = await _campaign(session, workspace_id, campaign_id)
    if campaign.channel != "email":
        return await _social_candidates(session, workspace_id, campaign, q, icp_only)
    running = select(Enrollment.lead_id).where(Enrollment.status.in_(("active", "paused")),
                                               Enrollment.sequence_id.in_(select(Sequence.id).where(Sequence.channel == "email")))  # fmt: skip
    approved = select(Email.lead_id).where(Email.step == 1, Email.status == "approved")
    query = select(Lead).where(Lead.workspace_id == workspace_id, Lead.email.is_not(None), Lead.email != "",
                               Lead.id.not_in(running), func.lower(Lead.email).not_in(select(QueuedAddress.email)))  # fmt: skip
    if approved_only:
        query = query.where(Lead.id.in_(approved))
    if icp_only and campaign.lead_intel_icp_id is not None:
        query = query.where(Lead.lead_intel_icp_id == campaign.lead_intel_icp_id)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(func.concat(Lead.first_name, " ", Lead.last_name).ilike(like), Lead.email.ilike(like), Lead.company.ilike(like)))
    leads = list(await session.scalars(query.order_by(Lead.created_at.desc()).limit(500)))
    with_email = set(await session.scalars(approved.where(Email.lead_id.in_([lead.id for lead in leads])))) if leads else set()
    return [CandidateOut(id=lead.id, name=_name(lead), email=lead.email, company=lead.company, has_first_email=lead.id in with_email) for lead in leads]


async def _social_candidates(session: AsyncSession, workspace_id: UUID, campaign: Sequence, q: str, icp_only: bool) -> list[CandidateOut]:
    """Leads with a profile on the campaign's network, not in a running campaign on it and never messaged there."""
    from services.own_social import profile_url
    from services.unipile import profile_identifier

    column = Lead.linkedin_url if campaign.channel == "linkedin" else Lead.instagram_url
    same = select(Sequence.id).where(Sequence.workspace_id == workspace_id, Sequence.channel == campaign.channel)
    taken = select(Enrollment.lead_id).where(Enrollment.sequence_id.in_(same), or_(Enrollment.status.in_(("active", "paused")),
                                             Enrollment.id.in_(select(StepRun.enrollment_id).where(StepRun.status == "sent"))))  # fmt: skip
    query = select(Lead).where(Lead.workspace_id == workspace_id, column.is_not(None), column != "", Lead.id.not_in(taken))
    if icp_only and campaign.lead_intel_icp_id is not None:
        query = query.where(Lead.lead_intel_icp_id == campaign.lead_intel_icp_id)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(func.concat(Lead.first_name, " ", Lead.last_name).ilike(like), Lead.email.ilike(like), Lead.company.ilike(like), column.ilike(like)))
    leads = [lead for lead in await session.scalars(query.order_by(Lead.created_at.desc()).limit(500))
             if profile_identifier(campaign.channel, profile_url(lead, campaign.channel))]  # fmt: skip
    return [CandidateOut(id=lead.id, name=_name(lead), email=lead.email or "", company=lead.company, has_first_email=False,
                         profile_url=profile_url(lead, campaign.channel)) for lead in leads]  # fmt: skip


@router.post("/campaigns/{campaign_id}/enrollments", response_model=EnrollOut)
async def add_leads(campaign_id: UUID, body: EnrollIn, workspace_id: UUID = Depends(require_workspace_id),
                    _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    from services.own_social import enroll_social

    row = await _campaign(session, workspace_id, campaign_id, lock=True)
    if row.status == "archived":
        raise HTTPException(409, "This campaign is archived.")
    put_in = enroll if row.channel == "email" else enroll_social
    outcome = await put_in(session, workspace_id, row, list(dict.fromkeys(body.lead_ids)))
    return EnrollOut(added=outcome.added, skipped=outcome.skipped)


@router.get("/campaigns/{campaign_id}/enrollments", response_model=list[EnrollmentOut])
async def list_enrollments(campaign_id: UUID, status: str = Query(default="", pattern="^(|active|paused|completed|stopped)$"),
                           workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):  # fmt: skip
    campaign = await _campaign(session, workspace_id, campaign_id)
    query = select(Enrollment, Lead).join(Lead, Lead.id == Enrollment.lead_id).where(Enrollment.sequence_id == campaign_id)
    if status:
        query = query.where(Enrollment.status == status)
    rows = (await session.execute(query.order_by(Enrollment.created_at.desc()).limit(2000))).all()
    ids = [e.id for e, _ in rows]
    sent = dict((await session.execute(select(StepRun.enrollment_id, func.count()).where(StepRun.enrollment_id.in_(ids), StepRun.status == "sent")
                                       .group_by(StepRun.enrollment_id))).all()) if ids else {}  # fmt: skip
    last_run = dict((await session.execute(select(StepRun.enrollment_id, func.max(StepRun.ran_at)).where(StepRun.enrollment_id.in_(ids))
                                           .group_by(StepRun.enrollment_id))).all()) if ids else {}  # fmt: skip
    last_in = dict((await session.execute(select(InboundEvent.enrollment_id, func.max(InboundEvent.received_at)).where(InboundEvent.enrollment_id.in_(ids))
                                          .group_by(InboundEvent.enrollment_id))).all()) if ids else {}  # fmt: skip
    senders = dict((await session.execute(select(SenderAccount.id, SenderAccount.from_email).where(
        SenderAccount.id.in_({e.sender_account_id for e, _ in rows if e.sender_account_id})))).all()) if rows else {}  # fmt: skip
    socials = await _social_names(session, {e.social_account_id for e, _ in rows if e.social_account_id})
    social = campaign.channel != "email"
    return [
        EnrollmentOut(id=e.id, lead_id=lead.id, name=_name(lead), email=lead.email, company=lead.company,
                      profile_url=(lead.linkedin_url if campaign.channel == "linkedin" else lead.instagram_url) if social else None,
                      sender=socials.get(e.social_account_id) if social else senders.get(e.sender_account_id),
                      status=e.status, stop_reason=e.stop_reason, next_step_order=e.next_step_order, next_run_at=e.next_run_at,
                      sent=int(sent.get(e.id, 0)), last_activity_at=max(filter(None, (last_run.get(e.id), last_in.get(e.id))), default=None),
                      created_at=e.created_at)  # fmt: skip
        for e, lead in rows
    ]


@router.patch("/enrollments/{enrollment_id}", response_model=EnrollmentOut)
async def act_on_enrollment(enrollment_id: UUID, body: EnrollmentActionIn, workspace_id: UUID = Depends(require_workspace_id),
                            _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)):  # fmt: skip
    """Pause, resume or stop one lead. A lead stopped before anything was sent to them is freed to be queued again."""
    e = await session.scalar(select(Enrollment).where(Enrollment.workspace_id == workspace_id, Enrollment.id == enrollment_id).with_for_update())
    if e is None:
        raise HTTPException(404, "Lead not found in a campaign")
    if e.status in ("completed", "stopped"):
        raise HTTPException(409, "This lead's campaign has ended.")
    sequence = await session.get(Sequence, e.sequence_id)
    if body.action == "pause":
        e.status, e.next_run_at = "paused", None
    elif body.action == "resume":
        e.status, e.next_run_at = "active", next_send_time(sequence.schedule, datetime.now(UTC))
    else:
        e.status, e.stop_reason, e.next_run_at = "stopped", "manual", None
        await _release(session, e.sequence_id, [e.lead_id])
    await session.commit()
    rows = await list_enrollments(e.sequence_id, "", workspace_id, session)
    return next(r for r in rows if r.id == e.id)


class PreviewEmail(ApiModel):
    step_order: int
    delay_days: int
    thread_mode: str
    subject: str
    body: str
    state: Literal["ready", "to_write", "problem"]
    note: str | None = None


class PreviewOut(ApiModel):
    lead_name: str
    lead_email: str | None
    sender: str | None
    emails: list[PreviewEmail]


@router.post("/enrollments/{enrollment_id}/preview", response_model=PreviewOut)
async def preview(
    enrollment_id: UUID,
    write: bool = Query(default=False),
    workspace_id: UUID = Depends(require_workspace_id),
    _user: CurrentUser = Depends(require_manager),
    session: AsyncSession = Depends(get_session),
    lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo),
    writer: EmailWriter | None = Depends(get_optional_writer),
):
    """Every email of the campaign as this lead would get it: variables filled, the signature under it, follow-ups
    threaded as "Re:". A {{followUp}} already written is shown as written; with write=true, Coldbrew writes the missing
    ones now (Claude, logged to Usage) and they're kept, so the same text goes out later. Nothing is sent."""
    e = await session.scalar(select(Enrollment).where(Enrollment.workspace_id == workspace_id, Enrollment.id == enrollment_id))
    if e is None:
        raise HTTPException(404, "Lead not found in a campaign")
    sequence = await session.get(Sequence, e.sequence_id)
    if sequence.channel != "email":
        return await _social_preview(session, e, sequence, write, writer, lead_intel)
    lead = await session.get(Lead, e.lead_id)
    account = await session.get(SenderAccount, e.sender_account_id) if e.sender_account_id else None
    persona = await session.get(Persona, account.persona_id) if account and account.persona_id else None
    steps = list(await session.scalars(select(SequenceStep).where(SequenceStep.sequence_id == e.sequence_id).order_by(SequenceStep.step_order)))
    first = await session.get(Email, e.email_id) if e.email_id else None
    values = {
        "firstName": lead.first_name, "lastName": lead.last_name, "company": lead.company, "title": lead.title,
        "email1Subject": first.subject if first else "", "email1Body": (first.edited_body or first.body) if first else "",
        "senderName": (account.from_name if account else "") or (persona.name if persona else ""), "signature": persona.signature if persona else "",
    }  # fmt: skip
    if write and writer is None:
        raise HTTPException(503, "ANTHROPIC_API_KEY isn't set, so Coldbrew can't write follow-ups.")
    write_one = coldbrew_writer(writer, lead_intel) if write and writer else None
    out: list[PreviewEmail] = []
    first_subject = ""
    earlier: dict[int, str] = {}
    for step in steps:
        state, note = "ready", None
        if "followUp" in step.body:
            done = await stored_follow_up(session, lead.id, step.step_order)
            if done is not None:
                values["followUp"] = done.edited_body or done.body
            elif first is None:
                state, note = "problem", "This lead has no Coldbrew first email, which a follow-up is written from."
            elif write_one is not None:
                text, why = await write_one(session, lead, first, step.step_order, earlier)
                values["followUp"], state, note = (text or ""), ("ready" if text else "problem"), why
            else:
                values["followUp"] = ""
                state, note = "to_write", "Coldbrew writes this follow-up for the lead when it's due. Write it now to read it first."
        try:
            from services import spintax  # one version, as a lead would get it (specs/004-sequence-variants FR-003)

            body = render(spintax.spin(step.body), values) if state != "to_write" else step.body
            subject = render(spintax.spin(step.subject), values) if (step.step_order == 1 or step.thread_mode == "new") else reply_subject(first_subject)
        except MissingValue as missing:
            state, note = "problem", f"{{{{{missing.name}}}}} is empty for this lead. Add a fallback, like {{{{{missing.name}|...}}}}."
            body, subject = step.body, step.subject
        if step.step_order == 1 or step.thread_mode == "new":
            first_subject = subject
        if state == "ready":
            earlier[step.step_order] = body
            if values["signature"].strip():
                body = f"{body.rstrip()}\n\n{values['signature'].strip()}"
        out.append(PreviewEmail(step_order=step.step_order, delay_days=step.delay_days, thread_mode=step.thread_mode,
                                subject=subject, body=body, state=state, note=note))  # fmt: skip
    return PreviewOut(lead_name=_name(lead), lead_email=lead.email, sender=account.from_email if account else None, emails=out)


async def _social_preview(session: AsyncSession, e: Enrollment, sequence: Sequence, write: bool, writer: EmailWriter | None,
                          lead_intel: LeadIntelRepo) -> PreviewOut:  # fmt: skip
    """Every LinkedIn or Instagram step as this lead would get it. An {{aiMessage}} already written is shown; with
    write=true Coldbrew writes the missing ones now (Claude, logged to Usage) and keeps them, so the same text goes
    out. Nothing is sent."""
    from services.own_social import ai_message, social_writer, step_values, written_text

    lead = await session.get(Lead, e.lead_id)
    account = await session.get(SocialAccount, e.social_account_id) if e.social_account_id else None
    if write and writer is None:
        raise HTTPException(503, "ANTHROPIC_API_KEY isn't set, so Coldbrew can't write LinkedIn and Instagram messages.")
    write_one = social_writer(writer, lead_intel) if write and writer else None
    values = await step_values(session, lead, account)
    out: list[PreviewEmail] = []
    for step in await session.scalars(select(SequenceStep).where(SequenceStep.sequence_id == sequence.id).order_by(SequenceStep.step_order)):
        state, note = "ready", None
        if "aiMessage" in step.body:
            done = await written_text(session, e.id, step.id)
            if done is not None:
                values["aiMessage"] = done
            elif write_one is not None:
                text, note = await ai_message(session, e, lead, sequence.channel, step, write_one, keep=True)
                values["aiMessage"], state = (text or ""), ("ready" if text else "problem")
            else:
                values["aiMessage"] = ""
                state, note = "to_write", "Coldbrew writes this for the lead when it's due. Write it now to read it first."
        try:
            body = render(step.body, values) if state != "to_write" else step.body
        except MissingValue as missing:
            state, note, body = "problem", f"{{{{{missing.name}}}}} is empty for this lead. Add a fallback, like {{{{{missing.name}|...}}}}.", step.body
        if step.action == "invite" and state == "ready" and len(body) > LINKEDIN_NOTE_MAX:
            state, note = "problem", f"It's {len(body)} characters; LinkedIn allows {LINKEDIN_NOTE_MAX} (200 on free accounts). Write it again or shorten the prompt's limit."
        label = "Connection request" if step.action == "invite" else f"{NETWORK[sequence.channel]} message"
        out.append(PreviewEmail(step_order=step.step_order, delay_days=step.delay_days, thread_mode=step.action, subject=label, body=body, state=state, note=note))
    await session.commit()  # keeps what was written
    sender = (account.name or (f"@{account.username}" if account.username else None)) if account else None
    return PreviewOut(lead_name=_name(lead), lead_email=lead.linkedin_url if sequence.channel == "linkedin" else lead.instagram_url, sender=sender, emails=out)


# ---------- What happened ----------


@router.get("/own-sending/activity", response_model=list[ActivityOut])
async def activity(campaign_id: UUID | None = Query(default=None, alias="campaignId"), kind: str = Query(default="", pattern="^(|sends|replies|problems)$"),
                   limit: int = Query(default=200, ge=1, le=500), workspace_id: UUID = Depends(require_workspace_id),
                   session: AsyncSession = Depends(get_session)):  # fmt: skip
    """Every send and every incoming reply, bounce, unsubscribe or out-of-office, newest first."""
    names = dict((await session.execute(select(Sequence.id, Sequence.name).where(Sequence.workspace_id == workspace_id))).all())
    mailboxes = dict((await session.execute(select(SenderAccount.id, SenderAccount.from_email).where(SenderAccount.workspace_id == workspace_id))).all())
    socials = await _social_names(session, set(await session.scalars(select(SocialAccount.id).where(SocialAccount.workspace_id == workspace_id))))
    branches = dict((await session.execute(select(Subsequence.id, Subsequence.name).where(Subsequence.workspace_id == workspace_id))).all())
    items: list[ActivityOut] = []
    if kind in ("", "sends", "problems"):
        q = (select(StepRun, Enrollment, Lead).join(Enrollment, Enrollment.id == StepRun.enrollment_id).join(Lead, Lead.id == Enrollment.lead_id)
             .where(StepRun.workspace_id == workspace_id, StepRun.status != "written"))  # fmt: skip
        if campaign_id:
            q = q.where(Enrollment.sequence_id == campaign_id)
        if kind == "problems":
            q = q.where(StepRun.status.in_(("failed", "skipped")))
        for run, e, lead in await session.execute(q.order_by(StepRun.ran_at.desc()).limit(limit)):
            items.append(ActivityOut(id=run.id, kind=run.status, at=run.ran_at, campaign_id=e.sequence_id, campaign=names.get(e.sequence_id),
                                     lead_id=lead.id, lead_name=_name(lead), lead_email=lead.email or "",
                                     mailbox=socials.get(run.social_account_id) if run.social_account_id else mailboxes.get(run.sender_account_id),
                                     subject=run.subject or {"invite": "Connection request", "message": "Message"}.get(run.action or "", ""),
                                     detail=run.error or "", variant=run.variant,
                                     subsequence=branches.get(run.subsequence_id) if run.subsequence_id else None))  # fmt: skip
    if kind in ("", "replies", "problems"):
        q = (select(InboundEvent, Lead, Enrollment).join(Lead, Lead.id == InboundEvent.lead_id, isouter=True)
             .join(Enrollment, Enrollment.id == InboundEvent.enrollment_id, isouter=True).where(InboundEvent.workspace_id == workspace_id))  # fmt: skip
        if campaign_id:
            q = q.where(Enrollment.sequence_id == campaign_id)
        if kind == "problems":
            q = q.where(InboundEvent.type.in_(("bounce", "unsubscribe")))
        for ev, lead, e in await session.execute(q.order_by(InboundEvent.received_at.desc()).limit(limit)):
            items.append(ActivityOut(id=ev.id, kind=ev.type, at=ev.received_at, campaign_id=e.sequence_id if e else None,
                                     campaign=names.get(e.sequence_id) if e else None, lead_id=lead.id if lead else None,
                                     lead_name=_name(lead) if lead else ev.from_email, lead_email=lead.email if lead and lead.email else ev.from_email,
                                     mailbox=mailboxes.get(ev.sender_account_id), subject=ev.subject, detail=ev.snippet))  # fmt: skip
    items.sort(key=lambda a: a.at, reverse=True)
    return items[:limit]

