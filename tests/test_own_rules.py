"""services/own_rules.py: the pure rules behind Coldbrew's own sending (specs/002-sending-rules research R2, R5, R8, R9)."""

from uuid import uuid4

import pytest

from services import own_rules as r


# ---------- Company domain (R5) ----------


@pytest.mark.parametrize(("website", "domain", "email", "want"), [
    ("https://www.acme.com/about", None, "ana@acme.com", "acme.com"),       # the website wins
    (None, "Shop.Acme.com", "ana@other.com", "acme.com"),                   # registrable part of the company domain
    (None, None, "ben@eu.acme.com", "acme.com"),                            # else the email's
    (None, None, "x@clinic.co.uk", "clinic.co.uk"),                         # two-part public suffix
    (None, None, "x@mail.clinic.co.uk", "clinic.co.uk"),
    (None, None, "freelancer@gmail.com", None),                             # free mail is never a company
    (None, None, "someone@yahoo.co.uk", None),
    ("", "", "", None),
])  # fmt: skip
def test_company_domain(website, domain, email, want) -> None:
    assert r.company_domain(website=website, domain=domain, email=email) == want


# ---------- Keys an address is matched by (R8) ----------


def test_address_keys_include_every_parent_domain() -> None:
    keys = r.address_keys("ana@eu.acme.com")
    assert ("email", "ana@eu.acme.com") in keys
    assert ("domain", "eu.acme.com") in keys
    assert ("domain", "acme.com") in keys
    assert ("domain", "com") not in keys  # never a bare top-level domain


def test_address_keys_add_the_company_domain() -> None:
    keys = r.address_keys("ana@gmail.com", "Acme.com")
    assert ("domain", "acme.com") in keys and ("domain", "gmail.com") in keys


def test_address_keys_of_nothing() -> None:
    assert r.address_keys(None) == []


# ---------- Unsubscribe token (R9) ----------


def test_a_token_reads_back_its_enrollment() -> None:
    key, enrollment = b"k" * 32, uuid4()
    assert r.read_token(r.make_token(enrollment, key), key) == enrollment


def test_any_changed_character_makes_a_token_invalid() -> None:
    key, enrollment = b"k" * 32, uuid4()
    token = r.make_token(enrollment, key)
    for i in range(len(token)):
        changed = token[:i] + ("A" if token[i] != "A" else "B") + token[i + 1:]
        assert r.read_token(changed, key) is None, i


def test_a_token_from_another_key_is_invalid() -> None:
    enrollment = uuid4()
    assert r.read_token(r.make_token(enrollment, b"a" * 32), b"b" * 32) is None


@pytest.mark.parametrize("junk", ["", ".", "abc", "abc.def", "x" * 500, "../../etc", "%00"])
def test_junk_is_not_a_token(junk) -> None:
    assert r.read_token(junk, b"k" * 32) is None


def test_the_key_is_derived_from_the_api_secret_when_not_set() -> None:
    assert r.unsubscribe_key(None, "secret-1") == r.unsubscribe_key("", "secret-1")
    assert r.unsubscribe_key(None, "secret-1") != r.unsubscribe_key(None, "secret-2")
    assert r.unsubscribe_key("own", "secret-1") != r.unsubscribe_key(None, "secret-1")


# ---------- Schedules (R2) ----------


def test_an_old_schedule_becomes_the_same_window_on_each_of_its_days() -> None:
    out = r.normalize_schedule({"timezone": "America/New_York", "start": "09:00", "end": "17:00", "days": [1, 2, 3]})
    assert out == {"timezone": "America/New_York",
                   "hours": {"1": {"start": "09:00", "end": "17:00"}, "2": {"start": "09:00", "end": "17:00"},
                             "3": {"start": "09:00", "end": "17:00"}}}  # fmt: skip


def test_per_day_hours_are_kept() -> None:
    raw = {"timezone": "UTC", "hours": {"1": {"start": "08:00", "end": "12:00"}, "2": {"start": "13:00", "end": "17:00"}}}
    assert r.normalize_schedule(raw) == raw


@pytest.mark.parametrize("raw", [
    {"timezone": "UTC", "hours": {}},                                          # no day on
    {"timezone": "UTC", "hours": {"1": {"start": "12:00", "end": "08:00"}}},   # ends before it starts
    {"timezone": "UTC", "hours": {"8": {"start": "08:00", "end": "12:00"}}},   # no day 8
    {"timezone": "Mars/Olympus", "hours": {"1": {"start": "08:00", "end": "12:00"}}},
    {"timezone": "UTC", "hours": {"1": {"start": "8am", "end": "12:00"}}},
])  # fmt: skip
def test_bad_schedules_are_refused(raw) -> None:
    with pytest.raises(ValueError):
        r.normalize_schedule(raw)


def test_no_schedule_is_the_default_window() -> None:
    out = r.normalize_schedule(None)
    assert out["timezone"] == "America/New_York" and set(out["hours"]) == {"1", "2", "3", "4", "5", "6"}


# ---------- Capacity (data-model §10) ----------


def test_capacity_from_hours_and_delay() -> None:
    hours = {"1": {"start": "08:00", "end": "18:00"}}  # a 10-hour day
    out = r.capacity(hours, min_gap=2, max_gap=5, mailbox_limits=[200, 200])
    assert out == {"perMailboxPerDay": 171, "mailboxes": 2, "perDay": 342, "windowHours": 10.0}  # 600 min / 3.5


def test_capacity_is_capped_by_each_mailboxs_own_limit() -> None:
    hours = {"1": {"start": "08:00", "end": "18:00"}}
    out = r.capacity(hours, min_gap=2, max_gap=5, mailbox_limits=[18, 30])
    assert out["perMailboxPerDay"] == 171 and out["perDay"] == 48


def test_capacity_uses_the_longest_day() -> None:
    hours = {"1": {"start": "09:00", "end": "11:00"}, "2": {"start": "09:00", "end": "17:00"}}
    assert r.capacity(hours, min_gap=10, max_gap=10, mailbox_limits=[500])["perMailboxPerDay"] == 48
