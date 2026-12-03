"""The harness's settings (data-model §1): generated once per `up` into e2e/.state/harness.env, read by every harness
process. The apps' own .env / .env.local are never read: harness processes run with their working directory in e2e/
and get a clean environment from process_env() (research R8)."""

import os
import secrets
import sys
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parents[1]
REPO = E2E_DIR.parent
BACKEND = REPO / "email-outreacher-backend-master"
FRONTEND = REPO / "email-outreacher-master"
STATE = E2E_DIR / ".state"
ENV_FILE = STATE / "harness.env"

SUPABASE_CLI = "supabase@2.122.1"
SUPABASE_EXCLUDE = "realtime,storage-api,imgproxy,mailpit,postgrest,postgres-meta,studio,edge-runtime,logflare,vector,supavisor"
COMPOSE_PROJECT = "coldbrew-e2e"

# research R12. The same numbers are in e2e/docker-compose.yml and e2e/supabase/config.toml.
PORTS = {
    "smtp": 3025, "imap": 3143, "smtps": 3465, "imaps": 3993, "greenmail_api": 8180,
    "supabase_api": 55421, "supabase_db": 55422, "api": 8100, "web": 3100,
    "smtp_gate": 3466,  # harness/smtp_gate.py: refuses chosen recipients, relays the rest to GreenMail (Phase 1)
}  # fmt: skip
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
# What harness mailboxes connect to: an address in the test certificate (it has DNS:localhost and IP:127.0.0.1). Not
# "localhost": on Windows that tries IPv6 ::1 first, where nothing listens, and every connection waits ~2s for it.
MAIL_HOST = "127.0.0.1"

# Every outside, paid or real-world service the backend can call. In the harness each is set, explicitly, to empty.
PROVIDER_KEYS = [
    "ANTHROPIC_API_KEY", "APOLLO_API_KEY", "APIFY_TOKEN", "GOOGLE_PLACES_API_KEY", "JINA_API_KEY", "BRAVE_API_KEY",
    "OPENAI_API_KEY", "CHEAPSEQUENCER_API_KEY", "CHEAPINBOXES_API_KEY", "CHEAPSEQUENCER_WEBHOOK_SECRET",
    "UNIPILE_DSN", "UNIPILE_API_KEY", "SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "NOTIFY_EMAILS",
]  # fmt: skip

# What a child process may inherit from the developer's environment: enough for Windows, Node and Python to run.
INHERIT = ["PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE",
           "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMPUTERNAME",
           "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "DOCKER_HOST"]  # fmt: skip


def build(supabase: dict[str, str], ssl_cert_file: Path) -> dict[str, str]:
    """Every harness setting. `supabase` is `supabase status -o json` (DB_URL, API_URL, PUBLISHABLE_KEY, SERVICE_ROLE_KEY)."""
    api = supabase["API_URL"].rstrip("/")
    web = [f"http://localhost:{PORTS['web']}", f"http://127.0.0.1:{PORTS['web']}"]
    values = {
        # Backend
        "ENVIRONMENT": "e2e",
        "DATABASE_URL": supabase["DB_URL"],
        "DB_SCHEMA": "outreach",
        "SUPABASE_URL": api,
        "SUPABASE_SERVICE_ROLE_KEY": supabase["SERVICE_ROLE_KEY"],
        "SUPABASE_JWKS_URL": f"{api}/auth/v1/.well-known/jwks.json",
        "API_SECRET": secrets.token_urlsafe(48),
        "AUTHORIZED_URLS": ",".join(web),
        "MAIL_HOST_ALLOWLIST": ",".join(sorted(LOCAL_HOSTS)),
        "OWN_SENDING_LIVE": "true",
        "OWN_WARMUP_LIVE": "true",
        "WEBHOOKS_ALLOW_HTTP": "true",  # specs/008-security-team: the tests' local webhook receiver is http on 127.0.0.1
        # Who new ICPs are "created by" in Lead Intel's table (a plain id there): fictional, so POST /icps works
        # (specs/010-coldbrew-own-sending: an ICP gets its campaign at once).
        "LEAD_INTEL_ICP_CREATED_BY": "00000000-0000-4000-8000-0000000e2e01",
        "OWN_SOCIAL_LIVE": "false",
        # Ticks run on demand (harness tick), never on a timer, and nothing is queued: no Redis.
        "CELERY_BROKER_URL": "memory://",
        "REDIS_URL": "redis://127.0.0.1:1/0",
        # Ticks run in another process, so the API must never answer from its in-memory cache.
        "RESPONSE_CACHE_SECONDS": "0",
        "APP_URL": web[0],
        "SSL_CERT_FILE": str(ssl_cert_file),
        # Frontend (next build / next start)
        "BACKEND_URL": f"http://127.0.0.1:{PORTS['api']}",
        "NEXT_PUBLIC_SUPABASE_URL": api,
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": supabase["PUBLISHABLE_KEY"],
        "NEXT_DIST_DIR": ".next-e2e",
        "NEXT_TELEMETRY_DISABLED": "1",
        # Next.js fills in from the frontend's own .env.local only what the process doesn't set, so every variable the
        # frontend reads (its .env.example) is set here, empty where the harness has no value.
        "CONFIG_HOSTS": "",
        "NEXT_PUBLIC_CONFIG_URL": "",
        "NEXT_PUBLIC_APP_URL": "",
        # The harness's own values (data-model §2–3): fictional, random per `up`, local only.
        "HARNESS_MAILBOX_PASSWORD": secrets.token_urlsafe(18),
        "HARNESS_ACCOUNT_PASSWORD": secrets.token_urlsafe(18),
        "HARNESS_KEYSTORE_PASSWORD": secrets.token_urlsafe(18),
        "HARNESS_SUPABASE_PUBLISHABLE_KEY": supabase["PUBLISHABLE_KEY"],
    }
    values.update({key: "" for key in PROVIDER_KEYS})
    return values


def write_env(values: dict[str, str], path: Path = ENV_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Generated by e2e\\harness.cmd up. Local test values only. Deleted by `down`."]
    lines += [f"{k}={v}" for k, v in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load(path: Path | None = None) -> dict[str, str]:
    """The harness settings. HARNESS_ENV_FILE points at another file (the safety tests use it); default ENV_FILE."""
    path = path or Path(os.environ.get("HARNESS_ENV_FILE") or ENV_FILE)
    if not path.exists():
        raise FileNotFoundError(f"{path} doesn't exist. Run e2e\\harness.cmd up first.")
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key] = value
    return out


def process_env(values: dict[str, str]) -> dict[str, str]:
    """A clean environment for a harness child process: the OS basics, then only harness settings."""
    env = {k: os.environ[k] for k in INHERIT if k in os.environ}
    env.update(values)
    env["PYTHONPATH"] = str(BACKEND)
    env["PYTHONUTF8"] = "1"
    return env


def activate(values: dict[str, str]) -> None:
    """Use the harness settings in *this* process (tick runner, backend suite): before the backend's config is imported,
    so its cached settings are the harness's. Variables from the developer's shell that the backend reads are replaced."""
    if "config" in sys.modules:
        sys.modules["config"].get_settings.cache_clear()
    for key in list(os.environ):
        if key in values or key in PROVIDER_KEYS:
            del os.environ[key]
    os.environ.update(values)
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
