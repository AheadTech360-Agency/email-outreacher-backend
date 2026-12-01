"""specs/009-go-live T002 (FR-001–FR-004, SC-001, SC-002): the go-live check, run against the harness.

The harness is not production, so some checks must fail or warn here (http webhooks are allowed, links are http, the
unsubscribe key isn't its own); the database checks must pass. Above all, no secret's value is ever printed."""

import os
import subprocess
import time

from harness.settings import BACKEND

NAMES = ["Required settings", "Unsubscribe key", "ENVIRONMENT", "Dashboard links", "Webhooks over http", "Response cache vs sign-out", "Reply tagging",
         "Live switches", "Tick", "Migrations", "Sessions readable", "Vault", "Mailboxes", "Broker"]  # fmt: skip


def _run() -> tuple[int, str, float]:
    start = time.monotonic()
    done = subprocess.run([str(BACKEND / ".venv" / "Scripts" / "python.exe"), "scripts/golive_check.py"], cwd=BACKEND, env=dict(os.environ),
                          capture_output=True, text=True, timeout=120)  # fmt: skip
    return done.returncode, done.stdout + done.stderr, time.monotonic() - start


def _levels(output: str) -> dict[str, str]:
    found = {}
    for line in output.splitlines():
        level, _, rest = line.partition("  ")
        for name in NAMES:
            if rest.strip().startswith(name):
                found[name] = level.strip()
    return found


def test_the_check_against_the_harness(fresh) -> None:
    code, output, took = _run()
    levels = _levels(output)
    assert set(levels) == set(NAMES), output
    assert took < 30
    assert (levels["Migrations"], levels["Sessions readable"], levels["Vault"]) == ("PASS", "PASS", "PASS"), output
    assert levels["Webhooks over http"] == "FAIL"  # the harness allows http for its local receiver; production mustn't
    assert levels["Dashboard links"] == "FAIL"  # http://localhost
    assert levels["Live switches"] == "PASS"  # the harness sends and warms "live" to GreenMail
    assert code == 1


def test_no_secret_is_ever_printed(fresh) -> None:
    _, output, _ = _run()
    for name in ("API_SECRET", "SUPABASE_SERVICE_ROLE_KEY", "DATABASE_URL", "HARNESS_MAILBOX_PASSWORD", "HARNESS_ACCOUNT_PASSWORD"):
        value = os.environ.get(name, "")
        assert len(value) >= 8 and value not in output, name
