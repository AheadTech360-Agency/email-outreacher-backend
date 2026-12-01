"""Sender-account passwords in Supabase Vault: the only code that writes or reads vault.secrets.

Vault encrypts each secret at rest with a key Supabase holds outside the database; our eo_sender_accounts row keeps
only the secret's id. A password is read back only here, server-side, at the moment a mailbox is signed in to, and it
is never returned by any API. Approved by the user on 2026-11-10 ("Supabase Vault"), for these credentials only.

Since 2026-11-30 also outbound webhook signing secrets (specs/008-security-team), approved by the user that day
("Vault mein"): named coldbrew/webhook/{endpoint id}, shown to an admin only when made or rotated, read only to sign a
delivery (services/webhooks_out.py).

Every call runs in the caller's session, so a password and the account it belongs to are saved, or rolled back,
together.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

PREFIX = "coldbrew/sender"


WEBHOOK_PREFIX = "coldbrew/webhook"


def webhook_secret_name(endpoint_id: UUID) -> str:
    return f"{WEBHOOK_PREFIX}/{endpoint_id}"


def secret_name(account_id: UUID, kind: str) -> str:
    """Vault names are unique: one per account and kind (smtp | imap)."""
    return f"{PREFIX}/{account_id}/{kind}"


class Vault:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, secret: str, name: str, description: str = "") -> UUID:
        return await self.session.scalar(
            text("select vault.create_secret(:secret, :name, :description)"),
            {"secret": secret, "name": name, "description": description},
        )

    async def update(self, secret_id: UUID, secret: str) -> None:
        await self.session.execute(text("select vault.update_secret(:id, :secret)"), {"id": secret_id, "secret": secret})

    async def read(self, secret_id: UUID | None) -> str | None:
        if secret_id is None:
            return None
        return await self.session.scalar(text("select decrypted_secret from vault.decrypted_secrets where id = :id"), {"id": secret_id})

    async def delete(self, secret_id: UUID | None, prefix: str = PREFIX) -> None:
        """Only one of Coldbrew's own secrets (a sender's, or with WEBHOOK_PREFIX a webhook's), by its id and name prefix:
        never anyone else's."""
        if prefix not in (PREFIX, WEBHOOK_PREFIX):
            raise ValueError("Not one of Coldbrew's secret prefixes.")
        if secret_id is not None:
            await self.session.execute(
                text("delete from vault.secrets where id = :id and name like :prefix"), {"id": secret_id, "prefix": f"{prefix}/%"}
            )

    async def put(self, current: UUID | None, secret: str, name: str, description: str = "") -> UUID:
        """Save a password: a new secret, or the account's existing one replaced."""
        if current is None:
            return await self.create(secret, name, description)
        await self.update(current, secret)
        return current


async def reachable(conn) -> bool:
    """Whether Vault answers on this connection or session (the go-live check, scripts/golive_check.py): reads nothing."""
    try:
        await conn.execute(text("select count(*) from vault.decrypted_secrets where false"))
        return True
    except Exception:  # noqa: BLE001 - any refusal means "not reachable"
        return False
