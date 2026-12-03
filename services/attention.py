"""A campaign's "Needs attention" list (specs/002-sending-rules US7, research R11): what's stopping it from sending.

Worked out each time it's read, from what the engine already records, so an item disappears as soon as its cause is
fixed (FR-030):
  mailbox_disconnected  a mailbox the campaign sends from failed its sign-in (with the server's reason)
  failed_send           a lead's latest send failed and nothing has gone out to them since (last 14 days)
  missing_variable      a lead paused because a step uses a variable that's empty for them
  overdue               a lead's next send is more than a day late, with the likely reason
  auto_paused           the campaign paused itself (3 bounces in a row, or its ICP was archived)
"""

import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Enrollment, Lead, SenderAccount, Sequence, SequenceStep, StepRun

OVERDUE_AFTER = timedelta(hours=24)
FAILED_WITHIN = timedelta(days=14)
MISSING = re.compile(r"uses \{\{(\w+)\}\}, which is empty")


def _lead(lead: Lead) -> dict[str, Any]:
    return {"id": str(lead.id), "name": f"{lead.first_name} {lead.last_name}".strip() or (lead.email or ""), "email": lead.email}


async def campaign_attention(session: AsyncSession, sequence: Sequence, now: datetime) -> list[dict[str, Any]]:
    from services.own_mail import in_window

    rows = (await session.execute(
        select(Enrollment, Lead).join(Lead, Lead.id == Enrollment.lead_id)
        .where(Enrollment.sequence_id == sequence.id, Enrollment.status.in_(("active", "paused", "stopped")))
    )).all()  # fmt: skip
    if not rows and not (sequence.sender_tags or sequence.sender_ids):
        return []
    enrollments = {e.id: (e, lead) for e, lead in rows}

    # Each enrollment's latest step run, with its step's number.
    latest: dict[Any, tuple[StepRun, int]] = {}
    if enrollments:
        runs = (await session.execute(
            select(StepRun, SequenceStep.step_order).join(SequenceStep, SequenceStep.id == StepRun.step_id)
            .where(StepRun.enrollment_id.in_(list(enrollments)))
            .order_by(StepRun.enrollment_id, StepRun.ran_at.desc()).distinct(StepRun.enrollment_id)
        )).all()  # fmt: skip
        latest = {run.enrollment_id: (run, order) for run, order in runs}

    items: list[dict[str, Any]] = []

    # Paused by itself (specs/010-coldbrew-own-sending US4): three bounces in a row, or its ICP archived. Starting it
    # again clears this.
    if sequence.status == "paused" and sequence.pause_reason:
        items.append({"kind": "auto_paused", "reason": sequence.pause_reason})

    # Mailboxes it sends from that can't sign in: the ones its leads are on, and the ones it chose.
    in_use = {e.sender_account_id for e, _ in enrollments.values() if e.status in ("active", "paused") and e.sender_account_id}
    chosen = select(SenderAccount.id).where(SenderAccount.workspace_id == sequence.workspace_id, SenderAccount.pool == "sending")
    if sequence.sender_tags or sequence.sender_ids:
        from sqlalchemy import ARRAY, Text, bindparam, false, or_

        tags = list(sequence.sender_tags or [])
        chosen = chosen.where(or_(SenderAccount.tags.op("&&")(bindparam("t", tags, type_=ARRAY(Text))) if tags else false(),
                                  SenderAccount.id.in_(list(sequence.sender_ids or [])) if sequence.sender_ids else false()))  # fmt: skip
        in_use |= set(await session.scalars(chosen))
    broken: dict[Any, SenderAccount] = {}
    if in_use:
        for account in await session.scalars(select(SenderAccount).where(SenderAccount.id.in_(list(in_use)), SenderAccount.status == "failed")):
            broken[account.id] = account
            leads = sum(1 for e, _ in enrollments.values() if e.sender_account_id == account.id and e.status in ("active", "paused"))
            items.append({"kind": "mailbox_disconnected", "mailbox": account.from_email, "reason": account.last_error or "The last sign-in failed.",
                          "since": account.last_checked_at.isoformat() if account.last_checked_at else None, "leads": leads})  # fmt: skip

    sent_today = 0
    if sequence.daily_limit:
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        sent_today = int(await session.scalar(
            select(func.count()).select_from(StepRun).join(Enrollment, Enrollment.id == StepRun.enrollment_id)
            .where(Enrollment.sequence_id == sequence.id, StepRun.status == "sent", StepRun.ran_at >= day_start)) or 0)  # fmt: skip

    for enrollment_id, (e, lead) in enrollments.items():
        run, order = latest.get(enrollment_id, (None, None))
        stuck = e.status in ("active", "paused") or (e.status == "stopped" and e.stop_reason == "failed")
        if run is not None and run.status == "failed" and stuck and now - run.ran_at <= FAILED_WITHIN:
            items.append({"kind": "failed_send", "lead": _lead(lead), "step": order, "reason": run.error or "The send failed.",
                          "at": run.ran_at.isoformat()})  # fmt: skip
            continue
        if e.status == "paused" and run is not None and run.status == "skipped" and (m := MISSING.search(run.error or "")):
            items.append({"kind": "missing_variable", "lead": _lead(lead), "step": order, "variable": m.group(1), "at": run.ran_at.isoformat()})
            continue
        if e.status == "active" and e.next_run_at is not None and e.next_run_at < now - OVERDUE_AFTER:
            if sequence.daily_limit and sent_today >= sequence.daily_limit:
                reason = "daily_limit"
            elif e.sender_account_id in broken:
                reason = "mailbox_disconnected"
            elif not in_window(sequence.schedule, now):
                reason = "window_closed"
            else:
                reason = "no_capacity"
            items.append({"kind": "overdue", "lead": _lead(lead), "step": e.next_step_order, "dueSince": e.next_run_at.isoformat(), "reason": reason})
    return items
