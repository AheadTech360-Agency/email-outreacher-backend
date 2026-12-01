"""The safety gate (research R8, FR-004): before the harness connects to anything, every setting must point at the
local harness. One unsafe setting stops everything, naming the setting."""

import sys
from pathlib import Path
from urllib.parse import urlsplit

from harness.settings import E2E_DIR, LOCAL_HOSTS, PORTS, PROVIDER_KEYS

EXIT_UNSAFE = 3


def _url_problem(name: str, value: str, port: int) -> str | None:
    parts = urlsplit(value or "")
    host = (parts.hostname or "").lower()
    if host not in LOCAL_HOSTS or parts.port != port:
        where = f"{host}:{parts.port}" if host else (value or "nothing")
        return f"{name} points to {where}, not the harness (127.0.0.1:{port})."
    return None


def check(settings: dict[str, str], e2e_dir: Path = E2E_DIR) -> list[str]:
    """Every unsafe setting, as a sentence. Empty means safe."""
    problems: list[str] = []
    if settings.get("ENVIRONMENT") != "e2e":
        problems.append(f"ENVIRONMENT is {settings.get('ENVIRONMENT')!r}; the harness only runs with 'e2e'.")
    if settings.get("DB_SCHEMA") != "outreach":
        problems.append(f"DB_SCHEMA is {settings.get('DB_SCHEMA')!r}; the harness database uses 'outreach'.")
    for name, port in (("DATABASE_URL", PORTS["supabase_db"]), ("SUPABASE_URL", PORTS["supabase_api"]),
                       ("SUPABASE_JWKS_URL", PORTS["supabase_api"]), ("NEXT_PUBLIC_SUPABASE_URL", PORTS["supabase_api"]),
                       ("BACKEND_URL", PORTS["api"])):  # fmt: skip
        if problem := _url_problem(name, settings.get(name, ""), port):
            problems.append(problem)
    for origin in filter(None, (settings.get("AUTHORIZED_URLS") or "").split(",")):
        if problem := _url_problem("AUTHORIZED_URLS", origin.strip(), PORTS["web"]):
            problems.append(problem)
    allow = {h.strip().lower() for h in (settings.get("MAIL_HOST_ALLOWLIST") or "").split(",") if h.strip()}
    if not allow <= LOCAL_HOSTS:
        problems.append(f"MAIL_HOST_ALLOWLIST contains {sorted(allow - LOCAL_HOSTS)}; only localhost and 127.0.0.1 are allowed.")
    if (settings.get("OWN_SOCIAL_LIVE") or "").lower() not in ("", "false", "0"):
        problems.append("OWN_SOCIAL_LIVE is on; LinkedIn and Instagram sending must stay off in the harness.")
    for key in PROVIDER_KEYS:
        if settings.get(key):
            problems.append(f"{key} is set; the harness never calls outside services, so it must be empty.")
    cert = settings.get("SSL_CERT_FILE") or ""
    if not cert or not Path(cert).is_file():
        problems.append(f"SSL_CERT_FILE ({cert or 'not set'}) isn't the harness's certificate bundle. Run `up` again.")
    if (e2e_dir / ".env").exists():
        problems.append(f"{e2e_dir / '.env'} exists; the backend would read it. Remove it.")
    return problems


def require(settings: dict[str, str]) -> None:
    """Stop the process (exit code 3) when any setting is unsafe. Nothing has been started or connected yet."""
    problems = check(settings)
    if problems:
        for p in problems:
            print(f"UNSAFE SETTING: {p} Nothing was started.", file=sys.stderr)
        raise SystemExit(EXIT_UNSAFE)
