"""US1: the safety gate refuses anything that isn't the local harness (FR-004, FR-005, FR-008; US1 scenario 3).

The first tests check the gate on its own; the last runs the real command line with an unsafe settings file and
checks it stops before connecting to anything."""

import subprocess
import sys

import pytest

from harness import safety, settings

BASE = settings.build(
    {"DB_URL": "postgresql://postgres:postgres@127.0.0.1:55422/postgres", "API_URL": "http://127.0.0.1:55421",
     "PUBLISHABLE_KEY": "pk-local", "SERVICE_ROLE_KEY": "sk-local"},
    settings.STATE / "certs" / "bundle.pem",
)  # fmt: skip


def problems(**changes: str) -> list[str]:
    return safety.check(dict(BASE, **changes))


@pytest.fixture(autouse=True)
def _cert_present(tmp_path, monkeypatch):
    # The gate also wants the certificate bundle to exist; point it at a real file for these unit-level checks.
    bundle = tmp_path / "bundle.pem"
    bundle.write_text("test")
    BASE["SSL_CERT_FILE"] = str(bundle)


def test_the_harness_settings_are_safe() -> None:
    assert problems() == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DATABASE_URL", "postgresql://postgres.abcd:pw@aws-1-ap-northeast-2.pooler.supabase.com:6543/postgres"),
        ("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/postgres"),  # local, but not the harness's port
        ("SUPABASE_URL", "https://gfysabcdefgh.supabase.co"),
        ("NEXT_PUBLIC_SUPABASE_URL", "https://gfysabcdefgh.supabase.co"),
        ("BACKEND_URL", "https://coldbrew-api.up.railway.app"),
        ("AUTHORIZED_URLS", "https://coldbrew.vercel.app"),
    ],
)
def test_an_address_outside_the_harness_is_refused(name: str, value: str) -> None:
    found = problems(**{name: value})
    assert any(p.startswith(name) for p in found), found


def test_a_real_mail_host_on_the_allowlist_is_refused() -> None:
    assert any("MAIL_HOST_ALLOWLIST" in p for p in problems(MAIL_HOST_ALLOWLIST="localhost,smtp.gmail.com"))


@pytest.mark.parametrize("key", ["ANTHROPIC_API_KEY", "APOLLO_API_KEY", "APIFY_TOKEN", "CHEAPSEQUENCER_API_KEY", "SMTP_HOST"])
def test_any_outside_service_key_is_refused(key: str) -> None:
    assert any(p.startswith(key) for p in problems(**{key: "real-looking-value"}))


def test_social_sending_must_stay_off() -> None:
    assert any("OWN_SOCIAL_LIVE" in p for p in problems(OWN_SOCIAL_LIVE="true"))


def test_only_the_e2e_environment_runs() -> None:
    assert any("ENVIRONMENT" in p for p in problems(ENVIRONMENT="production"))
    assert any("DB_SCHEMA" in p for p in problems(DB_SCHEMA="public"))


def test_the_command_line_stops_before_connecting(tmp_path) -> None:
    unsafe = dict(BASE, DATABASE_URL="postgresql://postgres.abcd:pw@aws-1-ap-northeast-2.pooler.supabase.com:6543/postgres")
    env_file = tmp_path / "unsafe.env"
    settings.write_env(unsafe, env_file)
    env = settings.process_env({}) | {"HARNESS_ENV_FILE": str(env_file)}
    env["PYTHONPATH"] = str(settings.E2E_DIR)
    res = subprocess.run([sys.executable, "-m", "harness", "seed"], cwd=settings.E2E_DIR, env=env, capture_output=True,
                         text=True, timeout=60)  # fmt: skip
    assert res.returncode == safety.EXIT_UNSAFE, res.stderr
    assert "UNSAFE SETTING: DATABASE_URL points to aws-1-ap-northeast-2.pooler.supabase.com:6543" in res.stderr
    assert "Nothing was started." in res.stderr
