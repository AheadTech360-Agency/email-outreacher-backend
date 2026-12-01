"""specs/008-security-team US3 (FR-009–FR-011, SC-003, SC-004): read-only workspace API keys.

A campaign from send1 emails lead1 and lead2. An admin makes a key; an outside tool reads with it what the dashboard
shows, and can change nothing."""

import hashlib
import json

from conftest import FIRST_STEP, add_sender, client_for, due_now, enroll, execute, fast_rules, key_client, make_campaign, ok, pin_morning, query
from harness import fixtures
from harness.ticks import run_send

ADMIN = fixtures.ACCOUNTS[0].email


def _admin(fresh):
    return client_for(ADMIN, fresh["workspace_id"])


def _campaign(api, clock) -> dict:
    pin_morning(clock)
    sender = add_sender(api, "send1@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP], name="Keyed", rules=fast_rules(), mailboxes={"tags": [], "senderIds": [sender["id"]]})
    enroll(api, campaign["id"], ["lead1", "lead2"])
    due_now(clock, campaign["id"])
    for _ in range(4):
        run_send(clock.advance(minutes=2))
    return campaign


def test_only_admins_make_keys_and_a_key_is_shown_once(api, sales_api, fresh) -> None:
    assert sales_api.post("/api-keys", json={"name": "Nope"}).status_code == 403
    assert api.post("/api-keys", json={"name": "Nope"}).status_code == 403
    admin = _admin(fresh)
    made = ok(admin.post("/api-keys", json={"name": "Looker"}))
    key = made["key"]
    assert key.startswith("cbk_") and made["prefix"] == key[:8]
    (listed,) = ok(admin.get("/api-keys"))
    assert "key" not in listed and listed["name"] == "Looker" and listed["prefix"] == key[:8] and listed["lastUsedAt"] is None
    row = query("select * from outreach.eo_api_keys")[0]
    assert row["key_hash"] == hashlib.sha256(key.encode()).hexdigest() and key not in json.dumps(row, default=str)


def test_a_key_reads_what_the_dashboard_shows(api, fresh, clock) -> None:
    campaign = _campaign(api, clock)
    key = ok(_admin(fresh).post("/api-keys", json={"name": "Looker"}))["key"]
    tool = key_client(key)
    theirs = next(c for c in ok(tool.get("/external/campaigns")) if c["id"] == campaign["id"])  # (the workspace's ICP campaign too)
    mine = next(c for c in ok(api.get("/campaigns")) if c["id"] == campaign["id"])
    assert (theirs["id"], theirs["name"], theirs["status"]) == (campaign["id"], "Keyed", "active")
    assert {k: theirs["analytics"][k] for k in ("sent", "replied", "bounced", "enrolled", "finished")} == \
           {k: mine["analytics"][k] for k in ("sent", "replied", "bounced", "enrolled", "finished")}  # fmt: skip
    assert theirs["analytics"]["sent"] == 2
    assert ok(tool.get(f"/external/campaigns/{campaign['id']}/analytics", params={"range": "all"})) == \
           ok(api.get(f"/analytics/campaigns/{campaign['id']}", params={"range": "all"}))  # fmt: skip
    boxes = ok(tool.get("/external/mailboxes"))
    assert boxes["capacity"] == ok(api.get("/senders/capacity"))
    assert [b["fromEmail"] for b in boxes["mailboxes"]] == ["send1@coldbrew.test"] and "smtpUsername" not in boxes["mailboxes"][0]
    leads = ok(tool.get(f"/external/campaigns/{campaign['id']}/leads"))
    assert sorted(lead["email"] for lead in leads) == sorted([fixtures.LEADS["lead1"].email, fixtures.LEADS["lead2"].email])
    assert ok(_admin(fresh).get("/api-keys"))[0]["lastUsedAt"] is not None


def test_a_key_changes_nothing_and_reaches_nothing_else(api, fresh, clock) -> None:
    campaign = _campaign(api, clock)
    tool = key_client(ok(_admin(fresh).post("/api-keys", json={"name": "Looker"}))["key"])
    for method in ("post", "patch", "delete", "put"):
        assert getattr(tool, method)(f"/external/campaigns/{campaign['id']}").status_code == 405
    assert tool.get("/campaigns").status_code == 401  # a key is not a person's sign-in
    execute("""
        with ws as (insert into outreach.eo_workspaces (name) values ('E2E Other Workspace') returning id)
        insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) select id, 'Other', 'active', 'email', '{}'::jsonb from ws
    """)  # fmt: skip
    other = str(query("select id from outreach.eo_sequences where name = 'Other'")[0]["id"])
    assert tool.get(f"/external/campaigns/{other}/analytics").status_code == 404
    assert tool.get(f"/external/campaigns/{other}/leads").status_code == 404
    assert all(c["id"] != other for c in ok(tool.get("/external/campaigns")))
    assert key_client("cbk_not-a-real-key").get("/external/campaigns").status_code == 401
    assert key_client("not-a-key").get("/external/campaigns").status_code == 401  # not a cbk_ key at all


def test_a_revoked_key_stops_at_once_and_keys_are_rate_limited(fresh) -> None:
    admin = _admin(fresh)
    made = ok(admin.post("/api-keys", json={"name": "Old"}))
    tool = key_client(made["key"])
    assert tool.get("/external/campaigns").status_code == 200
    assert admin.delete(f"/api-keys/{made['id']}").status_code == 204
    assert tool.get("/external/campaigns").status_code == 401
    assert ok(admin.get("/api-keys"))[0]["revokedAt"] is not None
    busy = key_client(ok(admin.post("/api-keys", json={"name": "Busy"}))["key"])
    codes = [busy.get("/external/campaigns").status_code for _ in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429
