"""Coldbrew's own sending, mirrored into the main app (specs/010-coldbrew-own-sending US5): what CheapSequencer's
follow-up check and webhooks used to write, written as own sending acts.

- The lead's first email (eo_emails, step 1) keeps its place in the sequence: `sequencer_campaign_id` "own:<campaign>",
  `sequence_status` (queued → sending → completed), `sequence_sent_count`, `sequence_last_sent_at` and
  `sequence_stop_reason` (replied | bounced | unsubscribed). The Outbox and `outreach.lead_state` read these.
- Each follow-up Coldbrew wrote (eo_emails, steps 2–5) is marked sent when it goes.
- The person timeline (eo_send_events) gets queued, sent, replied, bounced and unsubscribed, from provider "coldbrew",
  each stored once (provider_event_id).

None of these commit: the caller's transaction saves them with what caused them."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import Email, Enrollment, SendEvent

PROVIDER = "coldbrew"
STOPS = {"reply": "replied", "bounce": "bounced", "unsubscribe": "unsubscribed"}


def campaign_ref(sequence_id: UUID) -> str:
    return f"own:{sequence_id}"


async def _event(session: AsyncSession, first: Email, kind: str, key: str, at: datetime, payload: dict[str, Any] | None = None) -> None:
    await session.execute(
        insert(SendEvent).values(workspace_id=first.workspace_id, email_id=first.id, lead_id=first.lead_id, type=kind, provider=PROVIDER,
                                 provider_event_id=f"{PROVIDER}:{kind}:{key}", payload=payload or {}, occurred_at=at)
        .on_conflict_do_nothing(index_elements=[SendEvent.provider_event_id])
    )  # fmt: skip


async def enrolled(session: AsyncSession, first: Email, sequence_id: UUID, enrollment_id: UUID, now: datetime) -> None:
    await record(session, [enrolled_event(first, sequence_id, enrollment_id, now)])


def enrolled_event(first: Email, sequence_id: UUID, enrollment_id: UUID, now: datetime) -> dict[str, Any]:
    """A lead went into a campaign: their first email shows it, and the "queued" event to record (see `record`)."""
    first.sequencer_campaign_id = campaign_ref(sequence_id)
    first.sequence_status, first.sequence_stop_reason = "queued", None
    return _event_row(first, "queued", str(enrollment_id), now)


def _event_row(first: Email, kind: str, key: str, at: datetime, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"workspace_id": first.workspace_id, "email_id": first.id, "lead_id": first.lead_id, "type": kind, "provider": PROVIDER,
            "provider_event_id": f"{PROVIDER}:{kind}:{key}", "payload": payload or {}, "occurred_at": at}  # fmt: skip


async def record(session: AsyncSession, events: list[dict[str, Any]]) -> None:
    """Several events in one statement; one recorded before is left as it was."""
    if events:
        await session.execute(insert(SendEvent).values(events).on_conflict_do_nothing(index_elements=[SendEvent.provider_event_id]))


async def _first(session: AsyncSession, enrollment: Enrollment) -> Email | None:
    return await session.get(Email, enrollment.email_id) if enrollment.email_id else None


async def sent(session: AsyncSession, enrollment: Enrollment, step_order: int, run_key: str, now: datetime | None = None) -> None:
    """A campaign step went out for this lead."""
    now = now or datetime.now(UTC)
    first = await _first(session, enrollment)
    if first is None:
        return
    first.sequence_sent_count = max(first.sequence_sent_count or 0, step_order)
    first.sequence_last_sent_at = now
    if first.sequence_status in (None, "queued"):
        first.sequence_status = "sending"
    if step_order == 1:
        first.status, first.sent_at = "sent", first.sent_at or now
    else:
        follow = await session.scalar(select(Email).where(Email.lead_id == first.lead_id, Email.step == step_order)
                                      .order_by(Email.created_at.desc()).limit(1))  # fmt: skip
        if follow is not None and follow.status != "sent":
            follow.status, follow.sent_at = "sent", now
    await _event(session, first, "sent", run_key, now, {"step": step_order})


async def finished(session: AsyncSession, enrollment: Enrollment) -> None:
    """Every step went out."""
    first = await _first(session, enrollment)
    if first is not None and not first.sequence_stop_reason:
        first.sequence_status = "completed"


async def stopped(session: AsyncSession, enrollment_id: UUID | None, kind: str, key: str, at: datetime | None = None) -> None:
    """A reply, bounce or unsubscribe (inbound type) stopped this lead's emails."""
    reason = STOPS.get(kind)
    if reason is None or enrollment_id is None:
        return
    enrollment = await session.get(Enrollment, enrollment_id)
    first = await _first(session, enrollment) if enrollment is not None else None
    if first is None:
        return
    first.sequence_stop_reason = first.sequence_stop_reason or reason
    await _event(session, first, reason, key, at or datetime.now(UTC))
