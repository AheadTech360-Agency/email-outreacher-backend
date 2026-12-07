"""Coldbrew's own sending, against the database: putting leads into a campaign, the scheduler that sends their steps,
and the inbox reader that finds replies, bounces and unsubscribes. The text, the email and the timing are in
services/own_mail.py; the tables are migration 0036.

Safety, in order:
- Nothing is sent unless OWN_SENDING_LIVE is on. Until then the scheduler only logs, once per lead and step, what it
  would send (a "dry run" step run), and nobody moves on.
- Only campaigns marked active send, only from mailboxes whose connection test passed, only inside the campaign's
  window, at most one email per mailbox per tick and never past its daily limit.
- An address is claimed in eo_queued_addresses when it's added, the same record CheapSequencer's queue checks, so
  nobody is ever emailed by both, or twice.
- The do-not-contact list is checked again right before each send.
- A reply, bounce or unsubscribe stops every campaign of that lead in the same transaction that records it (the
  database trigger), and replies email the team (services/notify.py).
"""

import asyncio
import email
import email.policy
import imaplib
import logging
import random
import re
import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Awaitable, Callable
from uuid import UUID, uuid4

from sqlalchemy import ARRAY, Text, and_, bindparam, case, false, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from crud import BounceRepo, ExclusionRepo, exclusion_note
from services import webhooks_out

# The reader's inbound types that a workspace's webhooks can ask for (specs/008-security-team).
WEBHOOK_EVENTS = {"reply": "reply", "bounce": "bounce", "unsubscribe": "unsubscribe", "auto_reply": "out_of_office"}
from models import (
    Email, Enrollment, InboundEvent, Lead, Persona, QueuedAddress, SenderAccount, SenderUsage, Sequence, SequenceStep, StepRun, StepVariant,
)  # fmt: skip
from services import mail_check, mirror, notify
from services.own_rules import address_keys
from services.own_settings import DEFAULTS as SETTINGS_DEFAULTS, load_all as load_settings
from services.own_mail import MissingValue, Outgoing, build_message, classify, full_text, in_window, next_send_time, render, reply_subject
from services.vault import Vault

log = logging.getLogger("coldbrew.own_sending")
TIMEOUT_SECONDS = 30
RETRY_AFTER = timedelta(hours=1)
MAX_FAILURES = 3  # a step that fails this many times stops the lead's campaign
READ_DAYS = 3  # how far back each inbox read looks (each email is stored once, by its Message-ID)
READ_LIMIT = 300  # emails read per folder per tick


# ---------- One campaign per ICP ----------

# A new ICP campaign, like CheapSequencer's (specs/010-coldbrew-own-sending): the email Coldbrew wrote and approved,
# then four follow-ups Coldbrew writes for each lead a day ahead. Day 1, 3, 6, 10 and 16 (outreach.SCHEDULE).
ICP_CAMPAIGN_STEPS = [
    {"step_order": 1, "delay_days": 0, "thread_mode": "new", "subject": "{{email1Subject}}", "body": "{{email1Body}}"},
    {"step_order": 2, "delay_days": 2, "thread_mode": "reply", "subject": "", "body": "{{followUp}}"},
    {"step_order": 3, "delay_days": 3, "thread_mode": "reply", "subject": "", "body": "{{followUp}}"},
    {"step_order": 4, "delay_days": 4, "thread_mode": "reply", "subject": "", "body": "{{followUp}}"},
]
# The fifth email these campaigns had for a while before launch (user decision 2026-12-03: three follow-ups).
_OLD_FIFTH = {"step_order": 5, "delay_days": 6, "thread_mode": "reply", "subject": "", "body": "{{followUp}}"}
ICP_OFF = "Its ICP is archived"


async def _icp_lock(session: AsyncSession, workspace_id: UUID) -> None:
    from sqlalchemy import text

    await session.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": f"coldbrew:icp-campaigns:{workspace_id}"})


async def _new_icp_campaign(session: AsyncSession, workspace_id: UUID, icp: dict[str, Any]) -> Sequence:
    from services.own_mail import DEFAULT_SCHEDULE

    row = Sequence(workspace_id=workspace_id, name=(icp.get("name") or "ICP").strip(), status="draft",
                   lead_intel_icp_id=icp["id"], schedule=dict(DEFAULT_SCHEDULE))  # fmt: skip
    session.add(row)
    await session.flush()
    session.add_all([SequenceStep(sequence_id=row.id, **step) for step in ICP_CAMPAIGN_STEPS])
    return row


async def _upgrade_icp_steps(session: AsyncSession, workspace_id: UUID) -> None:
    """ICP campaigns get the first email and three follow-ups. Made with three steps: step 4 is added. Made with five:
    step 5 goes, unless an email already went out on it (its leads then finish after email 4). Only campaigns still
    exactly as made are touched (a campaign someone changed is theirs); leads who already finished stay finished."""
    old = ICP_CAMPAIGN_STEPS[:3]
    five = [*ICP_CAMPAIGN_STEPS, _OLD_FIFTH]
    rows = (await session.execute(
        select(SequenceStep).join(Sequence, Sequence.id == SequenceStep.sequence_id)
        .where(Sequence.workspace_id == workspace_id, Sequence.lead_intel_icp_id.is_not(None), Sequence.channel == "email")
        .order_by(SequenceStep.sequence_id, SequenceStep.step_order)
    )).scalars().all()  # fmt: skip
    by_campaign: dict[UUID, list[SequenceStep]] = {}
    for s in rows:
        by_campaign.setdefault(s.sequence_id, []).append(s)
    for sequence_id, steps in by_campaign.items():
        shape = [{"step_order": s.step_order, "delay_days": s.delay_days, "thread_mode": s.thread_mode, "subject": s.subject, "body": s.body} for s in steps]
        if shape == old:
            session.add_all([SequenceStep(sequence_id=sequence_id, **step) for step in ICP_CAMPAIGN_STEPS[3:]])
        elif shape == five and await session.scalar(select(func.count()).select_from(StepRun).where(StepRun.step_id == steps[-1].id)) == 0:
            await session.delete(steps[-1])


async def ensure_icp_campaigns(session: AsyncSession, workspace_id: UUID, icps: list[dict[str, Any]]) -> int:
    """Every enabled ICP has a campaign in this workspace, like CheapSequencer's "Coldbrew: <ICP name>" ones: any
    missing is made, as a draft (it starts when its first lead is queued). Matched by the ICP's id, so renaming either
    keeps them together. Returns how many were made. Serialised per workspace, so two pages loading at once never make
    two."""
    await _icp_lock(session, workspace_id)
    have = set(await session.scalars(select(Sequence.lead_intel_icp_id).where(Sequence.workspace_id == workspace_id,
                                                                               Sequence.lead_intel_icp_id.is_not(None))))  # fmt: skip
    made = 0
    for icp in icps:
        if not icp.get("enabled", True) or icp["id"] in have:
            continue
        await _new_icp_campaign(session, workspace_id, icp)
        made += 1
    await _upgrade_icp_steps(session, workspace_id)
    await session.commit()
    return made


async def sync_icp_campaign(session: AsyncSession, workspace_id: UUID, icp: dict[str, Any]) -> tuple[Sequence | None, str]:
    """The ICP's campaign in this workspace, at once when the ICP is saved (specs/010-coldbrew-own-sending US2):
    made if missing, renamed with the ICP, paused when the ICP is archived, back to a draft when it's restored from
    archived. A campaign someone paused stays paused. Returns it and what happened (made | renamed | paused | restored
    | unchanged)."""
    await _icp_lock(session, workspace_id)
    row = await session.scalar(select(Sequence).where(Sequence.workspace_id == workspace_id, Sequence.lead_intel_icp_id == icp["id"],
                                                      Sequence.channel == "email").order_by(Sequence.created_at).limit(1))  # fmt: skip
    enabled, name = icp.get("enabled", True), (icp.get("name") or "ICP").strip()
    what = "unchanged"
    if row is None:
        if not enabled:
            await session.commit()
            return None, what
        row, what = await _new_icp_campaign(session, workspace_id, icp), "made"
    else:
        if row.name != name:
            row.name, what = name, "renamed"
        if not enabled and row.status == "active":
            row.status, row.pause_reason, what = "paused", ICP_OFF, "paused"
        elif enabled and row.status == "archived":
            row.status, row.pause_reason, what = "draft", None, "restored"
        elif enabled and row.status == "paused" and row.pause_reason == ICP_OFF:
            row.status, row.pause_reason, what = "draft", None, "restored"
    await _upgrade_icp_steps(session, workspace_id)
    await session.commit()
    return row, what


async def activate_if_ready(session: AsyncSession, sequence: Sequence, now: datetime | None = None) -> str | None:
    """Queueing means sending (as with CheapSequencer): a draft campaign starts once it has leads and a connected
    mailbox to send from. Returns a note when it can't send yet, else None. A paused one stays paused."""
    now = now or datetime.now(UTC)
    if sequence.status == "active":
        return None
    if sequence.status != "draft":
        why = f" ({sequence.pause_reason})" if sequence.pause_reason else ""
        return f'Queued, but the campaign "{sequence.name}" is {sequence.status}{why}. Start it on the Sending page to send.'
    if not await campaign_mailboxes(session, sequence):
        return f'Queued, but there\'s no connected sending mailbox for "{sequence.name}" yet. Connect one and it starts.'
    sequence.status, sequence.bounce_streak, sequence.pause_reason = "active", 0, None
    for e in await session.scalars(select(Enrollment).where(Enrollment.sequence_id == sequence.id, Enrollment.status == "active")):
        if e.next_run_at is None or e.next_run_at < now:
            e.next_run_at = next_send_time(sequence.schedule, now)
    await session.commit()
    return None


# ---------- Putting leads in ----------


@dataclass
class EnrollOutcome:
    added: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    # Each lead's result: None when it was added, else why not (the Queue button reports it per email).
    results: dict[UUID, str | None] = field(default_factory=dict)

    def skip(self, reason: str, lead_id: UUID | None = None) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1
        if lead_id is not None:
            self.results[lead_id] = reason


def needs_first_email(steps: list[SequenceStep]) -> bool:
    return any("email1" in (s.subject + s.body) for s in steps)


async def campaign_mailboxes(session: AsyncSession, sequence: Sequence) -> list[SenderAccount]:
    """The connected sending mailboxes a campaign sends from: those with any of its tags, plus those it picked one by
    one; with neither, every connected sending mailbox in the workspace (specs/002-sending-rules FR-026)."""
    query = select(SenderAccount).where(SenderAccount.workspace_id == sequence.workspace_id, SenderAccount.status == "ok",
                                        SenderAccount.pool == "sending")  # fmt: skip
    tags, ids = list(sequence.sender_tags or []), list(sequence.sender_ids or [])
    if tags or ids:
        any_tag = SenderAccount.tags.op("&&")(bindparam("campaign_tags", tags, type_=ARRAY(Text)))  # Postgres: arrays overlap
        query = query.where(or_(any_tag if tags else false(), SenderAccount.id.in_(ids) if ids else false()))
    return list(await session.scalars(query.order_by(SenderAccount.created_at)))


def pick_sender(senders: list[SenderAccount], load: dict[UUID, int]) -> SenderAccount:
    """The campaign's connected sending mailbox (never a warming one) with the most room: fewest active leads for its
    daily limit (`load`: active leads by mailbox). Only the campaign's own mailboxes when it chose some
    (specs/002-sending-rules FR-027)."""
    return min(senders, key=lambda s: (load.get(s.id, 0) / s.daily_limit, random.random()))


async def enroll(session: AsyncSession, workspace_id: UUID, sequence: Sequence, lead_ids: list[UUID], now: datetime | None = None) -> EnrollOutcome:
    """Put these leads into the campaign. Skipped, with the reason counted: no email address, already in it or in
    another running campaign, ever queued before (here or through CheapSequencer), on the do-not-contact list, already
    replied, bounced or unsubscribed, or (when a step uses it) no Coldbrew email written for them yet."""
    now = now or datetime.now(UTC)
    out = EnrollOutcome()
    steps = list(await session.scalars(select(SequenceStep).where(SequenceStep.sequence_id == sequence.id)))
    wants_email = needs_first_email(steps)
    leads = list(await session.scalars(select(Lead).where(Lead.workspace_id == workspace_id, Lead.id.in_(lead_ids))))
    out.skipped["Not in this workspace"] = len(set(lead_ids)) - len(leads)
    if not out.skipped["Not in this workspace"]:
        del out.skipped["Not in this workspace"]
    ids = [lead.id for lead in leads]
    # Another running email campaign (LinkedIn and Instagram campaigns run alongside).
    email_campaigns = select(Sequence.id).where(Sequence.channel == "email")
    running = set(await session.scalars(select(Enrollment.lead_id).where(Enrollment.lead_id.in_(ids), Enrollment.status.in_(("active", "paused")),
                                                                           Enrollment.sequence_id.in_(email_campaigns)))) if ids else set()  # fmt: skip
    here = set(await session.scalars(select(Enrollment.lead_id).where(Enrollment.sequence_id == sequence.id, Enrollment.lead_id.in_(ids)))) if ids else set()
    answered = set(await session.scalars(select(InboundEvent.lead_id).where(InboundEvent.lead_id.in_(ids), InboundEvent.type.in_(("reply", "bounce", "unsubscribe"))))) if ids else set()
    firsts: dict[UUID, Email] = {}
    if ids:
        for e in await session.scalars(select(Email).where(Email.lead_id.in_(ids), Email.step == 1, Email.status == "approved").order_by(Email.created_at)):
            firsts[e.lead_id] = e
    is_excluded = await ExclusionRepo(session).matcher()
    is_bounced = await BounceRepo(session).matcher()

    # The checks, in memory. Who passes them is claimed and enrolled together below, in a few round trips for the
    # whole batch rather than several per lead (the database is far away: each trip is costly).
    passing: list[tuple[Lead, str]] = []
    in_batch: set[str] = set()
    for lead in leads:
        address = (lead.email or "").strip().lower()
        keys = address_keys(lead.email, lead.domain)  # the address, its domain and every parent domain (FR-011)
        if not address:
            out.skip("No email address", lead.id)
        elif lead.id in here:
            out.skip("Already in this campaign", lead.id)
        elif lead.id in running:
            out.skip("In another running campaign", lead.id)
        elif lead.id in answered:
            out.skip("Already replied, bounced or unsubscribed", lead.id)
        elif is_bounced(keys):
            out.skip("On the bounce list", lead.id)
        elif is_excluded(keys):
            out.skip("On the do-not-contact list", lead.id)
        elif wants_email and lead.id not in firsts:
            out.skip("No approved Coldbrew email for them yet", lead.id)
        elif address in in_batch:
            out.skip("Queued before (nobody is emailed twice)", lead.id)
        else:
            in_batch.add(address)
            passing.append((lead, address))
    if not passing:
        await session.commit()
        return out

    senders = await campaign_mailboxes(session, sequence)
    if not senders:
        chose = bool(sequence.sender_tags or sequence.sender_ids)
        for lead, _ in passing:
            out.skip("No connected mailbox in this campaign" if chose else "No connected mailbox to send from", lead.id)
        await session.commit()
        return out
    load = dict((await session.execute(
        select(Enrollment.sender_account_id, func.count()).where(Enrollment.sender_account_id.in_([s.id for s in senders]),
                                                                Enrollment.status == "active").group_by(Enrollment.sender_account_id)
    )).all())  # fmt: skip

    # Nobody is emailed twice: every address is claimed in one statement; one claimed before (here or elsewhere) isn't.
    rows = [{"email": address, "workspace_id": workspace_id, "email_id": firsts[lead.id].id if lead.id in firsts else None,
             "campaign_id": f"own:{sequence.id}"} for lead, address in passing]  # fmt: skip
    claimed = set(await session.scalars(
        insert(QueuedAddress).values(rows).on_conflict_do_nothing(index_elements=[QueuedAddress.email]).returning(QueuedAddress.email)
    ))  # fmt: skip

    events = []
    for lead, address in passing:
        if address not in claimed:
            out.skip("Queued before (nobody is emailed twice)", lead.id)
            continue
        sender = pick_sender(senders, load)  # counting the ones just added
        load[sender.id] = load.get(sender.id, 0) + 1
        first = firsts.get(lead.id)
        enrollment = Enrollment(
            id=uuid4(), workspace_id=workspace_id, sequence_id=sequence.id, lead_id=lead.id, sender_account_id=sender.id,
            email_id=first.id if first else None, status="active", next_step_order=1,
            next_run_at=next_send_time(sequence.schedule, now),
        )  # fmt: skip
        session.add(enrollment)
        if first is not None:
            first.status, first.queued_at = "queued", now  # Coldbrew won't write or queue them again
            first.sequencer_inbox_email = sender.from_email  # the Outbox shows the mailbox it goes from
            events.append(mirror.enrolled_event(first, sequence.id, enrollment.id, now))
        out.added += 1
        out.results[lead.id] = None
    await session.flush()
    await mirror.record(session, events)
    await session.commit()
    return out


# ---------- Follow-ups Coldbrew writes ({{followUp}}) ----------

# (session, lead, their first email, step 2 to 5, earlier follow-ups' text by step) -> (the follow-up, or why not)
FollowUpWriter = Callable[[AsyncSession, Lead, Email, int, dict[int, str]], Awaitable[tuple[str | None, str | None]]]


async def stored_follow_up(session: AsyncSession, lead_id: UUID, step: int) -> Email | None:
    """A follow-up already written for this lead and step: written once, then reused (a dry run's text is what goes out
    live)."""
    return await session.scalar(select(Email).where(Email.lead_id == lead_id, Email.step == step).order_by(Email.created_at.desc()).limit(1))


def coldbrew_writer(writer: Any, lead_intel: Any) -> FollowUpWriter:
    """Writes a lead's follow-up the way Coldbrew writes CheapSequencer follow-ups: the workspace's follow-up prompt for
    that step (Prompts page), filled with the lead, their ICP, product, hooks, the first email and earlier follow-ups.
    Logged to Usage, and kept on the lead (eo_emails, step 2 to 5) like every follow-up."""
    from dataclasses import replace

    from crud import ExampleRepo, IcpProfileRepo, ProductRepo, PromptRepo, ProviderCallRepo, SendingRepo
    from services.claude import cost_usd
    from services.generation import PromptVersionSpec, write_follow_up
    from services.outreach import Deps, _variables
    from services.prompts import render as render_template, render_product

    async def write(session: AsyncSession, lead: Lead, first: Email, step: int, earlier: dict[int, str]) -> tuple[str | None, str | None]:
        prompts = PromptRepo(session)
        version = await prompts.for_icp(lead.workspace_id, f"followup{step}", None)
        if version is None:
            return None, f"There's no follow-up {step} prompt. Add one on the Prompts page."
        deps = Deps(lead.workspace_id, SendingRepo(session), None, IcpProfileRepo(session), prompts, ProductRepo(session),
                    ExampleRepo(session), None, None, lead_intel, None, writer)  # fmt: skip
        variables = await _variables(deps, first, lead, step, earlier)
        spec = PromptVersionSpec(version.id, version.system_prompt, version.user_prompt, version.model, version.max_tokens)
        draft, calls, error = await write_follow_up(writer, replace(spec, system=render_template(spec.system, variables)), render_product(spec.user, variables))
        cost = sum(cost_usd(c.model, c.input_tokens, c.output_tokens) for c in calls)
        if calls:
            await ProviderCallRepo(session).record(
                lead.workspace_id, "claude", "messages", "failed" if error else "succeeded", cost_usd=round(cost, 4),
                action="Write follow-ups (own sending)", model=calls[-1].model, lead_id=lead.id,
                input_tokens=sum(c.input_tokens for c in calls), output_tokens=sum(c.output_tokens for c in calls),
            )  # fmt: skip
        if error or draft is None:
            return None, f"Coldbrew couldn't write follow-up {step}: {error or 'no text came back'}"
        await SendingRepo(session).add_follow_up(first, step, draft.body, version.id, draft.confidence, cost)
        return draft.body, None

    return write


# ---------- Sending ----------


@dataclass
class TickSummary:
    sent: int = 0
    dry_run: int = 0
    failed: int = 0
    skipped: int = 0
    bounced: int = 0  # refused for good by the receiving server (specs/002-sending-rules FR-006)
    notes: list[str] = field(default_factory=list)


def unsubscribe_link(sequence: Sequence, step: SequenceStep, enrollment: Enrollment) -> str | None:
    """The lead's one-click unsubscribe page for this email, when the campaign puts a link in it (every email, or the
    first only), on Coldbrew's public address (APP_URL, else the first AUTHORIZED_URLS). Decided at send time, so a
    changed setting applies to emails not yet sent (specs/002-sending-rules FR-016)."""
    from config import get_settings
    from services.own_rules import make_token, unsubscribe_key

    if sequence.unsubscribe_link == "off" or (sequence.unsubscribe_link == "first" and step.step_order != 1):
        return None
    settings = get_settings()
    base = (settings.app_url or next(iter(settings.authorized_url_list), "")).rstrip("/")
    try:
        key = unsubscribe_key(settings.unsubscribe_secret, settings.api_secret)
    except ValueError:
        return None
    return f"{base}/unsubscribe/{make_token(enrollment.id, key)}" if base else None


def permanent_refusal(exc: Exception, address: str | None) -> str | None:
    """The server's answer when it refused this recipient for good at send time (a 5xx to RCPT), else None. A 4xx is
    temporary (retried as before); sign-in, connection and message-content errors are the mailbox's or the email's
    problem, not the address's, so they stay failures."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refused = {k.lower(): v for k, v in exc.recipients.items()}
        code, text = refused.get((address or "").lower(), next(iter(refused.values()), (0, b"")))
        if 500 <= int(code) < 600:
            return f"{code} {text.decode(errors='replace') if isinstance(text, bytes) else text}".strip()
    return None


BOUNCE_STREAK_LIMIT = 3  # bounces in a row that pause a campaign (specs/010-coldbrew-own-sending US4)
BOUNCE_STREAK_REASON = f"{BOUNCE_STREAK_LIMIT} bounces in a row"


async def bounced(session: AsyncSession, sequence_id: UUID | None) -> int:
    """One more bounce in a row for this campaign; at the limit an active campaign pauses itself, with the reason. A
    sent email resets the count (`delivered`), so only back-to-back bounces pause it. Returns the count. Not committed."""
    if sequence_id is None:
        return 0
    streak = int(await session.scalar(update(Sequence).where(Sequence.id == sequence_id)
                                      .values(bounce_streak=func.least(Sequence.bounce_streak + 1, 32000)).returning(Sequence.bounce_streak)) or 0)  # fmt: skip
    if streak >= BOUNCE_STREAK_LIMIT:
        await session.execute(update(Sequence).where(Sequence.id == sequence_id, Sequence.status == "active")
                              .values(status="paused", pause_reason=BOUNCE_STREAK_REASON))  # fmt: skip
    return streak


async def delivered(session: AsyncSession, sequence_id: UUID) -> None:
    """A campaign email went out: the bounces-in-a-row count starts again. Not committed."""
    await session.execute(update(Sequence).where(Sequence.id == sequence_id, Sequence.bounce_streak != 0).values(bounce_streak=0))


async def _bounced_at_send(session: AsyncSession, enrollment: Enrollment, lead: Lead, step: SequenceStep, account: SenderAccount,
                           subject: str, body: str, answer: str, now: datetime, variant: dict | None = None) -> None:  # fmt: skip
    """Record a send the receiving server refused for good: the step run, the address on the bounce list, and a bounce
    event (its trigger stops the lead where the campaign's stop-on-bounce rule is on), one more bounce in a row for the
    campaign, and the bounce on the lead's Coldbrew email."""
    run = StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id, sender_account_id=account.id,
                  status="bounced", subject=subject, body=body, error=answer[:500], **(variant or {}))  # fmt: skip
    session.add(run)
    await session.flush()
    await session.execute(insert(InboundEvent).values(
        workspace_id=enrollment.workspace_id, sender_account_id=account.id, enrollment_id=enrollment.id, lead_id=lead.id, type="bounce",
        message_id=f"<bounce-{run.id}@coldbrew.local>", from_email=(lead.email or "").lower(), subject=subject[:500],
        snippet=answer[:280], folder="send", received_at=now,
    ).on_conflict_do_nothing(index_elements=[InboundEvent.sender_account_id, InboundEvent.message_id]))  # fmt: skip
    await bounced(session, enrollment.sequence_id)
    await mirror.stopped(session, enrollment.id, "bounce", str(run.id), now)
    await session.commit()
    await BounceRepo(session).add("email", lead.email or "", "send_refused", detail=answer, sequence_id=enrollment.sequence_id, lead_id=lead.id)
    if enrollment.status == "active":  # stop-on-bounce off: not stopped by the rule, but the bounce list keeps it unsent
        enrollment.next_run_at = now
        await session.commit()


def smtp_send(account: SenderAccount, password: str, message) -> None:
    """Deliver one email through the mailbox's own SMTP server."""
    context = ssl.create_default_context()
    if account.smtp_security == "ssl":
        with smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, timeout=TIMEOUT_SECONDS, context=context) as smtp:
            smtp.login(account.smtp_username, password)
            smtp.send_message(message)
        return
    with smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=TIMEOUT_SECONDS) as smtp:
        smtp.starttls(context=context)
        smtp.login(account.smtp_username, password)
        smtp.send_message(message)


async def _values(session: AsyncSession, lead: Lead, enrollment: Enrollment, account: SenderAccount, persona: Persona | None) -> dict[str, str]:
    first = await session.get(Email, enrollment.email_id) if enrollment.email_id else None
    return {
        "firstName": lead.first_name, "lastName": lead.last_name, "company": lead.company, "title": lead.title,
        "email1Subject": first.subject if first else "", "email1Body": (first.edited_body or first.body) if first else "",
        "senderName": account.from_name or (persona.name if persona else ""), "signature": persona.signature if persona else "",
    }  # fmt: skip


async def _follow_up(session: AsyncSession, enrollment: Enrollment, lead: Lead, step: SequenceStep,
                     write: FollowUpWriter | None) -> tuple[str | None, str | None]:  # fmt: skip
    """This lead's follow-up for a {{followUp}} step: the one already written, else Coldbrew writes it now."""
    if enrollment.email_id is None or (first := await session.get(Email, enrollment.email_id)) is None:
        return None, "{{followUp}} needs the lead's Coldbrew first email, and this lead has none."
    if (done := await stored_follow_up(session, lead.id, step.step_order)) is not None:
        return done.edited_body or done.body, None
    if write is None:
        return None, "ANTHROPIC_API_KEY isn't set, so Coldbrew can't write follow-ups."
    earlier: dict[int, str] = {}
    for order, body in await session.execute(
        select(SequenceStep.step_order, StepRun.body).join(SequenceStep, SequenceStep.id == StepRun.step_id)
        .where(StepRun.enrollment_id == enrollment.id, StepRun.status.in_(("sent", "dry_run")), SequenceStep.step_order < step.step_order)
    ):  # fmt: skip
        earlier.setdefault(order, body)
    return await write(session, lead, first, step.step_order, earlier)


WRITE_AHEAD_LIMIT = 50  # follow-ups written per tick at most (each is one AI call)


@dataclass
class WriteAheadSummary:
    written: int = 0
    failed: int = 0
    notes: list[str] = field(default_factory=list)


async def write_ahead(session: AsyncSession, write: FollowUpWriter | None, now: datetime | None = None,
                      limit: int = WRITE_AHEAD_LIMIT) -> WriteAheadSummary:  # fmt: skip
    """Follow-ups are written before they're due, not as they go (specs/010-coldbrew-own-sending US3): each active lead
    of an active email campaign whose next step is a {{followUp}} due within the workspace's lead time (Settings,
    "followup_lead_hours", a day unless changed) and not written yet gets it written now and kept on the lead. The send
    then uses that text (`_follow_up` reads it first). Leads who replied, bounced or unsubscribed are stopped, so
    they're never written for."""
    from sqlalchemy import exists

    from crud import SettingsRepo

    now = now or datetime.now(UTC)
    out = WriteAheadSummary()
    if write is None:
        return out
    written = exists().where(Email.lead_id == Enrollment.lead_id, Email.step == SequenceStep.step_order)
    rows = (await session.execute(
        select(Enrollment, SequenceStep)
        .join(Sequence, Sequence.id == Enrollment.sequence_id)
        .join(SequenceStep, and_(SequenceStep.sequence_id == Enrollment.sequence_id, SequenceStep.step_order == Enrollment.next_step_order))
        .where(Enrollment.status == "active", Sequence.status == "active", Sequence.channel == "email", Enrollment.email_id.is_not(None),
               Enrollment.next_run_at.is_not(None), Enrollment.next_run_at <= now + timedelta(hours=72),  # 72: the longest lead time
               SequenceStep.step_order.between(2, 5), SequenceStep.body.contains("followUp"), ~written)
        .order_by(Enrollment.next_run_at).limit(limit)
    )).all()  # fmt: skip
    hours: dict[UUID, int] = {}
    for enrollment, step in rows:
        if enrollment.workspace_id not in hours:
            hours[enrollment.workspace_id] = int((await SettingsRepo(session).sending(enrollment.workspace_id))["followup_lead_hours"])
        if enrollment.next_run_at - timedelta(hours=hours[enrollment.workspace_id]) > now:
            continue
        lead = await session.get(Lead, enrollment.lead_id)
        if lead is None:
            continue
        text, why = await _follow_up(session, enrollment, lead, step, write)
        if text is None:
            out.failed += 1
            if why and why not in out.notes:
                out.notes.append(why)
        else:
            out.written += 1
    await session.commit()
    return out


async def _usage_today(session: AsyncSession, account_id: UUID, today) -> int:
    return int(await session.scalar(select(SenderUsage.sent).where(SenderUsage.sender_account_id == account_id, SenderUsage.day == today)) or 0)


# ---------- Variants and spintax (specs/004-sequence-variants) ----------

ESCAPED = re.compile(r"\\[{|}]")


def spun(text: str, rng: random.Random) -> str:
    """One version of a step's text: an option picked per spintax group, escapes written plainly. Text with neither is
    returned as it is, so plain steps send exactly what they sent before (FR-021)."""
    from services import spintax

    if not text or ("|" not in text and not ESCAPED.search(text)):
        return text
    if spintax.versions(text) == 1 and not ESCAPED.search(text):
        return text
    return spintax.spin(text, rng)


async def variant_for(session: AsyncSession, enrollment: Enrollment, step: SequenceStep) -> StepVariant | None:
    """The variant of `step` this lead gets: the one an earlier attempt of the step used (a retry keeps it), else the
    active one furthest below its share of the split (own_rules.pick_variant). None for a step without variants."""
    from services.own_rules import pick_variant

    variants = list(await session.scalars(select(StepVariant).where(StepVariant.step_id == step.id).order_by(StepVariant.letter)))
    if len(variants) < 2:
        return None
    earlier = await session.scalar(
        select(StepRun.variant_id).where(StepRun.enrollment_id == enrollment.id, StepRun.step_id == step.id, StepRun.variant_id.is_not(None))
        .order_by(StepRun.ran_at).limit(1)
    )  # fmt: skip
    if (kept := next((v for v in variants if v.id == earlier), None)) is not None:
        return kept
    counts = dict((await session.execute(
        select(StepRun.variant_id, func.count(func.distinct(StepRun.enrollment_id)))
        .where(StepRun.step_id == step.id, StepRun.variant_id.is_not(None)).group_by(StepRun.variant_id)
    )).all())  # fmt: skip
    weights = {v.letter: v.weight if step.split == "percent" else 1 for v in variants}
    letter = pick_variant(weights, {v.letter: counts.get(v.id, 0) for v in variants}, {v.letter for v in variants if v.paused})
    return next(v for v in variants if v.letter == letter)


async def send_due(
    session: AsyncSession,
    live: bool,
    now: datetime | None = None,
    deliver: Callable[[SenderAccount, str, Any], None] = smtp_send,
    rng: random.Random | None = None,
    write_follow_up: FollowUpWriter | None = None,
) -> TickSummary:
    """One scheduler tick: for each connected mailbox under its daily limit, the next due step of an active campaign,
    inside its window. Live, it's sent; otherwise it's logged once as a dry run."""
    now = now or datetime.now(UTC)
    rng = rng or random.Random()
    out = TickSummary()
    today = now.date()
    vault = Vault(session)
    is_excluded = await ExclusionRepo(session).matcher()
    is_bounced = await BounceRepo(session).matcher()
    accounts = list(await session.scalars(select(SenderAccount).where(SenderAccount.status == "ok", SenderAccount.pool == "sending")))
    settings = await load_settings(session)
    sent_by_ws: dict[UUID, int] = {}
    # Campaigns with a daily limit of their own, and what each sent today (UTC day, every step; specs/002-sending-rules FR-020).
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    limits = dict((await session.execute(
        select(Sequence.id, Sequence.daily_limit).where(Sequence.daily_limit.is_not(None), Sequence.status == "active"))).all())  # fmt: skip
    sent_by_campaign: dict[UUID, int] = dict((await session.execute(
        select(Enrollment.sequence_id, func.count()).select_from(StepRun).join(Enrollment, Enrollment.id == StepRun.enrollment_id)
        .where(StepRun.status == "sent", StepRun.ran_at >= day_start, StepRun.ran_at < day_start + timedelta(days=1),
               Enrollment.sequence_id.in_(list(limits)))
        .group_by(Enrollment.sequence_id)
    )).all()) if limits else {}  # fmt: skip
    for account in accounts:
        s = settings.get(account.workspace_id, SETTINGS_DEFAULTS)
        if s.sending_paused:
            continue
        if live and await _usage_today(session, account.id, today) >= account.daily_limit:
            continue
        if live and s.workspace_daily_cap is not None:
            if account.workspace_id not in sent_by_ws:
                sent_by_ws[account.workspace_id] = int(await session.scalar(
                    select(func.coalesce(func.sum(SenderUsage.sent), 0)).join(SenderAccount, SenderAccount.id == SenderUsage.sender_account_id)
                    .where(SenderAccount.workspace_id == account.workspace_id, SenderUsage.day == today)) or 0)  # fmt: skip
            if sent_by_ws[account.workspace_id] >= s.workspace_daily_cap:
                continue
        # What goes first when the mailbox can't send everything due: the campaign's send priority (follow-ups, or new
        # leads), then whatever has waited longest (specs/002-sending-rules FR-019). Still one email per pass.
        first_choice = case(
            (and_(Sequence.send_priority == "followups", Enrollment.next_step_order > 1), 0),
            (and_(Sequence.send_priority == "new_first", Enrollment.next_step_order == 1), 0),
            else_=1,
        )
        full = [sid for sid, limit in limits.items() if sent_by_campaign.get(sid, 0) >= limit] if live else []
        due = (select(Enrollment, Sequence).join(Sequence, Sequence.id == Enrollment.sequence_id)
               .where(Enrollment.sender_account_id == account.id, Enrollment.status == "active", Sequence.status == "active",
                      Enrollment.next_run_at.is_not(None), Enrollment.next_run_at <= now))  # fmt: skip
        if full:
            due = due.where(Sequence.id.not_in(full))  # campaigns at their own daily limit wait for tomorrow
        row = (await session.execute(
            due.order_by(first_choice, Enrollment.next_run_at).limit(1).with_for_update(of=Enrollment, skip_locked=True)
        )).first()  # fmt: skip
        if row is None:
            continue
        enrollment, sequence = row
        if live:
            # A random gap between one mailbox's sends, so it never sends in bursts: the campaign's own send delay, else
            # the workspace's (specs/002-sending-rules FR-022).
            lo, hi = ((sequence.min_gap_minutes, sequence.max_gap_minutes) if sequence.min_gap_minutes
                      else (s.min_gap_minutes, s.max_gap_minutes))  # fmt: skip
            last = await session.scalar(select(func.max(StepRun.ran_at)).where(StepRun.sender_account_id == account.id, StepRun.status == "sent"))
            if last is not None and now - last < timedelta(minutes=rng.uniform(lo, hi)):
                await session.commit()  # nothing changed; ends the transaction so the row lock goes (objects stay loaded)
                continue
        if not in_window(sequence.schedule, now):
            enrollment.next_run_at = next_send_time(sequence.schedule, now, rng)
            await session.commit()
            continue
        step = await session.scalar(select(SequenceStep).where(SequenceStep.sequence_id == sequence.id, SequenceStep.step_order == enrollment.next_step_order))
        lead = await session.get(Lead, enrollment.lead_id)
        if step is None or lead is None or not lead.email:
            enrollment.status, enrollment.stop_reason, enrollment.next_run_at = "completed", None, None
            await session.commit()
            continue
        keys = address_keys(lead.email, lead.domain)
        if hit := is_excluded(keys):
            enrollment.status, enrollment.stop_reason, enrollment.next_run_at = "stopped", "do_not_contact", None
            session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id,
                                sender_account_id=account.id, status="skipped", error=exclusion_note(hit)))  # fmt: skip
            out.skipped += 1
            await session.commit()
            continue
        if bounced := is_bounced(keys):
            enrollment.status, enrollment.stop_reason, enrollment.next_run_at = "stopped", "bounce_list", None
            session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id,
                                sender_account_id=account.id, status="skipped", error=f"On the bounce list ({bounced.key_value})"))  # fmt: skip
            out.skipped += 1
            await session.commit()
            continue
        persona = await session.get(Persona, account.persona_id) if account.persona_id else None
        values = await _values(session, lead, enrollment, account, persona)
        if "followUp" in step.body:
            text, why = await _follow_up(session, enrollment, lead, step, write_follow_up)
            if text is None:
                # Tried again in the next window; noted once per reason, so the activity doesn't fill up.
                said = await session.scalar(select(StepRun.id).where(StepRun.enrollment_id == enrollment.id, StepRun.step_id == step.id,
                                                                     StepRun.status == "skipped", StepRun.error == why))  # fmt: skip
                if said is None:
                    session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id,
                                        sender_account_id=account.id, status="skipped", error=why))  # fmt: skip
                enrollment.next_run_at = next_send_time(sequence.schedule, now + timedelta(hours=1), rng)
                out.skipped += 1
                await session.commit()
                continue
            values["followUp"] = text
        first_run = await session.scalar(
            select(StepRun).where(StepRun.enrollment_id == enrollment.id, StepRun.status.in_(("sent", "dry_run")))
            .order_by(StepRun.ran_at).limit(1)
        )  # fmt: skip
        # Which version of the step this lead gets, and one pick per spintax group (specs/004-sequence-variants).
        chosen = await variant_for(session, enrollment, step)
        tagged = {"variant_id": chosen.id, "variant": chosen.letter} if chosen else {}
        template_subject, template_body = (chosen.subject, chosen.body) if chosen else (step.subject, step.body)
        try:
            body = render(spun(template_body, rng), values)
            threaded = step.thread_mode == "reply" and first_run is not None
            subject = reply_subject(first_run.subject) if threaded else render(spun(template_subject, rng), values)
        except MissingValue as missing:
            enrollment.status, enrollment.next_run_at = "paused", None
            session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id, sender_account_id=account.id,
                                status="skipped", error=f"Step {step.step_order} uses {{{{{missing.name}}}}}, which is empty for this lead. Add a fallback like {{{{{missing.name}|...}}}}.",
                                **tagged))  # fmt: skip
            out.skipped += 1
            await session.commit()
            continue
        link = unsubscribe_link(sequence, step, enrollment)
        outgoing = Outgoing(from_name=values["senderName"], from_email=account.from_email, to_email=lead.email, subject=subject, body=body,
                            signature=values["signature"], in_reply_to=enrollment.thread_message_id if threaded else None,
                            unsubscribe_url=link, unsubscribe_text=sequence.unsubscribe_text, one_click_url=f"{link}/one-click" if link else None,
                            to_name=f"{lead.first_name} {lead.last_name}".strip() if sequence.include_recipient_name else "")  # fmt: skip

        if not live:
            logged = await session.scalar(select(StepRun.id).where(StepRun.enrollment_id == enrollment.id, StepRun.step_id == step.id, StepRun.status == "dry_run"))
            if logged is None:
                session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id, sender_account_id=account.id,
                                    status="dry_run", subject=subject, body=body, **tagged))  # fmt: skip
                out.dry_run += 1
            # Not moved on: it's sent for real once live sending is on. Checked again in the next window.
            enrollment.next_run_at = next_send_time(sequence.schedule, now + timedelta(hours=1), rng)
            await session.commit()
            continue

        message, message_id = build_message(outgoing)
        try:
            password = await vault.read(account.smtp_secret_id)
            if not password:
                raise smtplib.SMTPAuthenticationError(535, b"No saved password")
            await asyncio.to_thread(deliver, account, password, message)
        except Exception as exc:  # noqa: BLE001 - recorded, retried later, never fatal for the tick
            if refused := permanent_refusal(exc, lead.email):
                await _bounced_at_send(session, enrollment, lead, step, account, subject, body, refused, now, tagged)
                out.bounced += 1
                continue
            error = mail_check._friendly(exc, "SMTP", mail_check.Endpoint(account.smtp_host, account.smtp_port, account.smtp_security, "", ""))
            # Earlier failed attempts, counted before this one is added (the session autoflushes on the count, so counting
            # after would hold this attempt twice and stop the lead one attempt early), plus this one.
            failures = int(await session.scalar(select(func.count()).select_from(StepRun).where(
                StepRun.enrollment_id == enrollment.id, StepRun.step_id == step.id, StepRun.status == "failed")) or 0) + 1  # fmt: skip
            session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id, sender_account_id=account.id,
                                status="failed", subject=subject, body=body, error=error, **tagged))  # fmt: skip
            if isinstance(exc, smtplib.SMTPAuthenticationError):
                account.status, account.last_error, account.last_checked_at = "failed", error, now
            if failures >= MAX_FAILURES:
                enrollment.status, enrollment.stop_reason, enrollment.next_run_at = "stopped", "failed", None
            else:
                enrollment.next_run_at = now + RETRY_AFTER
            out.failed += 1
            await session.commit()
            continue

        sent_run = StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, step_id=step.id, sender_account_id=account.id,
                           status="sent", message_id=message_id, subject=subject, body=body, **tagged)  # fmt: skip
        session.add(sent_run)
        await session.flush()
        await session.execute(
            insert(SenderUsage).values(sender_account_id=account.id, day=today, sent=1)
            .on_conflict_do_update(index_elements=[SenderUsage.sender_account_id, SenderUsage.day], set_={"sent": SenderUsage.sent + 1})
        )  # fmt: skip
        enrollment.thread_message_id = enrollment.thread_message_id or message_id
        if sequence.id in limits:
            sent_by_campaign[sequence.id] = sent_by_campaign.get(sequence.id, 0) + 1
        await delivered(session, sequence.id)
        # Coldbrew's side (specs/010-coldbrew-own-sending US5): the first email's place in the sequence, the follow-up
        # marked sent, and the lead's timeline.
        await mirror.sent(session, enrollment, step.step_order, str(sent_run.id), now)
        following = await session.scalar(
            select(SequenceStep).where(SequenceStep.sequence_id == sequence.id, SequenceStep.step_order > step.step_order)
            .order_by(SequenceStep.step_order).limit(1)
        )  # fmt: skip
        if following is None:
            enrollment.status, enrollment.next_run_at = "completed", None
            await mirror.finished(session, enrollment)
        else:
            enrollment.next_step_order = following.step_order
            enrollment.next_run_at = next_send_time(sequence.schedule, now + timedelta(days=following.delay_days), rng)
        out.sent += 1
        if account.workspace_id in sent_by_ws:
            sent_by_ws[account.workspace_id] += 1
        await session.commit()
    return out


# ---------- Reading replies ----------

SPAM_NAMES = ("[gmail]/spam", "junk", "junk email", "junk e-mail", "spam", "bulk mail", "inbox.spam", "inbox.junk")


def _folders(imap: imaplib.IMAP4) -> list[str]:
    """INBOX and the spam folder, whatever this provider calls it."""
    found = ["INBOX"]
    status, rows = imap.list()
    if status != "OK":
        return found
    for raw in rows or []:
        line = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        name = line.rsplit(' "', 1)[-1].rstrip('"') if '"' in line else line.split()[-1]
        if "\\Junk" in line or name.lower() in SPAM_NAMES:
            found.append(name)
    return list(dict.fromkeys(found))


def fetch_recent(account: SenderAccount, password: str, since: datetime) -> list[tuple[str, bytes]]:
    """Emails in INBOX and spam since a date, read without marking them as read (BODY.PEEK)."""
    if account.imap_security == "ssl":
        imap = imaplib.IMAP4_SSL(account.imap_host, account.imap_port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_SECONDS)
    else:
        imap = imaplib.IMAP4(account.imap_host, account.imap_port, timeout=TIMEOUT_SECONDS)
        imap.starttls(ssl_context=ssl.create_default_context())
    out: list[tuple[str, bytes]] = []
    try:
        imap.login(account.imap_username, password)
        for folder in _folders(imap):
            status, _ = imap.select(f'"{folder}"', readonly=True)
            if status != "OK":
                continue
            status, data = imap.search(None, "SINCE", since.strftime("%d-%b-%Y"))
            if status != "OK" or not data or not data[0]:
                continue
            for num in data[0].split()[-READ_LIMIT:]:
                status, parts = imap.fetch(num, "(BODY.PEEK[])")
                if status == "OK":
                    for part in parts:
                        if isinstance(part, tuple) and len(part) > 1:
                            out.append((folder, part[1]))
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass
    return out


@dataclass
class ReadSummary:
    read: int = 0
    recorded: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    tagged: int = 0  # replies the AI tagged this pass (specs/003-master-inbox)


async def _match(session: AsyncSession, account: SenderAccount, inbound) -> tuple[Enrollment | None, Lead | None]:
    """The campaign and lead an incoming email belongs to: by the email it answers (its Message-ID is ours), else by
    the address (the bounced one, or the sender's). Anything else (warm-up mail, newsletters) belongs to nobody."""
    if inbound.refers_to:
        run = await session.scalar(select(StepRun).where(StepRun.message_id.in_(inbound.refers_to), StepRun.status == "sent").limit(1))
        if run is not None:
            enrollment = await session.get(Enrollment, run.enrollment_id)
            return enrollment, (await session.get(Lead, enrollment.lead_id)) if enrollment else None
        # An answer someone sent from the Master Inbox (specs/003-master-inbox): the same conversation.
        from models import Conversation, InboxMessage

        enrollment_id = await session.scalar(
            select(Conversation.enrollment_id).join(InboxMessage, InboxMessage.conversation_id == Conversation.id)
            .where(InboxMessage.message_id.in_(inbound.refers_to), InboxMessage.kind == "answer", Conversation.workspace_id == account.workspace_id)
            .limit(1)
        )  # fmt: skip
        if enrollment_id is not None:
            enrollment = await session.get(Enrollment, enrollment_id)
            return enrollment, (await session.get(Lead, enrollment.lead_id)) if enrollment else None
    address = inbound.failed_recipient if inbound.type == "bounce" else inbound.from_email
    if not address:
        return None, None
    row = (await session.execute(
        select(Enrollment, Lead).join(Lead, Lead.id == Enrollment.lead_id)
        .where(Enrollment.workspace_id == account.workspace_id, func.lower(Lead.email) == address.lower())
        .order_by(Enrollment.created_at.desc()).limit(1)
    )).first()  # fmt: skip
    return (row[0], row[1]) if row else (None, None)


async def read_inboxes(
    session: AsyncSession,
    now: datetime | None = None,
    fetch: Callable[[SenderAccount, str, datetime], list[tuple[str, bytes]]] = fetch_recent,
    alert: Callable[[Lead], Any] | None = None,
    warmup_markers: list[str] | None = None,
    tag: Callable[[str, str], Any] | None = None,
) -> ReadSummary:
    """One inbox tick: every mailbox with IMAP, inbox and spam. Each matched email is stored once (by mailbox and
    Message-ID); the database trigger stops the lead's campaigns on a reply, bounce or unsubscribe, and a new reply
    emails the team."""
    from services import inbox, subsequences  # both send through this module

    now = now or datetime.now(UTC)
    alert = alert or notify.reply_received
    out = ReadSummary()
    vault = Vault(session)
    to_tag: list[inbox.Untagged] = []
    accounts = list(await session.scalars(select(SenderAccount).where(SenderAccount.imap_host.is_not(None), SenderAccount.status != "paused")))
    for account in accounts:
        password = await vault.read(account.imap_secret_id)
        if not password:
            continue
        try:
            raw = await asyncio.to_thread(fetch, account, password, now - timedelta(days=READ_DAYS))
        except Exception as exc:  # noqa: BLE001 - one mailbox failing never stops the others
            out.failed.append(f"{account.from_email}: {exc.__class__.__name__}")
            continue
        for folder, data in raw:
            out.read += 1
            msg = email.message_from_bytes(data, policy=email.policy.default)
            inbound = classify(msg, now, warmup_markers)  # warm-up mail comes back as None
            if inbound is None or inbound.from_email == account.from_email.lower():
                continue
            enrollment, lead = await _match(session, account, inbound)
            if lead is None:
                continue
            whole = full_text(msg)  # kept for the Master Inbox (specs/003-master-inbox FR-004)
            new = await session.scalar(
                insert(InboundEvent).values(
                    workspace_id=account.workspace_id, sender_account_id=account.id, enrollment_id=enrollment.id if enrollment else None,
                    lead_id=lead.id, type=inbound.type, message_id=inbound.message_id,
                    in_reply_to=inbound.refers_to[0] if inbound.refers_to else None, from_email=inbound.from_email,
                    subject=inbound.subject[:500], snippet=inbound.snippet, folder=folder, received_at=inbound.received_at,
                    body=whole.body, quoted=whole.quoted, has_attachments=whole.has_attachments, truncated=whole.truncated,
                ).on_conflict_do_nothing(index_elements=[InboundEvent.sender_account_id, InboundEvent.message_id]).returning(InboundEvent.id)
            )  # fmt: skip
            await session.commit()
            if new is None:
                continue
            if enrollment is not None:  # the Master Inbox's conversation (specs/003-master-inbox)
                conversation_id = await inbox.record_event(session, enrollment, new, inbound.type, inbound.received_at)
                if inbound.type == "reply" and conversation_id is not None:
                    to_tag.append(inbox.Untagged(new, conversation_id, account.workspace_id, lead.id, enrollment.id, whole.body, inbound.refers_to))
                    # A phrase in the reply starts the campaign's subsequences on it (specs/004-sequence-variants).
                    await subsequences.on_reply(session, enrollment, new, whole.body, now)
                elif inbound.type == "auto_reply" and conversation_id is not None:
                    await inbox.after_auto_tag(session, conversation_id, new, now)
            out.recorded[inbound.type] = out.recorded.get(inbound.type, 0) + 1
            sequence_id = enrollment.sequence_id if enrollment else None
            # Coldbrew's side (specs/010-coldbrew-own-sending): why the lead's emails stopped, on their first email and
            # timeline; a bounce notice is one more bounce in a row for the campaign. An auto-reply stops nothing.
            if enrollment is not None and inbound.type in mirror.STOPS:
                await mirror.stopped(session, enrollment.id, inbound.type, str(new), inbound.received_at)
                if inbound.type == "bounce":
                    await bounced(session, sequence_id)
                await session.commit()
            if inbound.type == "bounce":
                await BounceRepo(session).add("email", inbound.failed_recipient or lead.email or "", "delivery_notice",
                                              detail=inbound.snippet, sequence_id=sequence_id, lead_id=lead.id)  # fmt: skip
            elif inbound.type == "unsubscribe":
                await ExclusionRepo(session).add_unsubscribe(lead.email or inbound.from_email, "reply_classification", lead.id, sequence_id)
            # Outbound webhooks (specs/008-security-team): queued only, never sent from here.
            if (hook := WEBHOOK_EVENTS.get(inbound.type)) and enrollment is not None:
                await webhooks_out.lead_event(session, hook, enrollment.id, at=inbound.received_at, mailbox=account.from_email)
            if inbound.type == "reply":
                await stop_company(session, lead)
                await alert(lead)
    # Tags, after every mailbox is read: a reply is already in the inbox (Neutral) before the AI answers (FR-011).
    if to_tag:
        if tag is None:
            from config import get_settings
            from services.reply_tagger import default_tagger

            tag = default_tagger(get_settings())
        if tag is not None:
            out.tagged = await inbox.tag_replies(session, to_tag, tag)
        # The tag each reply ended with (the AI's, or Neutral) starts subsequences that allow automatic tags.
        for item in to_tag:
            await inbox.after_auto_tag(session, item.conversation_id, item.event_id, now)
    return out


async def stop_company(session: AsyncSession, lead: Lead) -> int:
    """A lead replied: in every campaign of the workspace set to "Stop the rest of the company when a lead replies",
    stop the other leads at the same company (specs/002-sending-rules FR-002). A free-mail domain is no company.
    Returns how many enrollments it stopped."""
    from services.own_rules import company_domain

    domain = company_domain(website=lead.website, domain=lead.domain, email=lead.email)
    if domain is None:
        return 0
    like = f"%{domain}"
    rows = (await session.execute(
        select(Enrollment, Lead).join(Lead, Lead.id == Enrollment.lead_id).join(Sequence, Sequence.id == Enrollment.sequence_id)
        .where(Enrollment.workspace_id == lead.workspace_id, Enrollment.status.in_(("active", "paused")), Sequence.stop_company.is_(True),
               Enrollment.lead_id != lead.id,
               or_(func.lower(Lead.email).like(like), func.lower(Lead.domain).like(like), func.lower(Lead.website).like(f"%{domain}%")))
        .with_for_update(of=Enrollment, skip_locked=True)
    )).all()  # fmt: skip
    stopped = 0
    for enrollment, colleague in rows:
        if company_domain(website=colleague.website, domain=colleague.domain, email=colleague.email) == domain:
            enrollment.status, enrollment.stop_reason, enrollment.next_run_at = "stopped", "company_replied", None
            stopped += 1
    await session.commit()
    return stopped
