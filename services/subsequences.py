"""A campaign's subsequences (specs/004-sequence-variants US3, research R3, R4): short follow-up branches started by a
trigger, sent in the lead's thread from the lead's mailbox, once per lead.

- triggers: on_tag (where a conversation's tag is set: a person's always counts, the AI's only when the subsequence
  allows it), on_reply (a phrase in a reply, from the inbox reader), and finishing without a reply (each send tick)
- sending: send_subsequences, in the same tick as own_sending.send_due and after it. A mailbox's daily limit and its
  gap between sends are shared: the gap check reads the mailbox's last sent step run, which a subsequence email is too.

Emails are recorded as eo_step_runs (step_id NULL, subsequence_id set), so the Master Inbox, Activity and reply
matching see them as they see campaign emails.
"""

import asyncio
import logging
import random
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from crud import BounceRepo, ExclusionRepo
from models import (
    Conversation, Enrollment, InboundEvent, InboxMessage, Lead, Persona, SenderAccount, SenderUsage, Sequence, StepRun, Subsequence,
    SubsequenceRun, SubsequenceStep,
)  # fmt: skip
from services.own_mail import MissingValue, Outgoing, build_message, in_window, next_send_time, render, reply_subject
from services.own_rules import address_keys
from services.vault import Vault

log = logging.getLogger("coldbrew.subsequences")
MAX_FAILURES = 3
RETRY_AFTER = timedelta(hours=1)
STOP_EVENTS = {"reply": "replied", "unsubscribe": "unsubscribed", "bounce": "bounced"}


@dataclass
class SubSummary:
    sent: int = 0
    stopped: int = 0
    waited: int = 0
    started: int = 0
    notes: list[str] = field(default_factory=list)


# ---------- Starting ----------


async def _start(session: AsyncSession, sub: Subsequence, enrollment: Enrollment, now: datetime, event_id: UUID | None = None) -> bool:
    """A run for this lead, unless they already ran it (FR-015). It starts no earlier than the thread's latest answer,
    so a lead whose mail server clock runs ahead doesn't look like they replied after it started."""
    first = await session.scalar(select(SubsequenceStep).where(SubsequenceStep.subsequence_id == sub.id, SubsequenceStep.step_order == 1))
    if first is None:
        return False
    latest = await session.scalar(select(func.max(InboundEvent.received_at)).where(InboundEvent.enrollment_id == enrollment.id))
    started = max(now, latest) if latest else now
    new = await session.scalar(
        insert(SubsequenceRun).values(
            workspace_id=enrollment.workspace_id, subsequence_id=sub.id, enrollment_id=enrollment.id, lead_id=enrollment.lead_id,
            trigger_event_id=event_id, status="active", next_step_order=1, next_run_at=started + timedelta(days=first.delay_days),
            started_at=started,
        ).on_conflict_do_nothing(index_elements=[SubsequenceRun.subsequence_id, SubsequenceRun.enrollment_id]).returning(SubsequenceRun.id)
    )  # fmt: skip
    await session.commit()
    return new is not None


def _open(sequence_id: UUID):
    """Subsequences that can start: active, in a campaign that isn't archived."""
    return (select(Subsequence).join(Sequence, Sequence.id == Subsequence.sequence_id)
            .where(Subsequence.sequence_id == sequence_id, Subsequence.status == "active", Sequence.status != "archived"))  # fmt: skip


async def on_tag(session: AsyncSession, conversation_id: UUID, tag: str, source: str, now: datetime | None = None) -> int:
    """A conversation's tag was set (source "person" or "auto"): start the campaign's subsequences on that tag. An
    automatic (AI) tag only starts the ones that allow it (FR-019, option C). Returns how many started."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        return 0
    enrollment = await session.get(Enrollment, conversation.enrollment_id)
    query = _open(conversation.sequence_id).where(Subsequence.trigger == "tag", Subsequence.tag == tag)
    if source != "person":
        query = query.where(Subsequence.ai_tags.is_(True))
    started = 0
    for sub in list(await session.scalars(query)):
        started += await _start(session, sub, enrollment, now or datetime.now(UTC))
    return started


def phrase_pattern(phrase: str) -> re.Pattern:
    """Whole words, any capitals, any spacing between them (FR-013)."""
    words = [re.escape(w) for w in phrase.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.IGNORECASE)


async def on_reply(session: AsyncSession, enrollment: Enrollment, event_id: UUID, text: str, now: datetime | None = None) -> int:
    """A new reply: start the campaign's subsequences whose phrase it contains. The reply that starts one never stops it."""
    started = 0
    for sub in list(await session.scalars(_open(enrollment.sequence_id).where(Subsequence.trigger == "phrase"))):
        if sub.phrase and phrase_pattern(sub.phrase).search(text or ""):
            started += await _start(session, sub, enrollment, now or datetime.now(UTC), event_id)
    return started


async def _start_no_reply(session: AsyncSession, now: datetime) -> int:
    """Leads who finished a campaign with a "no reply" subsequence and didn't answer within its first delay."""
    started = 0
    subs = list(await session.scalars(
        select(Subsequence).join(Sequence, Sequence.id == Subsequence.sequence_id)
        .where(Subsequence.trigger == "no_reply", Subsequence.status == "active", Sequence.status == "active")
    ))  # fmt: skip
    for sub in subs:
        first = await session.scalar(select(SubsequenceStep).where(SubsequenceStep.subsequence_id == sub.id, SubsequenceStep.step_order == 1))
        if first is None:
            continue
        last_sent = (select(func.max(StepRun.ran_at)).where(StepRun.enrollment_id == Enrollment.id, StepRun.status == "sent",
                                                           StepRun.subsequence_id.is_(None)).scalar_subquery())  # fmt: skip
        answered = exists().where(InboundEvent.enrollment_id == Enrollment.id, InboundEvent.type.in_(("reply", "unsubscribe", "bounce")))
        ran = exists().where(SubsequenceRun.subsequence_id == sub.id, SubsequenceRun.enrollment_id == Enrollment.id)
        due = list(await session.scalars(
            select(Enrollment).where(Enrollment.sequence_id == sub.sequence_id, Enrollment.status == "completed", ~answered, ~ran,
                                     last_sent <= now - timedelta(days=first.delay_days))
        ))  # fmt: skip
        for enrollment in due:
            # Its delay is already behind it: the first email is due now.
            new = await session.scalar(
                insert(SubsequenceRun).values(
                    workspace_id=enrollment.workspace_id, subsequence_id=sub.id, enrollment_id=enrollment.id, lead_id=enrollment.lead_id,
                    status="active", next_step_order=1, next_run_at=now, started_at=now,
                ).on_conflict_do_nothing(index_elements=[SubsequenceRun.subsequence_id, SubsequenceRun.enrollment_id]).returning(SubsequenceRun.id)
            )  # fmt: skip
            started += new is not None
        await session.commit()
    return started


# ---------- Sending ----------


async def _stop(session: AsyncSession, run: SubsequenceRun, reason: str, out: SubSummary) -> None:
    run.status, run.stop_reason, run.next_run_at = "stopped", reason, None
    await session.commit()
    out.stopped += 1


async def _thread(session: AsyncSession, enrollment: Enrollment) -> tuple[str, str | None, list[str]]:
    """(subject, In-Reply-To, References) for an email in the lead's thread: "Re:" the first email's subject, pointing at
    the thread's latest message (the lead's or ours), the first email first in References."""
    first = await session.scalar(select(StepRun).where(StepRun.enrollment_id == enrollment.id, StepRun.status == "sent")
                                 .order_by(StepRun.ran_at).limit(1))  # fmt: skip
    candidates: list[tuple[datetime, str]] = []
    run = await session.scalar(select(StepRun).where(StepRun.enrollment_id == enrollment.id, StepRun.status == "sent", StepRun.message_id.is_not(None))
                               .order_by(StepRun.ran_at.desc()).limit(1))  # fmt: skip
    if run is not None:
        candidates.append((run.ran_at, run.message_id))
    event = await session.scalar(select(InboundEvent).where(InboundEvent.enrollment_id == enrollment.id, InboundEvent.type.in_(("reply", "auto_reply", "unsubscribe")))
                                 .order_by(InboundEvent.received_at.desc()).limit(1))  # fmt: skip
    if event is not None:
        candidates.append((event.received_at, event.message_id))
    answer = await session.scalar(select(InboxMessage).join(Conversation, Conversation.id == InboxMessage.conversation_id)
                                  .where(Conversation.enrollment_id == enrollment.id, InboxMessage.kind == "answer")
                                  .order_by(InboxMessage.sent_at.desc()).limit(1))  # fmt: skip
    if answer is not None:
        candidates.append((answer.sent_at, answer.message_id))
    latest = max(candidates)[1] if candidates else None
    references = list(dict.fromkeys(filter(None, [enrollment.thread_message_id, latest])))
    return reply_subject(first.subject if first else ""), latest, references


async def _stop_reason(session: AsyncSession, run: SubsequenceRun, sub: Subsequence) -> str | None:
    """A reply (unless it keeps going), an unsubscribe or a bounce from the lead since it started; not the trigger."""
    kinds = ["unsubscribe", "bounce"] + ([] if sub.continue_on_reply else ["reply"])
    query = select(InboundEvent.type).where(InboundEvent.enrollment_id == run.enrollment_id, InboundEvent.type.in_(kinds),
                                            InboundEvent.received_at > run.started_at)  # fmt: skip
    if run.trigger_event_id is not None:
        query = query.where(InboundEvent.id != run.trigger_event_id)
    found = set(await session.scalars(query))
    for kind in ("unsubscribe", "bounce", "reply"):  # the strongest reason first
        if kind in found:
            return STOP_EVENTS[kind]
    return None


async def send_subsequences(session: AsyncSession, live: bool, now: datetime | None = None, deliver: Any = None,
                            rng: random.Random | None = None) -> SubSummary:  # fmt: skip
    """One pass over due subsequence emails (research R3): wait while the campaign, the subsequence or the mailbox can't
    send (paused, full for the day, inside its gap, outside the window); stop on a reply, unsubscribe, bounce, either
    list or a removed mailbox; otherwise send in the thread from the lead's own mailbox. At most one email per mailbox
    per pass, and none from a mailbox that just sent a campaign step (the shared gap). Nothing is sent unless live."""
    from services.own_sending import _usage_today, _values, smtp_send, spun, unsubscribe_link
    from services.own_settings import DEFAULTS as SETTINGS_DEFAULTS, load_all as load_settings

    now = now or datetime.now(UTC)
    rng = rng or random.Random()
    deliver = deliver or smtp_send
    out = SubSummary()
    out.started = await _start_no_reply(session, now)
    rows = (await session.execute(
        select(SubsequenceRun, Subsequence, Sequence, Enrollment)
        .join(Subsequence, Subsequence.id == SubsequenceRun.subsequence_id).join(Sequence, Sequence.id == Subsequence.sequence_id)
        .join(Enrollment, Enrollment.id == SubsequenceRun.enrollment_id)
        .where(SubsequenceRun.status == "active", SubsequenceRun.next_run_at.is_not(None), SubsequenceRun.next_run_at <= now)
        .order_by(SubsequenceRun.next_run_at).limit(200)
    )).all()  # fmt: skip
    if not rows:
        return out
    settings = await load_settings(session)
    is_excluded = await ExclusionRepo(session).matcher()
    is_bounced = await BounceRepo(session).matcher()
    vault = Vault(session)
    used: set[UUID] = set()
    # A mailbox that can't send this pass (paused, full, inside its gap) is decided once; its other runs wait at once.
    blocked: set[UUID] = set()
    today = now.date()
    for run, sub, sequence, enrollment in rows:
        if sub.status != "active" or sequence.status != "active":
            out.waited += 1
            continue
        if enrollment.sender_account_id in blocked or enrollment.sender_account_id in used:
            out.waited += 1
            continue
        account = await session.get(SenderAccount, enrollment.sender_account_id) if enrollment.sender_account_id else None
        if account is None:
            await _stop(session, run, "mailbox_removed", out)
            continue
        s = settings.get(account.workspace_id, SETTINGS_DEFAULTS)
        lo, hi = (sequence.min_gap_minutes, sequence.max_gap_minutes) if sequence.min_gap_minutes else (s.min_gap_minutes, s.max_gap_minutes)
        last = await session.scalar(select(func.max(StepRun.ran_at)).where(StepRun.sender_account_id == account.id, StepRun.status == "sent"))
        if (account.status != "ok" or account.pool != "sending" or s.sending_paused or not live
                or await _usage_today(session, account.id, today) >= account.daily_limit
                or (last is not None and now - last < timedelta(minutes=rng.uniform(lo, hi)))):  # fmt: skip
            blocked.add(account.id)
            out.waited += 1
            continue
        lead = await session.get(Lead, enrollment.lead_id)
        if lead is None or not lead.email:
            await _stop(session, run, "failed", out)
            continue
        if reason := await _stop_reason(session, run, sub):
            await _stop(session, run, reason, out)
            continue
        keys = address_keys(lead.email, lead.domain)
        if is_excluded(keys):
            await _stop(session, run, "do_not_contact", out)
            continue
        if is_bounced(keys):
            await _stop(session, run, "bounce_list", out)
            continue
        if not in_window(sequence.schedule, now):
            run.next_run_at = next_send_time(sequence.schedule, now, rng)
            await session.commit()
            out.waited += 1
            continue
        step = await session.scalar(select(SubsequenceStep).where(SubsequenceStep.subsequence_id == sub.id, SubsequenceStep.step_order == run.next_step_order))
        if step is None:
            run.status, run.next_run_at = "completed", None
            await session.commit()
            continue

        persona = await session.get(Persona, account.persona_id) if account.persona_id else None
        values = await _values(session, lead, enrollment, account, persona)
        try:
            body = render(spun(step.body, rng), values)
        except MissingValue as missing:
            session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, sender_account_id=account.id,
                                status="skipped", subsequence_id=sub.id, subsequence_step=step.step_order,
                                error=f"{sub.name}, email {step.step_order} uses {{{{{missing.name}}}}}, which is empty for this lead."))  # fmt: skip
            await _stop(session, run, "failed", out)
            continue
        subject, in_reply_to, references = await _thread(session, enrollment)
        link = unsubscribe_link(sequence, SimpleNamespace(step_order=0), enrollment)  # never "the first email"
        outgoing = Outgoing(from_name=values["senderName"], from_email=account.from_email, to_email=lead.email, subject=subject, body=body,
                            signature=values["signature"], in_reply_to=in_reply_to, references=references or None,
                            unsubscribe_url=link, unsubscribe_text=sequence.unsubscribe_text, one_click_url=f"{link}/one-click" if link else None,
                            to_name=f"{lead.first_name} {lead.last_name}".strip() if sequence.include_recipient_name else "")  # fmt: skip
        message, message_id = build_message(outgoing)
        used.add(account.id)
        try:
            password = await vault.read(account.smtp_secret_id)
            if not password:
                raise RuntimeError("No saved password")
            await asyncio.to_thread(deliver, account, password, message)
        except Exception as exc:  # noqa: BLE001 - recorded, retried, never fatal for the pass
            # Earlier failed attempts, counted before this one is added (see own_sending.send_due), plus this one.
            failures = int(await session.scalar(select(func.count()).select_from(StepRun).where(
                StepRun.enrollment_id == enrollment.id, StepRun.subsequence_id == sub.id, StepRun.subsequence_step == step.step_order,
                StepRun.status == "failed")) or 0) + 1  # fmt: skip
            session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, sender_account_id=account.id,
                                status="failed", subject=subject, body=body, error=str(exc)[:500] or exc.__class__.__name__,
                                subsequence_id=sub.id, subsequence_step=step.step_order))  # fmt: skip
            if failures >= MAX_FAILURES:
                await _stop(session, run, "failed", out)
            else:
                run.next_run_at = now + RETRY_AFTER
                await session.commit()
            continue
        session.add(StepRun(workspace_id=enrollment.workspace_id, ran_at=now, enrollment_id=enrollment.id, sender_account_id=account.id,
                            status="sent", message_id=message_id, subject=subject, body=body, subsequence_id=sub.id,
                            subsequence_step=step.step_order))  # fmt: skip
        await session.execute(
            insert(SenderUsage).values(sender_account_id=account.id, day=today, sent=1)
            .on_conflict_do_update(index_elements=[SenderUsage.sender_account_id, SenderUsage.day], set_={"sent": SenderUsage.sent + 1})
        )  # fmt: skip
        from services.own_sending import delivered

        await delivered(session, enrollment.sequence_id)  # a sent email ends the campaign's bounces in a row
        following = await session.scalar(select(SubsequenceStep).where(SubsequenceStep.subsequence_id == sub.id,
                                                                       SubsequenceStep.step_order == step.step_order + 1))  # fmt: skip
        if following is None:
            run.status, run.next_run_at = "completed", None
        else:
            run.next_step_order = following.step_order
            run.next_run_at = now + timedelta(days=following.delay_days)
        await session.commit()
        out.sent += 1
    return out
