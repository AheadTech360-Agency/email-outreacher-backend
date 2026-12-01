"""specs/008-security-team T003 (research R2): outbound webhook signing, retry waits and the URL rule. No network."""

from datetime import timedelta

import pytest

from services.webhooks import verify
from services.webhooks_out import MAX_ATTEMPTS, check_url, next_wait, sign


def test_a_signed_body_verifies_with_the_same_secret_and_not_another() -> None:
    body = b'{"event": "reply"}'
    header = sign("whsec_one", body, now=1_700_000_000)
    assert header.startswith("t=1700000000,v1=")
    assert verify("whsec_one", header, body, now=1_700_000_010)
    assert not verify("whsec_two", header, body, now=1_700_000_010)
    assert not verify("whsec_one", header, b'{"event": "bounce"}', now=1_700_000_010)


def test_retry_waits_grow_then_stop_after_six_attempts() -> None:
    assert MAX_ATTEMPTS == 6
    assert [next_wait(n) for n in range(1, 6)] == [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2),
                                                   timedelta(hours=6)]  # fmt: skip
    assert next_wait(6) is None


@pytest.mark.parametrize("url", ["https://hooks.example.com/coldbrew", "https://crm.example.org:8443/in?x=1"])
def test_public_https_urls_are_accepted(url: str) -> None:
    assert check_url(url, allow_http=False) is None


@pytest.mark.parametrize("url", ["http://hooks.example.com/x", "https://localhost/x", "https://127.0.0.1/x", "https://10.0.0.1/x",
                                 "https://192.168.1.5/x", "ftp://example.com", "not a url", ""])  # fmt: skip
def test_insecure_or_private_urls_are_refused(url: str) -> None:
    assert check_url(url, allow_http=False)


def test_the_harness_may_use_a_local_http_receiver() -> None:
    assert check_url("http://127.0.0.1:4555/hooks", allow_http=True) is None
