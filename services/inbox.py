"""The sending dashboard's Master Inbox (specs/003-master-inbox): one conversation per lead in a campaign.

- record: the inbox reader keeps each conversation up to date as answers arrive (services/own_sending.read_inboxes)
- list: the conversations a workspace sees, by view (Smart, Non-warmup, All), filter and search, and the warm-up section
- thread: every message of one conversation, oldest first, with its header and what may be done with it
- answer: a reply from the mailbox the lead was emailed from, in the same thread
- forward: a message sent on to any address from the conversation's mailbox
- housekeeping: read / unread, archive, tag, unsubscribe, remove from the blacklist

routers/inbox.py serves this. Queries are written out in SQL (with the schema this database uses, models.OUTREACH_SCHEMA)
because each row needs its conversation's latest message across three tables.
"""

import asyncio
import logging
import re
import smtplib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime, parseaddr
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from crud import ExclusionRepo, ProviderCallRepo, excluded
from models import (
    OUTREACH_SCHEMA, Bounce, Conversation, Enrollment, Exclusion, InboundEvent, InboxMessage, Lead, Persona, SenderAccount, SenderUsage,
    Sequence, SequenceStep, StepRun, User,
)  # fmt: skip
from services.own_mail import Outgoing, build_message, reply_subject
from services.own_rules import address_keys
from services.vault import Vault

log = logging.getLogger("coldbrew.inbox")

# What an answer's type tags the conversation automatically; None keeps the tag (a bounce).
AUTO_TAG = {"reply": "neutral", "auto_reply": "out_of_office", "unsubscribe": "unsubscribe"}
VIEWS = ("smart", "nonwarmup", "all")


def _t(table: str) -> str:
    return f'"{OUTREACH_SCHEMA}"."{table}"'


# ---------- record (the inbox reader) ----------


async def record_event(session: AsyncSession, enrollment: Enrollment, event_id: UUID, kind: str, at: datetime) -> UUID | None:
    """A new answer was recorded for `enrollment`: create or bump its conversation (data-model "State changes"). It is
    unread and unarchived again; the times only move forward; an automatic tag follows the newest answer unless a
    person set the tag. A delay notice ("deferred") isn't from the lead: no conversation. Returns the conversation id."""
    if kind == "deferred":
        return None
    tag = AUTO_TAG.get(kind)
    c = Conversation.__table__
    stmt = insert(c).values(
        workspace_id=enrollment.workspace_id, enrollment_id=enrollment.id, lead_id=enrollment.lead_id, sequence_id=enrollment.sequence_id,
        tag=tag, tag_source="auto" if tag else None, tag_event_id=event_id if tag else None,
        last_message_at=at, last_inbound_at=at, last_reply_at=at if kind == "reply" else None,
    )  # fmt: skip
    new = stmt.excluded
    keeps_tag = (c.c.tag_source == "person") | (new.tag.is_(None)) | (c.c.last_inbound_at > new.last_inbound_at)
    stmt = stmt.on_conflict_do_update(
        index_elements=[c.c.enrollment_id],
        set_={
            "last_message_at": func.greatest(c.c.last_message_at, new.last_message_at),
            "last_inbound_at": func.greatest(c.c.last_inbound_at, new.last_inbound_at),
            "last_reply_at": func.greatest(c.c.last_reply_at, new.last_reply_at),
            "read_at": None,
            "archived_at": None,
            "tag": case((keeps_tag, c.c.tag), else_=new.tag),
            "tag_source": case((keeps_tag, c.c.tag_source), else_=new.tag_source),
            "tag_event_id": case((keeps_tag, c.c.tag_event_id), else_=new.tag_event_id),
            "updated_at": func.now(),
        },
    ).returning(c.c.id)
    conversation_id = await session.scalar(stmt)
    await session.commit()
    return conversation_id


# ---------- list ----------


def _messages(alias: str) -> str:
    """The conversation's messages (sent steps, the lead's answers, answers from the inbox) for a LATERAL subquery on
    conversation `alias`: at, kind, type, subject, text. Forwards and delay notices aren't part of the thread."""
    return f"""
        select r.ran_at as at, 'sent' as kind, null::text as type, r.subject, left(r.body, 400) as text
          from {_t("eo_step_runs")} r where r.enrollment_id = {alias}.enrollment_id and r.status = 'sent'
        union all
        select ev.received_at, 'received', ev.type, ev.subject, ev.snippet
          from {_t("eo_inbound_events")} ev where ev.enrollment_id = {alias}.enrollment_id and ev.type <> 'deferred'
        union all
        select m.sent_at, 'answer', null, m.subject, left(m.body, 400)
          from {_t("eo_inbox_messages")} m where m.conversation_id = {alias}.id and m.kind = 'answer'
    """


SMART = ("c.last_reply_at is not null and coalesce(c.tag, '') not in ('out_of_office', 'unsubscribe') "
         "and (c.handled_at is null or c.handled_at < c.last_reply_at)")  # fmt: skip


def _like(q: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%"


@dataclass
class Filters:
    view: str = "smart"
    unread: bool = False
    archived: bool = False
    campaign_id: UUID | None = None
    mailbox_id: UUID | None = None
    tag: str | None = None
    q: str = ""


def _where(f: Filters, params: dict[str, Any]) -> str:
    parts = ["c.workspace_id = :ws", "c.archived_at is not null" if f.archived else "c.archived_at is null"]
    if f.view == "smart":
        parts.append(SMART)
    if f.unread:
        parts.append("c.read_at is null")
    if f.campaign_id:
        parts.append("c.sequence_id = :campaign")
        params["campaign"] = f.campaign_id
    if f.mailbox_id:
        parts.append("e.sender_account_id = :mailbox")
        params["mailbox"] = f.mailbox_id
    if f.tag:
        parts.append("c.tag = :tag")
        params["tag"] = f.tag
    if f.q.strip():
        params["q"] = _like(f.q)
        parts.append(f"""(
            trim(coalesce(l.first_name, '') || ' ' || coalesce(l.last_name, '')) ilike :q or coalesce(l.company, '') ilike :q
            or coalesce(l.email, '') ilike :q
            or c.enrollment_id in (select ev.enrollment_id from {_t("eo_inbound_events")} ev where ev.workspace_id = :ws
                                   and ev.enrollment_id is not null
                                   and (ev.snippet ilike :q or coalesce(ev.body, '') ilike :q or ev.subject ilike :q))
            or c.id in (select m.conversation_id from {_t("eo_inbox_messages")} m where m.workspace_id = :ws
                        and (m.body ilike :q or m.subject ilike :q))
        )""")  # fmt: skip
    return " and ".join(parts)


ROW_SELECT = f"""
    select c.id, c.tag, c.tag_source, c.read_at, c.archived_at, c.handled_at, c.last_message_at, c.last_reply_at,
           c.enrollment_id, c.sequence_id, c.lead_id,
           l.first_name, l.last_name, l.email as lead_email, l.company,
           s.name as campaign_name, a.id as mailbox_id, a.from_email as mailbox_email,
           counted.n as message_count, latest.kind as latest_kind, latest.type as latest_type,
           latest.subject as latest_subject, latest.text as latest_text
    from {_t("eo_conversations")} c
    join {_t("eo_enrollments")} e on e.id = c.enrollment_id
    join {_t("eo_leads")} l on l.id = c.lead_id
    join {_t("eo_sequences")} s on s.id = c.sequence_id
    left join {_t("eo_sender_accounts")} a on a.id = e.sender_account_id
    left join lateral (select count(*) as n from ({_messages("c")}) msgs) counted on true
    left join lateral (select * from ({_messages("c")}) msgs order by msgs.at desc limit 1) latest on true
"""


def _snippet(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()[:280]


def row_out(r: Any) -> dict[str, Any]:
    """One conversation as contracts/api.md's ConversationRow (snake_case; the router's model makes it camelCase)."""
    handled = r.handled_at is not None and (r.last_reply_at is None or r.handled_at >= r.last_reply_at)
    return {
        "id": r.id,
        "lead": {"id": r.lead_id, "name": " ".join(p for p in (r.first_name, r.last_name) if p) or (r.lead_email or ""),
                 "email": r.lead_email or "", "company": r.company or ""},
        "campaign": {"id": r.sequence_id, "name": r.campaign_name},
        "mailbox": {"id": r.mailbox_id, "email": r.mailbox_email} if r.mailbox_id else None,
        "tag": r.tag,
        "tag_source": r.tag_source,
        "message_count": int(r.message_count or 0),
        "last_message_at": r.last_message_at,
        "subject": r.latest_subject or "",
        "snippet": _snippet(r.latest_text),
        "latest_kind": r.latest_kind or "received",
        "latest_type": r.latest_type,
        "unread": r.read_at is None,
        "archived": r.archived_at is not None,
        "handled": handled,
    }  # fmt: skip


async def counts(session: AsyncSession, workspace_id: UUID) -> dict[str, int]:
    """Smart and unread, whatever the filters: the nav badge and the view tabs."""
    row = (await session.execute(text(f"""
        select count(*) filter (where {SMART}) as smart, count(*) filter (where c.read_at is null) as unread
        from {_t("eo_conversations")} c where c.workspace_id = :ws and c.archived_at is null
    """), {"ws": workspace_id})).one()  # fmt: skip
    return {"smart": int(row.smart), "unread": int(row.unread)}


async def list_conversations(session: AsyncSession, workspace_id: UUID, f: Filters, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Newest first (FR-001, FR-002); every filter combines with AND; only this workspace's (FR-003)."""
    params: dict[str, Any] = {"ws": workspace_id, "limit": limit, "offset": offset}
    where = _where(f, params)
    joins = f"""from {_t("eo_conversations")} c join {_t("eo_enrollments")} e on e.id = c.enrollment_id
                join {_t("eo_leads")} l on l.id = c.lead_id"""
    # The page's ids and the total in one pass over the matches, then each row's latest message and message count for
    # those ids only, not for every match.
    page = (await session.execute(text(
        f"select c.id, count(*) over () as total {joins} where {where} order by c.last_message_at desc, c.id limit :limit offset :offset"
    ), params)).all()  # fmt: skip
    if page:
        total = int(page[0].total)
    else:  # past the last page (or nothing matches): count on its own
        total = int(await session.scalar(text(f"select count(*) {joins} where {where}"), params) or 0) if offset else 0
    ids = [r.id for r in page]
    rows = (await session.execute(text(f"{ROW_SELECT} where c.id = any(:ids) order by c.last_message_at desc, c.id"),
                                  {"ids": ids})).all() if ids else []  # fmt: skip
    return {"items": [row_out(r) for r in rows], "total": total, "counts": await counts(session, workspace_id)}


async def conversation_row(session: AsyncSession, workspace_id: UUID, conversation_id: UUID) -> dict[str, Any] | None:
    r = (await session.execute(text(f"{ROW_SELECT} where c.workspace_id = :ws and c.id = :id"), {"ws": workspace_id, "id": conversation_id})).first()
    return row_out(r) if r else None


async def warmup_messages(session: AsyncSession, workspace_id: UUID, limit: int = 50) -> list[dict[str, Any]]:
    """The All view's warm-up section: Coldbrew's own warmer's mail between the workspace's mailboxes (research R8)."""
    rows = (await session.execute(text(f"""
        select w.id, fa.from_email as from_email, ta.from_email as to_email, w.subject, w.sent_at, w.landed_in
        from {_t("eo_warmup_messages")} w
        join {_t("eo_sender_accounts")} fa on fa.id = w.from_account_id
        join {_t("eo_sender_accounts")} ta on ta.id = w.to_account_id
        where w.workspace_id = :ws order by w.sent_at desc limit :limit
    """), {"ws": workspace_id, "limit": limit})).all()  # fmt: skip
    return [{"id": r.id, "from": r.from_email, "to": r.to_email, "subject": r.subject, "sent_at": r.sent_at, "landed_in": r.landed_in}
            for r in rows]  # fmt: skip


# ---------- tagging (after a read pass) ----------

MAX_TAGS_PER_PASS = 100
TAG_ACTION = "Tag replies"  # the Usage page's name for these Claude calls


@dataclass
class Untagged:
    """A reply the inbox reader just recorded, waiting for the AI's tag."""

    event_id: UUID
    conversation_id: UUID
    workspace_id: UUID
    lead_id: UUID
    enrollment_id: UUID
    reply_text: str
    refers_to: list[str]


async def _answered_text(session: AsyncSession, item: Untagged) -> str:
    """The email the reply answers: the one it points at (a step or an answer from the inbox), else the lead's latest."""
    if item.refers_to:
        run = await session.scalar(select(StepRun.body).where(StepRun.message_id.in_(item.refers_to), StepRun.status == "sent").limit(1))
        if run is not None:
            return run
        answered = await session.scalar(select(InboxMessage.body).where(InboxMessage.message_id.in_(item.refers_to)).limit(1))
        if answered is not None:
            return answered
    latest = await session.scalar(select(StepRun.body).where(StepRun.enrollment_id == item.enrollment_id, StepRun.status == "sent")
                                  .order_by(StepRun.ran_at.desc()).limit(1))  # fmt: skip
    return latest or ""


async def tag_replies(session: AsyncSession, items: list[Untagged], tag: Callable[[str, str], Awaitable[Any]]) -> int:
    """Ask the AI for each new reply's tag (FR-011). Its answer is kept only while the conversation's tag is still the
    automatic one from this reply (a person's tag, or a newer reply's, wins). Every call goes on the usage ledger, once
    per reply. One failing never stops the others. Returns how many were tagged."""
    from services.claude import cost_usd
    from services.reply_tagger import TagResult

    if len(items) > MAX_TAGS_PER_PASS:
        log.warning("%d replies to tag this pass; %d stay Neutral", len(items), len(items) - MAX_TAGS_PER_PASS)
    tagged = 0
    for item in items[:MAX_TAGS_PER_PASS]:
        try:
            result = await tag(item.reply_text, await _answered_text(session, item))
        except Exception as exc:  # noqa: BLE001 - a tagger that breaks leaves the reply Neutral
            result = TagResult("neutral", "unknown", error=f"The tagger failed: {exc.__class__.__name__}")
        await session.execute(
            update(Conversation)
            .where(Conversation.id == item.conversation_id, Conversation.tag_source == "auto", Conversation.tag_event_id == item.event_id)
            .values(tag=result.tag if result.error is None else "neutral", updated_at=func.now())
        )  # fmt: skip
        await session.commit()
        await ProviderCallRepo(session).record(
            item.workspace_id, "claude", "messages", "failed" if result.error else "succeeded", key=f"reply-tag:{item.event_id}",
            lead_id=item.lead_id, cost_usd=cost_usd(result.model, result.input_tokens, result.output_tokens), action=TAG_ACTION,
            model=result.model, input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        )  # fmt: skip
        tagged += result.error is None
    return tagged


# ---------- thread ----------


class InboxError(Exception):
    """Why something can't be done, as the sentence a person sees (contracts/api.md), with its HTTP status."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


STOP_LABEL = {
    "replied": "replied", "bounced": "bounced", "unsubscribed": "unsubscribed", "company_replied": "someone at the company replied",
    "do_not_contact": "on the do-not-contact list", "bounce_list": "on the bounce list", "auto_reply": "auto-reply",
}  # fmt: skip
SOURCE_LABEL = {"unsubscribe_link": "Unsubscribe link", "reply_classification": "Reply classification", "manual": "Added by hand",
                "master_inbox": "Master Inbox"}  # fmt: skip
REASON_TEXT = {"unsubscribed": "Unsubscribed", "do_not_contact": "Asked not to be contacted", "current_client": "Current client",
               "past_client": "Past client", "competitor": "Competitor", "other": "Other"}  # fmt: skip


def lead_status(enrollment: Enrollment) -> str:
    if enrollment.status == "stopped":
        reason = enrollment.stop_reason or ""
        return f"Stopped: {STOP_LABEL.get(reason, reason.replace('_', ' ') or 'by hand')}"
    return {"active": "Active", "paused": "Paused", "completed": "Finished"}.get(enrollment.status, enrollment.status.title())


@dataclass
class Loaded:
    conversation: Conversation
    enrollment: Enrollment
    lead: Lead
    sequence: Sequence
    account: SenderAccount | None


async def load(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, lock: bool = False) -> Loaded:
    """One conversation of this workspace, with what it belongs to; 404 otherwise (FR-003)."""
    query = select(Conversation).where(Conversation.id == conversation_id, Conversation.workspace_id == workspace_id)
    conversation = await session.scalar(query.with_for_update() if lock else query)
    if conversation is None:
        raise InboxError(404, "Conversation not found.")
    enrollment = await session.get(Enrollment, conversation.enrollment_id)
    lead = await session.get(Lead, conversation.lead_id)
    sequence = await session.get(Sequence, conversation.sequence_id)
    account = await session.get(SenderAccount, enrollment.sender_account_id) if enrollment and enrollment.sender_account_id else None
    return Loaded(conversation, enrollment, lead, sequence, account)  # type: ignore[arg-type]


async def _lists(session: AsyncSession, lead: Lead) -> tuple[Exclusion | None, Bounce | None]:
    keys = address_keys(lead.email, lead.domain) if lead.email else []
    if not keys:
        return None, None
    hit = await excluded(session, keys)
    bounced = await session.scalar(select(Bounce).where(tuple_(Bounce.key_type, Bounce.key_value).in_(keys)).limit(1))
    return hit, bounced


async def _latest_from_lead(session: AsyncSession, enrollment_id: UUID) -> InboundEvent | None:
    return await session.scalar(
        select(InboundEvent).where(InboundEvent.enrollment_id == enrollment_id, InboundEvent.type.in_(("reply", "auto_reply", "unsubscribe")))
        .order_by(InboundEvent.received_at.desc()).limit(1)
    )  # fmt: skip


def _cant_send(account: SenderAccount | None) -> str | None:
    """Why the conversation's mailbox can't send, or None."""
    if account is None:
        return "The mailbox this lead was emailed from has been removed."
    why = {"paused": "paused", "failed": "its connection test failed", "untested": "its connection hasn't been tested"}.get(account.status)
    if why is None and account.smtp_secret_id is None:
        why = "no password saved"
    return f"{account.from_email} can't send right now ({why}). Fix it on Sending accounts." if why else None


async def answer_block(session: AsyncSession, x: Loaded) -> str | None:
    """Why an answer can't go (FR-009), or None: the mailbox is gone, nothing to answer yet, the mailbox can't send,
    or the address is on either list."""
    reason = _cant_send(x.account)
    if x.account is None:
        return reason
    if await _latest_from_lead(session, x.enrollment.id) is None:
        return "This conversation has no message from the lead to answer yet."
    if reason:
        return reason
    hit, bounced = await _lists(session, x.lead)
    if hit is not None:
        why = ", ".join(filter(None, (REASON_TEXT.get(hit.reason, hit.reason), SOURCE_LABEL.get(hit.source or ""))))
        return f"{x.lead.email} is on the do-not-contact list ({why})."
    if bounced is not None:
        return f"{x.lead.email} is on the bounce list ({bounced.detail or bounced.key_value})."
    return None


async def _names(session: AsyncSession, ids: set[UUID | None]) -> dict[UUID, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {u.id: u.name or u.email for u in await session.scalars(select(User).where(User.id.in_(wanted)))}


def _message(id: UUID, kind: str, at: datetime, sender: str, to: str, subject: str, body: str, *, type: str | None = None,
             step: int | None = None, quoted: str = "", kept: bool = True, truncated: bool = False, attachments: bool = False,
             sent_by: dict | None = None, note: str = "", listed: bool = False, variant: str | None = None,
             subsequence: str | None = None) -> dict[str, Any]:  # fmt: skip
    return {"id": id, "kind": kind, "type": type, "step": step, "from": sender, "to": to, "at": at, "subject": subject or "",
            "body": body or "", "quoted": quoted, "full_text_kept": kept, "truncated": truncated, "attachments": attachments,
            "sent_by": sent_by, "note": note, "listed": listed, "variant": variant, "subsequence": subsequence}  # fmt: skip


async def get_conversation(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, manager: bool) -> dict[str, Any]:
    """The whole conversation, oldest first (FR-005, FR-006), its header, the lists and what may be done."""
    x = await load(session, workspace_id, conversation_id)
    mailbox = x.account.from_email if x.account else None
    accounts = {a.id: a.from_email for a in await session.scalars(select(SenderAccount).where(SenderAccount.workspace_id == workspace_id))}
    steps = {s.id: s.step_order for s in await session.scalars(select(SequenceStep).where(SequenceStep.sequence_id == x.sequence.id))}
    lead_email = x.lead.email or ""
    messages: list[dict[str, Any]] = []
    from models import Subsequence

    branches = dict((await session.execute(select(Subsequence.id, Subsequence.name).where(Subsequence.sequence_id == x.sequence.id))).all())
    for r in await session.scalars(select(StepRun).where(StepRun.enrollment_id == x.enrollment.id, StepRun.status == "sent")):
        messages.append(_message(r.id, "sent", r.ran_at, accounts.get(r.sender_account_id) or mailbox or "", lead_email, r.subject, r.body,
                                 step=r.subsequence_step if r.subsequence_id else steps.get(r.step_id), variant=r.variant,
                                 subsequence=branches.get(r.subsequence_id) if r.subsequence_id else None))  # fmt: skip
    events = select(InboundEvent).where(InboundEvent.enrollment_id == x.enrollment.id, InboundEvent.type != "deferred")
    for e in await session.scalars(events):
        kept = e.body is not None
        messages.append(_message(e.id, "received", e.received_at, e.from_email, accounts.get(e.sender_account_id) or mailbox or "",
                                 e.subject, e.body if kept else e.snippet, type=e.type, quoted=e.quoted or "", kept=kept,
                                 truncated=e.truncated, attachments=e.has_attachments))  # fmt: skip
    sent = list(await session.scalars(select(InboxMessage).where(InboxMessage.conversation_id == x.conversation.id)))
    names = await _names(session, {m.sent_by for m in sent} | {x.conversation.tag_set_by})
    for m in sent:
        messages.append(_message(m.id, m.kind, m.sent_at, m.from_email, m.to_email, m.subject, m.body, note=m.note, listed=m.listed,
                                 sent_by={"id": m.sent_by, "name": names.get(m.sent_by, "")} if m.sent_by else None))  # fmt: skip
    messages.sort(key=lambda m: (m["at"], str(m["id"])))
    hit, bounced = await _lists(session, x.lead)
    block = await answer_block(session, x)
    own_entry = await session.scalar(
        select(Exclusion.id).where(Exclusion.key_type == "email", Exclusion.key_value == lead_email.strip().lower()).limit(1)
    ) if lead_email else None  # fmt: skip
    return {
        "conversation": await conversation_row(session, workspace_id, conversation_id),
        "header": {"mailbox": mailbox, "campaign": x.sequence.name, "lead_status": lead_status(x.enrollment), "mailbox_gone": x.account is None},
        "messages": messages,
        "lists": {"do_not_contact": hit is not None, "bounced": bounced is not None},
        "can": {"answer": block is None, "answer_reason": block, "remove_from_blacklist": manager and own_entry is not None},
        "tag_set_by": names.get(x.conversation.tag_set_by) if x.conversation.tag_source == "person" and x.conversation.tag_set_by else None,
    }  # fmt: skip


# ---------- answer and forward ----------


def _after(x: Loaded) -> datetime:
    """Now, but never before the conversation's latest message: an answer comes after what it answers, even when the
    lead's server clock runs ahead of ours (a reply is filed under its own Date header)."""
    now = datetime.now(UTC)
    latest = x.conversation.last_message_at
    return max(now, latest + timedelta(seconds=1)) if latest else now


def _smtp_reason(exc: Exception) -> str:
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        code, said = next(iter(exc.recipients.values()), (0, b""))
        return f"{code} {said.decode(errors='replace') if isinstance(said, bytes) else said}".strip()
    if isinstance(exc, smtplib.SMTPResponseException):
        said = exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        return f"{exc.smtp_code} {said}".strip()
    return str(exc) or exc.__class__.__name__


async def _send(session: AsyncSession, x: Loaded, outgoing: Outgoing):
    """Deliver through the conversation's own mailbox (never another one) and count it toward the mailbox's day."""
    from services.own_sending import smtp_send

    account = x.account
    assert account is not None
    password = await Vault(session).read(account.smtp_secret_id)
    if not password:
        raise InboxError(409, f"{account.from_email} can't send right now (no password saved). Fix it on Sending accounts.")
    message, message_id = build_message(outgoing)
    try:
        await asyncio.to_thread(smtp_send, account, password, message)
    except (smtplib.SMTPException, OSError) as exc:
        raise InboxError(502, f"{account.from_email}'s mail server refused it: {_smtp_reason(exc)}") from exc
    await session.execute(
        insert(SenderUsage).values(sender_account_id=account.id, day=datetime.now(UTC).date(), sent=1)
        .on_conflict_do_update(index_elements=[SenderUsage.sender_account_id, SenderUsage.day], set_={"sent": SenderUsage.sent + 1})
    )  # fmt: skip
    return message, message_id


async def answer(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, user_id: UUID, body: str) -> dict[str, Any]:
    """Answer the lead from the mailbox they were emailed from, in the same thread, with its persona's signature
    (FR-007–FR-009, contracts/email-answer-forward.md). Nothing is stored when it's refused."""
    x = await load(session, workspace_id, conversation_id)
    if block := await answer_block(session, x):
        raise InboxError(409, block)
    latest = await _latest_from_lead(session, x.enrollment.id)
    assert latest is not None and x.account is not None
    persona = await session.get(Persona, x.account.persona_id) if x.account.persona_id else None
    references = list(dict.fromkeys(filter(None, [x.enrollment.thread_message_id, latest.message_id])))
    name = " ".join(p for p in (x.lead.first_name, x.lead.last_name) if p)
    outgoing = Outgoing(
        from_name=x.account.from_name or (persona.name if persona else ""), from_email=x.account.from_email, to_email=x.lead.email or "",
        subject=reply_subject(latest.subject or x.sequence.name), body=body.strip(), signature=persona.signature if persona else "",
        in_reply_to=latest.message_id, references=references, to_name=name,
    )  # fmt: skip
    message, message_id = await _send(session, x, outgoing)
    at = _after(x)
    row = InboxMessage(workspace_id=workspace_id, conversation_id=x.conversation.id, kind="answer", sender_account_id=x.account.id,
                       sent_by=user_id, from_email=x.account.from_email, to_email=x.lead.email or "", subject=outgoing.subject,
                       body=message.get_content().rstrip("\n"), message_id=message_id, in_reply_to=latest.message_id,
                       refs=" ".join(references), sent_at=at)  # fmt: skip
    session.add(row)
    x.conversation.handled_at = x.conversation.read_at = at
    x.conversation.last_message_at = max(x.conversation.last_message_at, at)
    await session.commit()
    names = await _names(session, {user_id})
    sent_by = {"id": user_id, "name": names.get(user_id, "")}
    return {
        "message": _message(row.id, "answer", at, row.from_email, row.to_email, row.subject, row.body, sent_by=sent_by),
        "conversation": await conversation_row(session, workspace_id, conversation_id),
    }


EMAIL_SHAPE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def valid_address(value: str) -> str | None:
    """One plain address ("a@b.com" or "Name <a@b.com>"), lowercased; None for anything else."""
    _, address = parseaddr(value.strip())
    address = address.strip().lower()
    return address if EMAIL_SHAPE.match(address) and "," not in value else None


async def _source(session: AsyncSession, x: Loaded, kind: str, source_id: UUID) -> tuple[datetime, str, str, str, str]:
    """(when, from, to, subject, text) of the message being forwarded; 404 unless it's this conversation's."""
    mailbox = x.account.from_email if x.account else ""
    if kind == "received":
        e = await session.scalar(select(InboundEvent).where(InboundEvent.id == source_id, InboundEvent.enrollment_id == x.enrollment.id))
        if e is not None:
            body = e.body if e.body is not None else f"{e.snippet}\n\n(Full text wasn't kept.)"
            return e.received_at, e.from_email, mailbox, e.subject, body
    elif kind == "sent":
        r = await session.scalar(select(StepRun).where(StepRun.id == source_id, StepRun.enrollment_id == x.enrollment.id, StepRun.status == "sent"))
        if r is not None:
            return r.ran_at, mailbox, x.lead.email or "", r.subject, r.body
    elif kind == "answer":
        m = await session.scalar(select(InboxMessage).where(InboxMessage.id == source_id, InboxMessage.conversation_id == x.conversation.id))
        if m is not None:
            return m.sent_at, m.from_email, m.to_email, m.subject, m.body
    raise InboxError(404, "That message isn't part of this conversation.")


async def forward(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, user_id: UUID, kind: str, source_id: UUID,
                  to: str, note: str) -> dict[str, Any]:  # fmt: skip
    """Send one message of the conversation on to an address, as a new email from the conversation's mailbox
    (FR-014). An address on the do-not-contact list still gets it (it's not outreach); the forward says so."""
    address = valid_address(to)
    if address is None:
        raise InboxError(422, "Enter one email address to forward to.")
    x = await load(session, workspace_id, conversation_id)
    when, sender, recipient, subject, text_ = await _source(session, x, kind, source_id)
    if reason := _cant_send(x.account):
        raise InboxError(409, reason)
    assert x.account is not None
    block = "\n".join(["---------- Forwarded message ----------", f"From: {sender}", f"Date: {format_datetime(when)}",
                       f"Subject: {subject}", f"To: {recipient}", "", text_])  # fmt: skip
    body = f"{note.strip()}\n\n{block}" if note.strip() else block
    subject_ = subject if subject.lower().startswith("fwd:") else f"Fwd: {subject}"
    persona = await session.get(Persona, x.account.persona_id) if x.account.persona_id else None
    outgoing = Outgoing(from_name=x.account.from_name or (persona.name if persona else ""), from_email=x.account.from_email,
                        to_email=address, subject=subject_, body=body)  # fmt: skip
    _, message_id = await _send(session, x, outgoing)
    listed = await excluded(session, address_keys(address, None)) is not None
    at = _after(x)
    row = InboxMessage(workspace_id=workspace_id, conversation_id=x.conversation.id, kind="forward", sender_account_id=x.account.id,
                       sent_by=user_id, from_email=x.account.from_email, to_email=address, subject=subject_, body=body, note=note.strip(),
                       message_id=message_id, listed=listed, sent_at=at,
                       source_event_id=source_id if kind == "received" else None, source_run_id=source_id if kind == "sent" else None,
                       source_message_id=source_id if kind == "answer" else None)  # fmt: skip
    session.add(row)
    await session.commit()
    names = await _names(session, {user_id})
    sent_by = {"id": user_id, "name": names.get(user_id, "")}
    return {"message": _message(row.id, "forward", at, row.from_email, address, subject_, body, note=row.note, listed=listed, sent_by=sent_by)}


# ---------- housekeeping ----------


async def set_read(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, read: bool) -> dict[str, Any]:
    x = await load(session, workspace_id, conversation_id, lock=True)
    x.conversation.read_at = datetime.now(UTC) if read else None
    await session.commit()
    return await conversation_row(session, workspace_id, conversation_id)  # type: ignore[return-value]


async def set_archived(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, archived: bool) -> dict[str, Any]:
    """Archiving also handles it (FR-013); a new message from the lead brings it back (record_event)."""
    x = await load(session, workspace_id, conversation_id, lock=True)
    if archived:
        x.conversation.archived_at = x.conversation.handled_at = _after(x)
    else:
        x.conversation.archived_at = None
    await session.commit()
    return await conversation_row(session, workspace_id, conversation_id)  # type: ignore[return-value]


async def set_tag(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, user_id: UUID, tag: str) -> dict[str, Any]:
    """A person's tag: kept with who and when, and never replaced automatically (FR-012). It starts the campaign's
    subsequences on that tag (specs/004-sequence-variants FR-019: a person's tag always counts)."""
    from services import subsequences

    x = await load(session, workspace_id, conversation_id, lock=True)
    c = x.conversation
    c.tag, c.tag_source, c.tag_set_by, c.tag_set_at = tag, "person", user_id, datetime.now(UTC)
    await session.commit()
    if tag == "interested":  # outbound webhooks (specs/008-security-team)
        from services import webhooks_out

        await webhooks_out.conversation_event(session, "interested", conversation_id)
    await subsequences.on_tag(session, conversation_id, tag, "person")
    return await conversation_row(session, workspace_id, conversation_id)  # type: ignore[return-value]


async def after_auto_tag(session: AsyncSession, conversation_id: UUID, event_id: UUID, now: datetime) -> int:
    """The inbox reader tagged a conversation automatically from `event_id` (Out of office, or a reply's final tag):
    start the subsequences that allow automatic tags, unless a person's tag or a newer answer's is what it has now."""
    from services import subsequences

    c = await session.get(Conversation, conversation_id)
    if c is None:
        return 0
    await session.refresh(c)
    if c.tag is None or c.tag_source != "auto" or c.tag_event_id != event_id:
        return 0
    if c.tag == "interested":  # outbound webhooks (specs/008-security-team): the AI's Interested
        from services import webhooks_out

        await webhooks_out.conversation_event(session, "interested", conversation_id, now)
    return await subsequences.on_tag(session, conversation_id, c.tag, "auto", now)


async def unsubscribe(session: AsyncSession, workspace_id: UUID, conversation_id: UUID, user_id: UUID) -> dict[str, Any]:
    """The lead asked to stop in their own words (FR-015): the do-not-contact list (Unsubscribed, Master Inbox), every
    campaign of theirs in the workspace stopped, and the tag Unsubscribe (a person's)."""
    x = await load(session, workspace_id, conversation_id)
    if not x.lead.email:
        raise InboxError(409, "This lead has no email address to put on the list.")
    lead_id, sequence_id, address = x.lead.id, x.sequence.id, x.lead.email
    added = await ExclusionRepo(session).add_unsubscribe(address, "master_inbox", lead_id, sequence_id)
    from services import webhooks_out

    await webhooks_out.lead_event(session, "unsubscribe", x.conversation.enrollment_id)
    result = await session.execute(
        update(Enrollment)
        .where(Enrollment.workspace_id == workspace_id, Enrollment.lead_id == lead_id, Enrollment.status.in_(("active", "paused")))
        .values(status="stopped", stop_reason="unsubscribed", next_run_at=None)
    )  # fmt: skip
    from services import mirror

    await mirror.stopped(session, x.conversation.enrollment_id, "unsubscribe", f"inbox:{conversation_id}")  # the lead's Coldbrew email
    await session.commit()
    row = await set_tag(session, workspace_id, conversation_id, user_id, "unsubscribe")
    return {"conversation": row, "stopped": int(result.rowcount or 0), "added": added}


async def remove_from_blacklist(session: AsyncSession, workspace_id: UUID, conversation_id: UUID) -> dict[str, int]:
    """Management and admins (FR-016): the lead's own address off the do-not-contact list. Domain entries and the
    bounce list are managed on the Lists page; the lead's stopped campaigns stay stopped."""
    x = await load(session, workspace_id, conversation_id)
    return {"removed": await ExclusionRepo(session).remove_email(x.lead.email or "")}
