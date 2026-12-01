"""Go-live check (specs/009-go-live): is production ready to switch Coldbrew's own sending on?

Read-only: it reads the settings and asks the database, Vault and Redis questions. It changes nothing, and never prints
a secret's value, only whether it's set. Prints one line per check, PASS, WARN or FAIL with the reason, and exits 1
on any FAIL (WARNs don't fail it).

    python scripts/golive_check.py          # from the backend folder, with production's environment
"""

import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import get_settings  # noqa: E402

REQUIRED = ["DATABASE_URL", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_JWKS_URL", "API_SECRET", "AUTHORIZED_URLS"]


@dataclass
class Result:
    name: str
    level: str  # PASS | WARN | FAIL
    message: str


def _set(settings, name: str) -> bool:
    return bool(str(getattr(settings, name.lower(), None) or "").strip())


def _https(url: str) -> bool:
    try:
        return urlsplit(url.strip()).scheme == "https"
    except ValueError:
        return False


def settings_checks(settings) -> list[Result]:
    out = []
    missing = [n for n in REQUIRED if not _set(settings, n)]
    out.append(Result("Required settings", "FAIL" if missing else "PASS",
                      f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set" if missing else f"all {len(REQUIRED)} are set"))  # fmt: skip
    own = _set(settings, "UNSUBSCRIBE_SECRET")
    out.append(Result("Unsubscribe key", "PASS" if own else "WARN",
                      "UNSUBSCRIBE_SECRET is set" if own else "UNSUBSCRIBE_SECRET is empty: links are signed with a key derived from API_SECRET, "
                      "so changing API_SECRET later breaks every unsubscribe link already sent. Set its own, once."))  # fmt: skip
    env = (settings.environment or "").strip()
    out.append(Result("ENVIRONMENT", "PASS" if env == "production" else "WARN", f"is {env or 'empty'}" + ("" if env == "production" else ", not production")))
    links = [u for u in (settings.app_url or "").split(",") if u.strip()] + [u for u in (settings.authorized_urls or "").split(",") if u.strip()]
    plain = [u.strip() for u in links if not _https(u)]
    out.append(Result("Dashboard links", "FAIL" if plain or not links else "PASS",
                      f"not https: {', '.join(plain)}" if plain else ("APP_URL and AUTHORIZED_URLS are empty" if not links else "APP_URL and AUTHORIZED_URLS are https")))  # fmt: skip
    out.append(Result("Webhooks over http", "FAIL" if settings.webhooks_allow_http else "PASS",
                      "WEBHOOKS_ALLOW_HTTP is on (test-only): turn it off" if settings.webhooks_allow_http else "off"))  # fmt: skip
    cache = int(settings.response_cache_seconds or 0)
    out.append(Result("Response cache vs sign-out", "WARN" if cache > 0 else "PASS",
                      f"RESPONSE_CACHE_SECONDS={cache}: a signed-out device can re-read a page it just loaded for up to {cache} s on another API process"
                      if cache > 0 else "off: sign-out of other sessions is immediate everywhere"))  # fmt: skip
    out.append(Result("Reply tagging", "PASS" if _set(settings, "ANTHROPIC_API_KEY") else "WARN",
                      "ANTHROPIC_API_KEY is set" if _set(settings, "ANTHROPIC_API_KEY") else "ANTHROPIC_API_KEY is empty: replies stay Neutral"))  # fmt: skip
    live = {"OWN_SENDING_LIVE": settings.own_sending_live, "OWN_WARMUP_LIVE": settings.own_warmup_live}
    off = [k for k, v in live.items() if not v]
    out.append(Result("Live switches", "WARN" if off else "PASS",
                      ", ".join(f"{k} is {'on' if v else 'off (dry run)'}" for k, v in live.items())))  # fmt: skip
    tick = int(settings.own_sending_tick_seconds)
    out.append(Result("Tick", "WARN" if tick < 120 else "PASS", f"OWN_SENDING_TICK_SECONDS={tick}" + (" is short: sends may bunch" if tick < 120 else "")))
    return out


def _head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head() or "?"


async def database_checks(settings) -> list[Result]:
    from sqlalchemy import text

    from database import get_engine
    from models import OUTREACH_SCHEMA

    out = []
    if not _set(settings, "DATABASE_URL"):
        return [Result(n, "FAIL", "DATABASE_URL is not set") for n in ("Migrations", "Sessions readable", "Vault", "Mailboxes")]
    engine = get_engine()
    try:
        async with engine.connect() as conn:
            head = _head()
            try:
                current = (await conn.execute(text(f'select version_num from "{OUTREACH_SCHEMA}".eo_alembic_version'))).scalar()
            except Exception as exc:  # noqa: BLE001 - reported, not raised
                current = None
                await conn.rollback()
                out.append(Result("Migrations", "FAIL", f"couldn't read the revision: {exc.__class__.__name__}"))
            if current is not None or not out:
                out.append(Result("Migrations", "PASS" if current == head else "FAIL",
                                  f"at {current} (head)" if current == head else f"at {current}, expected {head}: run alembic upgrade head"))  # fmt: skip
            try:
                await conn.execute(text("select 1 from auth.sessions limit 1"))
                out.append(Result("Sessions readable", "PASS", "reachable"))
            except Exception as exc:  # noqa: BLE001
                await conn.rollback()
                out.append(Result("Sessions readable", "FAIL", f"{exc.__class__.__name__}: grant the database user select and delete on "
                                                               "auth.sessions (sign-out of other sessions needs it)"))  # fmt: skip
            from services.vault import reachable  # the only module that touches Vault

            if await reachable(conn):
                out.append(Result("Vault", "PASS", "reachable"))
            else:
                await conn.rollback()
                out.append(Result("Vault", "FAIL", "not reachable: enable Supabase Vault (mailbox passwords and webhook secrets)"))
            try:
                rows = (await conn.execute(text(f"""
                    select w.name,
                           count(*) filter (where a.pool = 'sending' and a.status = 'ok') as connected,
                           (select count(*) from "{OUTREACH_SCHEMA}".eo_sequences q where q.workspace_id = w.id and q.status = 'active') as active
                    from "{OUTREACH_SCHEMA}".eo_workspaces w left join "{OUTREACH_SCHEMA}".eo_sender_accounts a on a.workspace_id = w.id
                    group by w.id, w.name
                """))).all()  # fmt: skip
                short = [r.name for r in rows if r.active and not r.connected]
                total = sum(r.connected for r in rows)
                out.append(Result("Mailboxes", "WARN" if short or not total else "PASS",
                                  f"no connected sending mailbox in: {', '.join(short)}" if short
                                  else ("no connected sending mailbox yet" if not total else f"{total} connected sending mailboxes")))  # fmt: skip
            except Exception as exc:  # noqa: BLE001
                await conn.rollback()
                out.append(Result("Mailboxes", "FAIL", f"couldn't read mailboxes: {exc.__class__.__name__}"))
    except Exception as exc:  # noqa: BLE001
        out.append(Result("Database", "FAIL", f"couldn't connect: {exc.__class__.__name__}"))
    finally:
        await engine.dispose()
    return out


def broker_check(settings) -> Result:
    url = (settings.celery_broker_url or settings.redis_url or "").strip()
    if url.startswith("memory://"):
        return Result("Broker", "WARN", "in-memory broker: the worker's schedule won't run (fine only in tests)")
    try:
        import redis

        redis.Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3).ping()
        return Result("Broker", "PASS", "Redis answers")
    except Exception as exc:  # noqa: BLE001
        return Result("Broker", "FAIL", f"Redis doesn't answer ({exc.__class__.__name__}): the worker can't run")


def run() -> list[Result]:
    settings = get_settings()
    results = settings_checks(settings) + asyncio.run(database_checks(settings)) + [broker_check(settings)]
    return redact(results, settings)


def redact(results: list[Result], settings) -> list[Result]:
    """Belt and braces (FR-002): no secret value ever reaches the output, whatever a message quoted."""
    secrets = [str(getattr(settings, n, "") or "") for n in ("api_secret", "supabase_service_role_key", "unsubscribe_secret",
                                                              "anthropic_api_key", "database_url", "redis_url", "celery_broker_url")]  # fmt: skip
    secrets = [s for s in secrets if len(s) >= 8]
    for r in results:
        for s in secrets:
            r.message = r.message.replace(s, "[hidden]")
    return results


def main() -> int:
    results = run()
    width = max(len(r.name) for r in results)
    for r in results:
        print(f"{r.level:<4}  {r.name:<{width}}  {r.message}")
    fails = sum(r.level == "FAIL" for r in results)
    warns = sum(r.level == "WARN" for r in results)
    print(f"\n{len(results)} checks: {fails} FAIL, {warns} WARN. " + ("Fix the FAILs before switching sending on." if fails else "Ready, once the WARNs are what you expect."))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
