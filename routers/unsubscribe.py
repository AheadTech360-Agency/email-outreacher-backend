"""One-click unsubscribe (specs/002-sending-rules US3, contracts/api.md): `POST /unsubscribe/{token}`.

A lead never signs in, so this route sits outside sign-in. It still needs the frontend server's API secret: the
public page and the RFC 8058 one-click URL live on Coldbrew's own web address (app/unsubscribe/…), whose server forwards
here with the secret, so the API itself stays private.

The token is the enrollment's id signed with HMAC (services/own_rules.py). Every invalid token (changed, unknown,
deleted) gets the same 404 and nothing is recorded or revealed. A valid one, the first time: an `unsubscribe` event for
the enrollment (the trigger stops the lead where the campaign's rule is on) and the address on the do-not-contact list
(always, FR-008). Again: the same 200, nothing recorded twice.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from crud import ExclusionRepo
from database import get_session
from dependencies import require_api_secret
from models import Enrollment, InboundEvent, Lead
from services.own_rules import read_token, unsubscribe_key

router = APIRouter(tags=["unsubscribe"], dependencies=[Depends(require_api_secret)])

INVALID = "This link isn't valid."


@router.post("/unsubscribe/{token}")
async def unsubscribe(token: str, session: AsyncSession = Depends(get_session)) -> dict:
    settings = get_settings()
    try:
        key = unsubscribe_key(settings.unsubscribe_secret, settings.api_secret)
    except ValueError as exc:
        raise HTTPException(404, INVALID) from exc
    enrollment_id = read_token(token, key)
    enrollment = await session.get(Enrollment, enrollment_id) if enrollment_id else None
    lead = await session.get(Lead, enrollment.lead_id) if enrollment else None
    if enrollment is None or lead is None:
        raise HTTPException(404, INVALID)

    now = datetime.now(UTC)
    await session.execute(insert(InboundEvent).values(
        workspace_id=enrollment.workspace_id, sender_account_id=enrollment.sender_account_id, enrollment_id=enrollment.id,
        lead_id=lead.id, type="unsubscribe", message_id=f"<unsubscribe-{enrollment.id}@coldbrew.local>",
        from_email=(lead.email or "").lower(), subject="Unsubscribed with the link in an email", snippet="Unsubscribed with the link.",
        folder="link", received_at=now,
    ).on_conflict_do_nothing(index_elements=[InboundEvent.sender_account_id, InboundEvent.message_id]))  # fmt: skip
    from services import mirror

    await mirror.stopped(session, enrollment.id, "unsubscribe", f"link:{enrollment.id}", now)  # on the lead's Coldbrew email
    await session.commit()
    added = False
    if lead.email:
        added = await ExclusionRepo(session).add_unsubscribe(lead.email, "unsubscribe_link", lead.id, enrollment.sequence_id)
    if added:  # outbound webhooks (specs/008-security-team), once: a second click changes nothing
        from services import webhooks_out

        await webhooks_out.lead_event(session, "unsubscribe", enrollment.id)
    return {"ok": True}
