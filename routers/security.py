"""Security and team (specs/008-security-team contracts/api.md): a person's own sessions, the workspace's team,
outbound webhooks and read-only API keys. Sessions and the team list are for everyone; webhooks and keys for admins."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from database import get_session
from dependencies import require_admin, require_workspace_id
from models import ApiKey, WebhookDelivery, WebhookEndpoint
from schemas import ApiModel
from services import api_keys, sessions, webhooks_out
from services.auth import CurrentUser
from services.vault import WEBHOOK_PREFIX, Vault, webhook_secret_name

router = APIRouter(tags=["security"])


# ---------- Sessions (US1) ----------


class SessionOut(ApiModel):
    id: UUID
    device: str
    ip: str | None
    started_at: datetime
    last_used_at: datetime
    current: bool


def _me(request: Request) -> tuple[UUID, UUID | None]:
    auth_id = getattr(request.state, "auth_user_id", None)
    if auth_id is None:
        raise HTTPException(401, "Sign in to continue.")
    return auth_id, getattr(request.state, "session_id", None)


@router.get("/me/sessions", response_model=list[SessionOut])
async def my_sessions(request: Request, session: AsyncSession = Depends(get_session)):
    """Where I'm signed in, most recently used first; "current" is this device."""
    me, current = _me(request)
    return await sessions.list_mine(session, me, current)


@router.delete("/me/sessions/{session_id}", status_code=204)
async def end_session(session_id: UUID, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    """Sign out one of my other sessions; it's refused from its next request."""
    me, current = _me(request)
    if session_id == current:
        raise HTTPException(409, "That's this device. Use Sign out instead.")
    if not await sessions.end(session, me, session_id):
        raise HTTPException(404, "That session isn't one of yours, or it has already ended.")
    return Response(status_code=204)


@router.post("/me/sessions/sign-out-others")
async def end_other_sessions(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, int]:
    me, current = _me(request)
    return {"signedOut": await sessions.end_others(session, me, current)}


# ---------- Webhooks (US2, admins) ----------




Event = Literal["reply", "interested", "bounce", "unsubscribe", "out_of_office"]


class WebhookIn(ApiModel):
    url: str = Field(min_length=1, max_length=2000)
    events: list[Event] = Field(min_length=1)


class WebhookPatch(ApiModel):
    url: str | None = Field(default=None, min_length=1, max_length=2000)
    events: list[Event] | None = Field(default=None, min_length=1)
    status: Literal["active", "paused"] | None = None


class LastDelivery(ApiModel):
    status: str
    code: int | None
    at: datetime


class WebhookOut(ApiModel):
    id: UUID
    url: str
    events: list[str]
    status: str
    created_at: datetime
    created_by: UUID | None
    last_delivery: LastDelivery | None = None


class WebhookWithSecret(WebhookOut):
    secret: str


class DeliveryOut(ApiModel):
    id: UUID
    event: str
    status: str
    attempts: int
    last_code: int | None
    last_error: str | None
    created_at: datetime
    delivered_at: datetime | None
    next_try_at: datetime | None


def _url_ok(url: str) -> str:
    if reason := webhooks_out.check_url(url, get_settings().webhooks_allow_http):
        raise HTTPException(422, reason)
    return url.strip()


async def _endpoint(session: AsyncSession, workspace_id: UUID, endpoint_id: UUID) -> WebhookEndpoint:
    row = await session.get(WebhookEndpoint, endpoint_id)
    if row is None or row.workspace_id != workspace_id:
        raise HTTPException(404, "Webhook not found.")
    return row


async def _out(session: AsyncSession, row: WebhookEndpoint) -> dict:
    last = (await session.execute(select(WebhookDelivery.status, WebhookDelivery.last_code, WebhookDelivery.created_at)
                                  .where(WebhookDelivery.endpoint_id == row.id).order_by(WebhookDelivery.created_at.desc()).limit(1))).first()  # fmt: skip
    return {"id": row.id, "url": row.url, "events": list(row.events), "status": row.status, "created_at": row.created_at,
            "created_by": row.created_by, "last_delivery": {"status": last.status, "code": last.last_code, "at": last.created_at} if last else None}  # fmt: skip


@router.get("/webhooks", response_model=list[WebhookOut])
async def list_webhooks(workspace_id: UUID = Depends(require_workspace_id), _admin: CurrentUser = Depends(require_admin),
                        session: AsyncSession = Depends(get_session)):  # fmt: skip
    rows = list(await session.scalars(select(WebhookEndpoint).where(WebhookEndpoint.workspace_id == workspace_id).order_by(WebhookEndpoint.created_at)))
    return [await _out(session, r) for r in rows]


@router.post("/webhooks", response_model=WebhookWithSecret, status_code=201)
async def add_webhook(body: WebhookIn, workspace_id: UUID = Depends(require_workspace_id), admin: CurrentUser = Depends(require_admin),
                      session: AsyncSession = Depends(get_session)):  # fmt: skip
    """The secret is in the answer this once, and kept encrypted in Vault (FR-006)."""
    row = WebhookEndpoint(workspace_id=workspace_id, url=_url_ok(body.url), events=sorted(set(body.events)), status="active", created_by=admin.id)
    session.add(row)
    await session.flush()
    secret = webhooks_out.new_secret()
    row.secret_id = await Vault(session).create(secret, webhook_secret_name(row.id), "Outbound webhook signing secret")
    await session.commit()
    await session.refresh(row)
    return await _out(session, row) | {"secret": secret}


@router.patch("/webhooks/{endpoint_id}", response_model=WebhookOut)
async def edit_webhook(endpoint_id: UUID, body: WebhookPatch, workspace_id: UUID = Depends(require_workspace_id),
                       _admin: CurrentUser = Depends(require_admin), session: AsyncSession = Depends(get_session)):  # fmt: skip
    row = await _endpoint(session, workspace_id, endpoint_id)
    if body.url is not None:
        row.url = _url_ok(body.url)
    if body.events is not None:
        row.events = sorted(set(body.events))
    if body.status is not None:
        row.status = body.status
    await session.commit()
    await session.refresh(row)
    return await _out(session, row)


@router.post("/webhooks/{endpoint_id}/rotate", response_model=WebhookWithSecret)
async def rotate_webhook(endpoint_id: UUID, workspace_id: UUID = Depends(require_workspace_id), _admin: CurrentUser = Depends(require_admin),
                         session: AsyncSession = Depends(get_session)):  # fmt: skip
    row = await _endpoint(session, workspace_id, endpoint_id)
    secret = webhooks_out.new_secret()
    row.secret_id = await Vault(session).put(row.secret_id, secret, webhook_secret_name(row.id), "Outbound webhook signing secret")
    await session.commit()
    await session.refresh(row)
    return await _out(session, row) | {"secret": secret}


@router.post("/webhooks/{endpoint_id}/test")
async def test_webhook(endpoint_id: UUID, workspace_id: UUID = Depends(require_workspace_id), _admin: CurrentUser = Depends(require_admin),
                       session: AsyncSession = Depends(get_session)) -> dict[str, str]:  # fmt: skip
    row = await _endpoint(session, workspace_id, endpoint_id)
    delivery = await webhooks_out.queue_test(session, row)
    await session.commit()
    return {"deliveryId": str(delivery.id)}


@router.delete("/webhooks/{endpoint_id}", status_code=204)
async def delete_webhook(endpoint_id: UUID, workspace_id: UUID = Depends(require_workspace_id), _admin: CurrentUser = Depends(require_admin),
                         session: AsyncSession = Depends(get_session)) -> Response:  # fmt: skip
    row = await _endpoint(session, workspace_id, endpoint_id)
    await Vault(session).delete(row.secret_id, WEBHOOK_PREFIX)
    await session.delete(row)
    await session.commit()
    return Response(status_code=204)


@router.get("/webhooks/{endpoint_id}/deliveries", response_model=list[DeliveryOut])
async def webhook_deliveries(endpoint_id: UUID, workspace_id: UUID = Depends(require_workspace_id),
                             _admin: CurrentUser = Depends(require_admin), session: AsyncSession = Depends(get_session)):  # fmt: skip
    """The last 30 days, newest first (FR-007)."""
    from datetime import UTC, timedelta

    await _endpoint(session, workspace_id, endpoint_id)
    since = datetime.now(UTC) - timedelta(days=30)
    return list(await session.scalars(select(WebhookDelivery).where(WebhookDelivery.endpoint_id == endpoint_id, WebhookDelivery.created_at >= since)
                                      .order_by(WebhookDelivery.created_at.desc()).limit(100)))  # fmt: skip


# ---------- API keys (US3, admins) ----------



class ApiKeyIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)


class ApiKeyOut(ApiModel):
    id: UUID
    name: str
    prefix: str
    created_at: datetime
    created_by: UUID | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyMade(ApiKeyOut):
    key: str


@router.get("/api-keys", response_model=list[ApiKeyOut])
async def list_api_keys(workspace_id: UUID = Depends(require_workspace_id), _admin: CurrentUser = Depends(require_admin),
                        session: AsyncSession = Depends(get_session)):  # fmt: skip
    return list(await session.scalars(select(ApiKey).where(ApiKey.workspace_id == workspace_id).order_by(ApiKey.created_at)))


@router.post("/api-keys", response_model=ApiKeyMade, status_code=201)
async def make_api_key(body: ApiKeyIn, workspace_id: UUID = Depends(require_workspace_id), admin: CurrentUser = Depends(require_admin),
                       session: AsyncSession = Depends(get_session)):  # fmt: skip
    """The key is in this answer only; only its hash is kept (FR-009)."""
    key, prefix, digest = api_keys.new_key()
    row = ApiKey(workspace_id=workspace_id, name=body.name.strip(), prefix=prefix, key_hash=digest, created_by=admin.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiKeyOut.model_validate(row).model_dump() | {"key": key}


@router.delete("/api-keys/{key_id}", status_code=204)
async def revoke_api_key(key_id: UUID, workspace_id: UUID = Depends(require_workspace_id), _admin: CurrentUser = Depends(require_admin),
                         session: AsyncSession = Depends(get_session)) -> Response:  # fmt: skip
    from datetime import UTC

    row = await session.get(ApiKey, key_id)
    if row is None or row.workspace_id != workspace_id:
        raise HTTPException(404, "API key not found.")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        await session.commit()
    return Response(status_code=204)


# ---------- Team (US4, everyone sees; admins change through /users) ----------


class TeamMember(ApiModel):
    id: UUID
    name: str
    email: str
    role: str
    status: str
    last_active_at: datetime | None


@router.get("/team", response_model=list[TeamMember])
async def team(workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)):
    """Who is in this workspace (its members, and admins, who open every workspace), for everyone (FR-012). Changing
    the team stays with admins, on the existing /users routes and their rules (FR-013)."""
    from models import OUTREACH_SCHEMA
    from sqlalchemy import text as sql

    rows = (await session.execute(sql(f"""
        select u.id, u.name, u.email, u.role, u.status, u.last_active_at from "{OUTREACH_SCHEMA}".eo_users u
        where u.role = 'admin' or exists (select 1 from "{OUTREACH_SCHEMA}".eo_workspace_members m where m.user_id = u.id and m.workspace_id = :ws)
        order by case u.role when 'admin' then 0 when 'management' then 1 when 'sales' then 2 else 3 end, lower(u.name)
    """), {"ws": workspace_id})).all()  # fmt: skip
    return [dict(r._mapping) for r in rows]
