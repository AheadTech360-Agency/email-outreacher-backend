"""specs/008-security-team US4 (FR-012, FR-013): the workspace's team for everyone; changes by admins only, through
Coldbrew's existing user management, with its rules (no own role change, the last admin kept)."""

import uuid

from conftest import client_for, ok
from harness import fixtures

ADMIN = fixtures.ACCOUNTS[0].email


def _team(client) -> dict[str, dict]:
    return {m["email"]: m for m in ok(client.get("/team"))}


def test_everyone_sees_the_team(sales_api) -> None:
    team = _team(sales_api)
    for account in fixtures.ACCOUNTS:  # members, and admins (who open every workspace)
        assert team[account.email]["role"] == account.role, account.email
    assert {"id", "name", "email", "role", "status", "lastActiveAt"} <= set(team[fixtures.MANAGER.email])


def test_an_admin_adds_changes_and_deactivates_someone(api, fresh) -> None:
    admin = client_for(ADMIN, fresh["workspace_id"])
    email = f"pat-{uuid.uuid4().hex[:8]}@{fixtures.SENDER_DOMAIN}"
    pat = ok(admin.post("/users", json={"name": "Pat Lee", "email": email, "role": "sales", "workspaceIds": [fresh["workspace_id"]],
                                        "password": "a-long-first-password-1"}))  # fmt: skip
    pat_id = (pat.get("user") or pat)["id"]
    assert (_team(api)[email]["role"], _team(api)[email]["status"]) == ("sales", "invited")
    ok(admin.patch(f"/users/{pat_id}", json={"role": "management", "workspaceIds": [fresh["workspace_id"]]}))
    assert _team(api)[email]["role"] == "management"
    ok(admin.patch(f"/users/{pat_id}", json={"status": "deactivated", "workspaceIds": [fresh["workspace_id"]]}))
    assert _team(api)[email]["status"] == "deactivated"


def test_only_admins_change_the_team(api, sales_api, fresh) -> None:
    body = {"name": "No", "email": f"no-{uuid.uuid4().hex[:8]}@{fixtures.SENDER_DOMAIN}", "role": "sales", "password": "a-long-first-password-1"}
    assert api.post("/users", json=body).status_code == 403
    assert sales_api.post("/users", json=body).status_code == 403
    me = _team(api)[fixtures.MANAGER.email]["id"]
    assert api.patch(f"/users/{me}", json={"role": "admin"}).status_code == 403
    admin = client_for(ADMIN, fresh["workspace_id"])
    own = _team(admin)[ADMIN]["id"]
    assert admin.patch(f"/users/{own}", json={"role": "sales"}).status_code == 409  # no own role change
