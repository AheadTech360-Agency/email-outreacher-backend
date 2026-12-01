"""Outbound webhooks (specs/008-security-team research R2): a workspace's own servers hear about replies, interested
tags, bounces, unsubscribes and out-of-office replies.

- `emit` only queues: one pending delivery per active endpoint that asked for the event, in the caller's transaction.
  It never makes a network call, so sending and reading never wait on a customer's server (FR-008).
- `deliver_due` sends what's due, signed the way Coldbrew checks incoming webhooks (services/webhooks.verify):
  X-Coldbrew-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>" with the endpoint's secret>.
  A 2xx is delivered; anything else is tried again after 1 m, 5 m, 30 m, 2 h and 6 h, then marked failed.
- Each endpoint's secret is in Supabase Vault (approved by the user 2026-11-30), shown only when made or rotated.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import WebhookDelivery, WebhookEndpoint

log = logging.getLogger(__name__)

EVENTS = ("reply", "interested", "bounce", "unsubscribe", "out_of_office")
MAX_ATTEMPTS = 6
WAITS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2), timedelta(hours=6))
TIMEOUT_SECONDS = 10.0
BATCH = 100


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def sign(secret: str, body: bytes, now: float) -> str:
    t = int(now)
    digest = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={digest}"


def next_wait(attempts: int) -> timedelta | None:
    """How long after this many failed attempts to try again; None once it's the last."""
    return WAITS[attempts - 1] if 1 <= attempts < MAX_ATTEMPTS else None


def check_url(url: str, allow_http: bool) -> str | None:
    """Why this URL can't receive webhooks, or None. https to a public host only, unless the harness allows http."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "That isn't a valid web address."
    if parts.scheme not in (("https", "http") if allow_http else ("https",)) or not parts.hostname:
        return "Use an https:// address." if not allow_http else "Use an http:// or https:// address."
    if allow_http:
        return None
    host = parts.hostname.lower()
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        return "Webhooks can't go to a local address."
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None  # a name: fine
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
        return "Webhooks can't go to a private address."
    return None


async def emit(session: AsyncSession, workspace_id: UUID, event: str, data: dict[str, Any], now: datetime | None = None) -> int:
    """Queue `event` for every active endpoint of the workspace that asked for it. Doesn't commit: the caller's
    transaction saves it with whatever caused it. Returns how many were queued."""
    if event not in EVENTS and event != "test":
        raise ValueError(f"unknown webhook event {event}")
    now = now or datetime.now(UTC)
    endpoints = list(await session.scalars(select(WebhookEndpoint).where(
        WebhookEndpoint.workspace_id == workspace_id, WebhookEndpoint.status == "active", WebhookEndpoint.events.any(event))))  # fmt: skip
    for endpoint in endpoints:
        _queue(session, endpoint, event, data, now)
    return len(endpoints)


def _queue(session: AsyncSession, endpoint: WebhookEndpoint, event: str, data: dict[str, Any], now: datetime) -> WebhookDelivery:
    from uuid import uuid4

    delivery_id = uuid4()
    payload = {"id": str(delivery_id), "event": event, "occurredAt": (data.get("occurredAt") or now.isoformat()),
               "workspaceId": str(endpoint.workspace_id)} | {k: v for k, v in data.items() if k != "occurredAt"}  # fmt: skip
    row = WebhookDelivery(id=delivery_id, endpoint_id=endpoint.id, workspace_id=endpoint.workspace_id, event=event, payload=payload,
                          status="pending", attempts=0, next_try_at=now)  # fmt: skip
    session.add(row)
    return row


async def queue_test(session: AsyncSession, endpoint: WebhookEndpoint, now: datetime | None = None) -> WebhookDelivery:
    now = now or datetime.now(UTC)
    return _queue(session, endpoint, "test", {"message": "A test event from Coldbrew."}, now)


Post = Callable[[str, bytes, dict[str, str]], Awaitable[int]]


async def _http_post(url: str, body: bytes, headers: dict[str, str]) -> int:
    import httpx

    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
        return (await client.post(url, content=body, headers=headers)).status_code


async def deliver_due(session: AsyncSession, now: datetime | None = None, post: Post | None = None) -> dict[str, int]:
    """Send every delivery due now (up to BATCH), oldest first. Paused endpoints wait; their deliveries stay pending."""
    from services.vault import Vault

    now = now or datetime.now(UTC)
    post = post or _http_post
    vault = Vault(session)
    out = {"delivered": 0, "retrying": 0, "failed": 0, "waiting": 0}
    rows = (await session.execute(
        select(WebhookDelivery, WebhookEndpoint).join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
        .where(WebhookDelivery.status == "pending", WebhookDelivery.next_try_at <= now)
        .order_by(WebhookDelivery.created_at).limit(BATCH).with_for_update(of=WebhookDelivery, skip_locked=True)
    )).all()  # fmt: skip
    for delivery, endpoint in rows:
        if endpoint.status != "active":
            out["waiting"] += 1
            continue
        secret = await vault.read(endpoint.secret_id)
        body = json.dumps(delivery.payload, separators=(",", ":"), sort_keys=True).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "Coldbrew-Webhooks/1", "X-Coldbrew-Event": delivery.event,
                   "X-Coldbrew-Delivery": str(delivery.id), "X-Coldbrew-Signature": sign(secret or "", body, now.timestamp())}  # fmt: skip
        delivery.attempts += 1
        try:
            code = await post(endpoint.url, body, headers)
            delivery.last_code, delivery.last_error = code, None if 200 <= code < 300 else f"The server answered {code}."
        except Exception as exc:  # noqa: BLE001 - a customer's server being down is recorded, never raised
            code = None
            delivery.last_code, delivery.last_error = None, (str(exc) or exc.__class__.__name__)[:500]
        if code is not None and 200 <= code < 300:
            delivery.status, delivery.delivered_at, delivery.next_try_at = "delivered", now, None
            out["delivered"] += 1
        elif (wait := next_wait(delivery.attempts)) is not None:
            delivery.next_try_at = now + wait
            out["retrying"] += 1
        else:
            delivery.status, delivery.next_try_at = "failed", None
            out["failed"] += 1
    await session.commit()
    return out


async def lead_event(session: AsyncSession, event: str, enrollment_id: UUID | None, lead_id: UUID | None = None,
                     at: datetime | None = None, mailbox: str | None = None, commit: bool = True) -> int:  # fmt: skip
    """Queue `event` about a lead in a campaign, with the lead, campaign and mailbox looked up (data-model payload)."""
    from sqlalchemy import text

    row = (await session.execute(text("""
        select e.workspace_id, l.email, trim(coalesce(l.first_name, '') || ' ' || coalesce(l.last_name, '')) as name,
               q.id as campaign_id, q.name as campaign, a.from_email as mailbox
        from outreach.eo_enrollments e
        join outreach.eo_leads l on l.id = e.lead_id
        join outreach.eo_sequences q on q.id = e.sequence_id
        left join outreach.eo_sender_accounts a on a.id = e.sender_account_id
        where e.id = :e
    """.replace("outreach.", _schema())), {"e": enrollment_id})).first() if enrollment_id else None  # fmt: skip
    if row is None:
        return 0
    data = {"occurredAt": (at or datetime.now(UTC)).isoformat(), "lead": {"email": row.email, "name": row.name or None},
            "campaign": {"id": str(row.campaign_id), "name": row.campaign}, "mailbox": mailbox or row.mailbox}  # fmt: skip
    n = await emit(session, row.workspace_id, event, data, at)
    if commit and n:
        await session.commit()
    return n


async def conversation_event(session: AsyncSession, event: str, conversation_id: UUID, at: datetime | None = None) -> int:
    from models import Conversation

    c = await session.get(Conversation, conversation_id)
    return await lead_event(session, event, c.enrollment_id, at=at) if c is not None else 0


def _schema() -> str:
    from models import OUTREACH_SCHEMA

    return f'"{OUTREACH_SCHEMA}".'
