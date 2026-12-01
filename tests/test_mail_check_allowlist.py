"""MAIL_HOST_ALLOWLIST: the E2E harness's only way past the private-address guard on mailbox connection tests
(specs/001-sending-e2e-harness, contracts/product-changes.md). Outside ENVIRONMENT=e2e it changes nothing, and in
production it stops the app from starting."""

import pytest

from config import Settings
from services import mail_check


def settings(**values) -> Settings:
    # Never the developer's .env: only what the test says.
    return Settings(_env_file=None, **values)


@pytest.fixture
def use(monkeypatch):
    def apply(**values) -> None:
        monkeypatch.setattr(mail_check, "get_settings", lambda: settings(**values))

    return apply


def test_localhost_is_refused_by_default(use) -> None:
    use(environment="development")
    assert "private address" in (mail_check.public_host("localhost") or "")


def test_the_allowlist_is_ignored_outside_the_harness(use) -> None:
    use(environment="development", mail_host_allowlist="localhost")
    assert "private address" in (mail_check.public_host("localhost") or "")


def test_the_harness_may_reach_an_allowlisted_host(use) -> None:
    use(environment="e2e", mail_host_allowlist="localhost, 127.0.0.1")
    assert mail_check.public_host("localhost") is None
    assert mail_check.public_host("LOCALHOST") is None
    assert mail_check.public_host("127.0.0.1") is None


def test_the_harness_still_refuses_hosts_not_on_the_list(use) -> None:
    use(environment="e2e", mail_host_allowlist="localhost")
    assert "private address" in (mail_check.public_host("10.0.0.5") or "")


def test_an_allowlist_in_production_stops_startup() -> None:
    with pytest.raises(ValueError, match="MAIL_HOST_ALLOWLIST"):
        settings(environment="production", mail_host_allowlist="localhost")


def test_production_without_an_allowlist_starts() -> None:
    assert settings(environment="production").mail_host_allow == set()
