"""specs/008-security-team US1 (FR-001–FR-003, SC-001): a person's own sessions, signed out at once.

Each password sign-in is a new Supabase Auth session. The manager's earlier sessions (from other tests) are cleared
first, so the counts are exact."""

import pytest

from conftest import client_with_token, execute, ok, sign_in_token
from harness import fixtures

MANAGER, SALES = fixtures.MANAGER.email, fixtures.SALES.email


def _clear(email: str) -> None:
    execute("delete from auth.sessions where user_id = (select id from auth.users where email = :e)", e=email)


@pytest.fixture
def two(fresh):
    _clear(MANAGER)
    ws = fresh["workspace_id"]
    a, b = client_with_token(sign_in_token(MANAGER), ws), client_with_token(sign_in_token(MANAGER), ws)
    try:
        yield a, b, ws
    finally:
        a.close()
        b.close()


def test_a_person_sees_their_sessions_with_this_device_marked(two) -> None:
    a, _, _ = two
    rows = ok(a.get("/me/sessions"))
    assert len(rows) == 2
    assert [r["current"] for r in rows].count(True) == 1
    assert all(r["startedAt"] and r["lastUsedAt"] and r["ip"] and r["device"] for r in rows)


def test_signing_out_one_session_refuses_it_at_once(two) -> None:
    a, b, _ = two
    ok(b.get("/me"))
    other = next(r["id"] for r in ok(a.get("/me/sessions")) if not r["current"])
    assert a.delete(f"/me/sessions/{other}").status_code == 204
    refused = b.get("/me")
    assert refused.status_code == 401 and "signed out" in refused.json()["detail"]
    assert ok(a.get("/me"))["email"] == MANAGER
    assert len(ok(a.get("/me/sessions"))) == 1


def test_sign_out_all_others(two) -> None:
    a, b, ws = two
    c = client_with_token(sign_in_token(MANAGER), ws)
    assert len(ok(a.get("/me/sessions"))) == 3
    assert ok(a.post("/me/sessions/sign-out-others")) == {"signedOut": 2}
    assert b.get("/me").status_code == 401 and c.get("/me").status_code == 401
    assert ok(a.get("/me"))["email"] == MANAGER
    c.close()


def test_only_my_own_sessions(two) -> None:
    a, _, ws = two
    s = client_with_token(sign_in_token(SALES), ws)
    theirs = ok(s.get("/me/sessions"))[0]["id"]
    assert all(r["id"] != theirs for r in ok(a.get("/me/sessions")))
    assert a.delete(f"/me/sessions/{theirs}").status_code == 404
    assert ok(s.get("/me"))["email"] == SALES
    mine = next(r["id"] for r in ok(a.get("/me/sessions")) if r["current"])
    assert a.delete(f"/me/sessions/{mine}").status_code == 409  # sign out instead
    s.close()
