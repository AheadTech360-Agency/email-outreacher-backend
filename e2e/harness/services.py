"""Starting, stopping and checking the harness's services (contracts/harness-cli.md, research R2, R9, R12):
GreenMail (Docker Compose), the Supabase local stack (Supabase CLI), the API (uvicorn) and the frontend (next start)."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from harness.settings import (
    BACKEND, COMPOSE_PROJECT, E2E_DIR, FRONTEND, PORTS, STATE, SUPABASE_CLI, SUPABASE_EXCLUDE, process_env,
)  # fmt: skip

EXIT_DOCKER = 2
EXIT_PORT = 4
EXIT_NOT_READY = 5

LOGS = STATE / "logs"
PIDS = STATE / "pids.json"
COMPOSE = E2E_DIR / "docker-compose.yml"
NEXT_BIN = FRONTEND / "node_modules" / "next" / "dist" / "bin" / "next"
DETACHED = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)


def fail(code: int, message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(code)


def _exe(name: str) -> str:
    path = shutil.which(name)
    if not path:
        fail(EXIT_DOCKER if name == "docker" else 1, f"{name} isn't on PATH.")
    return path  # type: ignore[return-value]


def run(args: list[str], cwd: Path = E2E_DIR, env: dict[str, str] | None = None, check: bool = True, quiet: bool = False,
        timeout: float | None = None) -> subprocess.CompletedProcess:  # fmt: skip
    res = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and res.returncode != 0:
        if not quiet:
            print(res.stdout[-3000:], res.stderr[-3000:], sep="\n", file=sys.stderr)
        raise subprocess.CalledProcessError(res.returncode, args, res.stdout, res.stderr)
    return res


# ---------- Checks ----------


def docker_ready() -> None:
    try:
        res = run([_exe("docker"), "info", "--format", "{{.ServerVersion}}"], check=False, timeout=30)
    except subprocess.TimeoutExpired:
        res = None
    if res is None or res.returncode != 0:
        fail(EXIT_DOCKER, "Docker isn't running. Start Docker Desktop, wait until it says it's running, then run this again.")


def _who_listens(port: int) -> str:
    res = run(["netstat", "-ano", "-p", "TCP"], check=False)
    for line in res.stdout.splitlines():
        cols = line.split()
        if len(cols) >= 5 and cols[1].endswith(f":{port}") and cols[3] == "LISTENING":
            pid = cols[4]
            task = run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], check=False).stdout.strip()
            name = task.split(",")[0].strip('"') if task.startswith('"') else "unknown program"
            return f"{name} (PID {pid})"
    return "another program"


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ports_free(ports: list[int]) -> None:
    for port in ports:
        if port_in_use(port):
            fail(EXIT_PORT, f"Port {port} is in use by {_who_listens(port)}. Stop it (or run e2e\\harness.cmd down if an old "
                            "harness is still up), then run this again.")  # fmt: skip


def http_ok(url: str, timeout: float = 3) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as res:
            return 200 <= res.status < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_ready(name: str, check: Callable[[], bool], timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(1)
    fail(EXIT_NOT_READY, f"{name} didn't become ready within {timeout:.0f}s. Its log is in {LOGS}.")


# ---------- Supabase local stack ----------


def _supabase(*args: str, **kw) -> subprocess.CompletedProcess:
    return run([_exe("npx"), "-y", SUPABASE_CLI, *args, "--workdir", str(E2E_DIR)], **kw)


def ensure_signing_key() -> None:
    """The ES256 key local Auth signs with (research T005: the keys file must exist before gen signing-key)."""
    keys = STATE / "supabase" / "signing_keys.json"
    if keys.exists() and json.loads(keys.read_text(encoding="utf-8") or "[]"):
        return
    keys.parent.mkdir(parents=True, exist_ok=True)
    keys.write_text("[]", encoding="utf-8")
    _supabase("gen", "signing-key", "--algorithm", "ES256", "--yes", timeout=300)


def supabase_start() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    res = _supabase("start", "--yes", "-x", SUPABASE_EXCLUDE, check=False, timeout=1800)
    (LOGS / "supabase-start.log").write_text(res.stdout + res.stderr, encoding="utf-8")
    if res.returncode != 0 and "already running" not in (res.stdout + res.stderr).lower():
        fail(EXIT_NOT_READY, f"The Supabase local stack didn't start. See {LOGS / 'supabase-start.log'}.")


def supabase_status() -> dict[str, str] | None:
    res = _supabase("status", "-o", "json", check=False, timeout=120)
    text = res.stdout
    if res.returncode != 0 or "{" not in text:
        return None
    try:
        return json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        return None


def supabase_stop() -> None:
    _supabase("stop", "--no-backup", check=False, timeout=600)


# ---------- GreenMail ----------


def _compose(*args: str, env: dict[str, str] | None = None, **kw) -> subprocess.CompletedProcess:
    full = dict(os.environ) | (env or {})
    return run([_exe("docker"), "compose", "-f", str(COMPOSE), "-p", COMPOSE_PROJECT, *args], env=full, **kw)


def greenmail_start(users: str, keystore_password: str) -> None:
    _compose("up", "-d", "--wait", env={"GREENMAIL_USERS": users, "GREENMAIL_KEYSTORE_PASSWORD": keystore_password}, timeout=600)


def greenmail_running() -> bool:
    res = run([_exe("docker"), "ps", "--filter", f"name={COMPOSE_PROJECT}-greenmail", "--format", "{{.Names}}"], check=False)
    return bool(res.stdout.strip())


def greenmail_stop() -> None:
    # The variables only have to be set for Compose to read the file; their values don't matter when stopping.
    _compose("down", "-v", env={"GREENMAIL_USERS": "x", "GREENMAIL_KEYSTORE_PASSWORD": "x"}, check=False, timeout=300)


# ---------- API and frontend (our own processes) ----------


def _pids() -> dict[str, int]:
    return json.loads(PIDS.read_text(encoding="utf-8")) if PIDS.exists() else {}


def _save_pid(name: str, pid: int) -> None:
    pids = _pids()
    pids[name] = pid
    PIDS.parent.mkdir(parents=True, exist_ok=True)
    PIDS.write_text(json.dumps(pids), encoding="utf-8")


def _spawn(name: str, args: list[str], cwd: Path, env: dict[str, str]) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    log = open(LOGS / f"{name}.log", "ab")  # noqa: SIM115 - handed to the child, which outlives us
    proc = subprocess.Popen(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            creationflags=DETACHED, close_fds=True)  # fmt: skip
    _save_pid(name, proc.pid)


def api_start(values: dict[str, str]) -> None:
    # Working directory e2e/: the backend reads .env from there, and there is none (research R8).
    args = [sys.executable, "-m", "uvicorn", "main:app", "--app-dir", str(BACKEND), "--host", "127.0.0.1", "--port", str(PORTS["api"])]
    _spawn("api", args, E2E_DIR, process_env(values))
    wait_ready("The harness API", lambda: http_ok(f"http://127.0.0.1:{PORTS['api']}/health"), 90)


def web_build(values: dict[str, str]) -> None:
    """next build into .next-e2e (research R9). Retried once: Next.js stops an agent-run command once to show an
    upgrade notice, and continues on the next run."""
    env = process_env(values)
    for attempt in (1, 2):
        res = run([_exe("node"), str(NEXT_BIN), "build"], cwd=FRONTEND, env=env, check=False, timeout=1200)
        (LOGS / "web-build.log").write_text(res.stdout + res.stderr, encoding="utf-8")
        if res.returncode == 0:
            return
        if attempt == 1 and "upgrade recommendation" in (res.stdout + res.stderr):
            continue
        fail(EXIT_NOT_READY, f"The frontend build failed. See {LOGS / 'web-build.log'}.")


def web_start(values: dict[str, str]) -> None:
    env = process_env(values)
    for attempt in (1, 2):
        _spawn("web", [_exe("node"), str(NEXT_BIN), "start", "-p", str(PORTS["web"]), "-H", "127.0.0.1"], FRONTEND, env)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if http_ok(f"http://localhost:{PORTS['web']}/config/login"):
                return
            if not _alive(_pids().get("web")):
                break  # stopped (the one-time upgrade notice): start once more
            time.sleep(1)
    fail(EXIT_NOT_READY, f"The harness frontend didn't start. See {LOGS / 'web.log'}.")


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    res = run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], check=False)
    return str(pid) in res.stdout


def gate_start(values: dict[str, str]) -> None:
    """The SMTP gate (harness/smtp_gate.py): refuses chosen recipients at send time, relays the rest to GreenMail."""
    env = process_env(values) | {"PYTHONPATH": f"{E2E_DIR}{os.pathsep}{BACKEND}"}
    _spawn("gate", [sys.executable, "-m", "harness.smtp_gate"], E2E_DIR, env)
    wait_ready("The SMTP gate", lambda: port_in_use(PORTS["smtp_gate"]), 30)


def stop_own(name: str) -> None:
    pid = _pids().get(name)
    if pid and _alive(pid):
        run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False)


# ---------- Status ----------


def status() -> dict[str, tuple[bool, str]]:
    """Fast checks only (ports and HTTP; no Supabase CLI call), so tests can ask before every run."""
    return {
        "mail server": (greenmail_running() and port_in_use(PORTS["imaps"]), f"localhost:{PORTS['smtps']} (SMTPS), :{PORTS['imaps']} (IMAPS)"),
        "database": (port_in_use(PORTS["supabase_db"]), f"127.0.0.1:{PORTS['supabase_db']}"),
        # The keys endpoint is public (no apikey needed through the gateway), so it doubles as Auth's health check.
        "sign-in": (http_ok(f"http://127.0.0.1:{PORTS['supabase_api']}/auth/v1/.well-known/jwks.json"),
                    f"http://127.0.0.1:{PORTS['supabase_api']}"),  # fmt: skip
        "API": (http_ok(f"http://127.0.0.1:{PORTS['api']}/health"), f"http://127.0.0.1:{PORTS['api']}/docs"),
        "dashboard": (http_ok(f"http://localhost:{PORTS['web']}/config/login"), f"http://localhost:{PORTS['web']}/config"),
        "SMTP gate": (port_in_use(PORTS["smtp_gate"]), f"127.0.0.1:{PORTS['smtp_gate']} (refuses @bounce.test, @later.test)"),
    }  # fmt: skip
