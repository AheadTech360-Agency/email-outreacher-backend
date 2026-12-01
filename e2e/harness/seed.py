"""The seed set (data-model §3–4): test sign-ins in local Supabase Auth, and the workspace, ICP, people, approved first
emails, persona, do-not-contact entry and settings a test starts from. Idempotent: safe to run again."""

import asyncio
import os
from datetime import UTC, datetime
from uuid import UUID, uuid5

import httpx

from harness import fixtures, safety

# The workspace and users get the same ids on every reset: the API caches a signed-in person (with their workspace ids)
# for a while, so ids that changed between tests would make the next test's requests look like another workspace's.
_IDS = UUID("6f1c8a52-3b8e-4d4b-9a0e-2f6d1c0e7a11")


def stable_id(name: str) -> UUID:
    return uuid5(_IDS, name)


def _auth_users() -> dict[str, UUID]:
    """Create (or reset the password of) each test account in local Auth. Returns email -> Auth user id."""
    api = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    password = os.environ["HARNESS_ACCOUNT_PASSWORD"]
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    ids: dict[str, UUID] = {}
    with httpx.Client(base_url=api, headers=headers, timeout=20) as c:
        existing = {u["email"]: u["id"] for u in c.get("/auth/v1/admin/users", params={"per_page": 1000}).json().get("users", [])}
        for account in fixtures.ACCOUNTS:
            if account.email in existing:
                uid = existing[account.email]
                c.put(f"/auth/v1/admin/users/{uid}", json={"password": password}).raise_for_status()
            else:
                res = c.post("/auth/v1/admin/users", json={"email": account.email, "password": password, "email_confirm": True})
                res.raise_for_status()
                uid = res.json()["id"]
            ids[account.email] = UUID(uid)
    return ids


async def _seed_rows(auth_ids: dict[str, UUID]) -> dict[str, str]:
    from sqlalchemy import insert, select

    from database import get_engine, get_sessionmaker
    from lead_intel import icps
    from models import Email, Exclusion, Lead, Persona, User, Workspace, WorkspaceMember
    from services.own_settings import DEFAULTS, save

    now = datetime.now(UTC)
    try:
        # Lead Intel's ICP table (harness database only; production Coldbrew only ever inserts there through the API).
        async with get_engine().begin() as conn:
            icp_id = (await conn.execute(select(icps.c.id).where(icps.c.name == fixtures.ICP_NAME))).scalar()
            if icp_id is None:
                icp_id = (await conn.execute(insert(icps).values(
                    name=fixtures.ICP_NAME, industry="Beauty", priority=10, enabled=True, sources=[], any_of=[], none_of=[],
                    website_any_of=[], instagram_any_of=[], require_all=False, search_terms=[], requires_website=False,
                    places=[], created_at=now, updated_at=now,
                ).returning(icps.c.id))).scalar_one()  # fmt: skip

        async with get_sessionmaker()() as s:
            ws = await s.scalar(select(Workspace).where(Workspace.name == fixtures.WORKSPACE_NAME))
            if ws is None:
                ws = Workspace(id=stable_id("workspace"), name=fixtures.WORKSPACE_NAME, description="Coldbrew E2E harness")
                s.add(ws)
                await s.flush()

            for account in fixtures.ACCOUNTS:
                user = await s.scalar(select(User).where(User.email == account.email))
                if user is None:
                    user = User(id=stable_id(account.email), name=account.name, email=account.email, role=account.role, status="active")
                    s.add(user)
                user.auth_user_id, user.role, user.status = auth_ids[account.email], account.role, "active"
                await s.flush()
                member = await s.get(WorkspaceMember, (ws.id, user.id))
                if account.in_workspace and member is None:
                    s.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id))

            if await s.scalar(select(Persona).where(Persona.workspace_id == ws.id, Persona.name == fixtures.PERSONA_NAME)) is None:
                s.add(Persona(workspace_id=ws.id, name=fixtures.PERSONA_NAME, title="Growth", signature=fixtures.PERSONA_SIGNATURE))

            if await s.scalar(select(Exclusion).where(Exclusion.key_type == "domain", Exclusion.key_value == fixtures.BLOCKED_DOMAIN)) is None:
                s.add(Exclusion(key_type="domain", key_value=fixtures.BLOCKED_DOMAIN, reason="do_not_contact", note="E2E do-not-contact"))

            for spec in fixtures.SEED_LEADS:
                query = select(Lead).where(Lead.workspace_id == ws.id)
                query = query.where(Lead.email == spec.email) if spec.email else query.where(Lead.linkedin_url == spec.linkedin_url)
                lead = await s.scalar(query)
                if lead is None:
                    lead = Lead(workspace_id=ws.id, lead_intel_icp_id=icp_id, first_name=spec.first_name, last_name=spec.last_name,
                                email=spec.email, title="Owner", company=spec.company,
                                domain=spec.company_domain or (spec.email or "@").split("@")[1] or None,
                                linkedin_url=spec.linkedin_url, origin="manual",
                                status="approved" if spec.first_email else "imported")  # fmt: skip
                    s.add(lead)
                    await s.flush()
                if spec.first_email and await s.scalar(select(Email.id).where(Email.lead_id == lead.id, Email.step == 1)) is None:
                    subject, body = spec.first_email
                    s.add(Email(workspace_id=ws.id, lead_id=lead.id, step=1, subject=subject, body=body, status="approved",
                                approved_at=now, confidence=90))  # fmt: skip
            await s.commit()

            # Warm-up window: every day, all day, so warm-up tests pass at any real time (research R6 rule 3).
            from dataclasses import replace

            await save(s, ws.id, replace(DEFAULTS, warmup_timezone="UTC", warmup_start="00:00", warmup_end="23:59",
                                         warmup_days=[1, 2, 3, 4, 5, 6, 7]))  # fmt: skip
            return {"workspace_id": str(ws.id), "icp_id": str(icp_id)}
    finally:
        await get_engine().dispose()


def seed(auth_ids: dict[str, UUID] | None = None) -> dict[str, str]:
    """`auth_ids` from an earlier seed in this process skips re-creating the sign-ins (they survive a reset)."""
    safety.require(dict(os.environ))
    return asyncio.run(_seed_rows(auth_ids or auth_users()))


def auth_users() -> dict[str, UUID]:
    return _auth_users()


async def _add_many(n: int) -> list[str]:
    from sqlalchemy import select

    from database import get_engine, get_sessionmaker
    from models import Email, Lead, Workspace

    now = datetime.now(UTC)
    try:
        async with get_sessionmaker()() as s:
            ws = await s.scalar(select(Workspace).where(Workspace.name == fixtures.WORKSPACE_NAME))
            assert ws is not None, "seed first"
            icp_id = await s.scalar(select(Lead.lead_intel_icp_id).where(Lead.workspace_id == ws.id).limit(1))
            for spec in fixtures.MANY_LEADS[:n]:
                if await s.scalar(select(Lead.id).where(Lead.workspace_id == ws.id, Lead.email == spec.email)) is not None:
                    continue
                lead = Lead(workspace_id=ws.id, lead_intel_icp_id=icp_id, first_name=spec.first_name, last_name=spec.last_name,
                            email=spec.email, title="Owner", company=spec.company, domain=spec.company_domain, origin="manual",
                            status="approved")  # fmt: skip
                s.add(lead)
                await s.flush()
                subject, body = spec.first_email  # type: ignore[misc]
                s.add(Email(workspace_id=ws.id, lead_id=lead.id, step=1, subject=subject, body=body, status="approved",
                            approved_at=now, confidence=90))  # fmt: skip
            await s.commit()
        return [spec.key for spec in fixtures.MANY_LEADS[:n]]
    finally:
        await get_engine().dispose()


def add_many_leads(n: int) -> list[str]:
    """Phase 3 (specs/004-sequence-variants): the first n of the 40 bulk leads (many01…), approved with an email 1, in
    the seed workspace. Only tests that need many leads call it, so the shared seed stays as it was."""
    safety.require(dict(os.environ))
    return asyncio.run(_add_many(min(n, len(fixtures.MANY_LEADS))))
