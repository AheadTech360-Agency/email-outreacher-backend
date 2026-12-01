"""Read-only workspace API keys (specs/008-security-team research R3). A key is shown once, when made; only its sha256
hash and its first 8 characters are kept, so it can be recognised but never read back."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import ApiKey

PREFIX = "cbk_"
SHOWN = 8  # characters kept to tell keys apart in lists
LAST_USED_EVERY = timedelta(minutes=1)  # "last used" is written at most this often


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """(the key, its shown prefix, its hash)."""
    key = PREFIX + secrets.token_urlsafe(32)
    return key, key[:SHOWN], hash_key(key)


async def find(session: AsyncSession, key: str, now: datetime | None = None) -> ApiKey | None:
    """The live key row for this key, or None (unknown or revoked). Marks it used."""
    if not key.startswith(PREFIX):
        return None
    now = now or datetime.now(UTC)
    row = await session.scalar(select(ApiKey).where(ApiKey.key_hash == hash_key(key), ApiKey.revoked_at.is_(None)))
    if row is not None and (row.last_used_at is None or now - row.last_used_at >= LAST_USED_EVERY):
        await session.execute(update(ApiKey).where(ApiKey.id == row.id).values(last_used_at=now))
        await session.commit()
    return row


class RateLimit:
    """Requests a minute per key, counted in this process (research R3: per API process, documented)."""

    def __init__(self, per_minute: int = 60) -> None:
        self.per_minute = per_minute
        self._seen: dict[UUID, list[float]] = {}

    def allow(self, key_id: UUID, now: float) -> bool:
        recent = [t for t in self._seen.get(key_id, []) if now - t < 60]
        if len(recent) >= self.per_minute:
            self._seen[key_id] = recent
            return False
        recent.append(now)
        self._seen[key_id] = recent
        return True


LIMIT = RateLimit()
