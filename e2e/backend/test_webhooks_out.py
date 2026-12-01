"""specs/008-security-team US2 (FR-004–FR-008, SC-002, SC-004): outbound webhooks, signed, retried, admins only.

A campaign from send1 emails lead1–lead3. An admin points a webhook at a local receiver (this test's own HTTP server)
for reply and unsubscribe only. Then lead1 replies, lead2 unsubscribes by reply and lead3 answers "interested" (a
reply, so it's sent; the Interested tag isn't asked for, so that isn't)."""

import json
from datetime import UTC, datetime

from conftest import (
    FIRST_STEP, add_sender, client_for, due_now, enroll, fast_rules, lead_says, make_campaign, ok, pin_morning, query,
)
from harness import fixtures
from harness.ticks import run_hooks, run_send

ADMIN = fixtures.ACCOUNTS[0].email
SEND1 = "send1@coldbrew.test"


def _admin(fresh):
    return client_for(ADMIN, fresh["workspace_id"])


def _verifies(secret: str, req) -> bool:
    from services.webhooks import verify  # the scheme Coldbrew itself checks incoming webhooks with

    header = req.headers["X-Coldbrew-Signature"]
    t = int(header.split(",")[0].split("=")[1])
    return verify(secret, header, req.body, now=t)


def _campaign(api, clock) -> dict:
    pin_morning(clock)
    sender = add_sender(api, SEND1)
    campaign = make_campaign(api, [FIRST_STEP], name="Hooks", rules=fast_rules(), mailboxes={"tags": [], "senderIds": [sender["id"]]})
    enroll(api, campaign["id"], ["lead1", "lead2", "lead3"])
    due_now(clock, campaign["id"])
    for _ in range(5):
        run_send(clock.advance(minutes=2))
    return campaign


def test_only_admins_manage_webhooks(api, sales_api, fresh, hooks) -> None:
    for c in (api, sales_api):
        assert c.get("/webhooks").status_code == 403
        assert c.post("/webhooks", json={"url": hooks.url, "events": ["reply"]}).status_code == 403
    admin = _admin(fresh)
    assert admin.post("/webhooks", json={"url": hooks.url, "events": []}).status_code == 422
    assert admin.post("/webhooks", json={"url": "ftp://x", "events": ["reply"]}).status_code == 422


def test_subscribed_events_arrive_signed_and_nothing_else(api, fresh, clock, hooks) -> None:
    campaign = _campaign(api, clock)
    admin = _admin(fresh)
    made = ok(admin.post("/webhooks", json={"url": hooks.url, "events": ["unsubscribe", "reply"]}))
    secret = made["secret"]
    assert secret.startswith("whsec_") and "secret" not in ok(admin.get("/webhooks"))[0]
    # The secret itself is nowhere in our tables: only its Vault id.
    row = query("select secret_id, url from outreach.eo_webhook_endpoints")[0]
    assert row["secret_id"] is not None and secret not in json.dumps(row, default=str)

    lead_says(clock, "lead1", "reply", sender=SEND1)
    lead_says(clock, "lead2", "unsubscribe", sender=SEND1)
    lead_says(clock, "lead3", "interested", sender=SEND1)
    summary = run_hooks(clock.advance(minutes=1))
    assert summary["delivered"] == 3 and len(hooks.requests) == 3
    got = sorted((r.json["event"], r.json["lead"]["email"]) for r in hooks.requests)
    assert got == sorted([("reply", fixtures.LEADS["lead1"].email), ("unsubscribe", fixtures.LEADS["lead2"].email),
                          ("reply", fixtures.LEADS["lead3"].email)])  # fmt: skip
    for r in hooks.requests:
        assert _verifies(secret, r) and not _verifies("whsec_wrong", r)
        assert r.json["campaign"] == {"id": campaign["id"], "name": "Hooks"} and r.json["mailbox"] == SEND1
        assert r.headers["X-Coldbrew-Event"] == r.json["event"] and r.headers["X-Coldbrew-Delivery"] == r.json["id"]
    # Delivered once: another pass sends nothing more.
    assert run_hooks(clock.advance(minutes=10))["delivered"] == 0 and len(hooks.requests) == 3


def test_a_failing_receiver_gets_it_on_the_third_try(fresh, clock, hooks) -> None:
    admin = _admin(fresh)
    made = ok(admin.post("/webhooks", json={"url": hooks.url, "events": ["reply"]}))
    hooks.fail_next = 2
    ok(admin.post(f"/webhooks/{made['id']}/test"))
    clock.set(max(clock.now, datetime.now(UTC)))
    assert run_hooks(clock.now)["retrying"] == 1
    assert run_hooks(clock.advance(minutes=0.5))["delivered"] == 0  # not due yet
    assert run_hooks(clock.advance(minutes=1))["retrying"] == 1
    assert run_hooks(clock.advance(minutes=5))["delivered"] == 1
    assert len(hooks.requests) == 3
    (delivery,) = ok(admin.get(f"/webhooks/{made['id']}/deliveries"))
    assert (delivery["event"], delivery["status"], delivery["attempts"], delivery["lastCode"]) == ("test", "delivered", 3, 200)


def test_paused_rotated_and_deleted(api, fresh, clock, hooks) -> None:
    _campaign(api, clock)
    admin = _admin(fresh)
    made = ok(admin.post("/webhooks", json={"url": hooks.url, "events": ["reply"]}))
    ok(admin.patch(f"/webhooks/{made['id']}", json={"status": "paused"}))
    lead_says(clock, "lead1", "reply", sender=SEND1)
    run_hooks(clock.advance(minutes=1))
    assert hooks.requests == [] and query("select count(*) as n from outreach.eo_webhook_deliveries")[0]["n"] == 0
    ok(admin.patch(f"/webhooks/{made['id']}", json={"status": "active"}))
    new_secret = ok(admin.post(f"/webhooks/{made['id']}/rotate"))["secret"]
    assert new_secret != made["secret"]
    lead_says(clock, "lead2", "reply", sender=SEND1)
    run_hooks(clock.advance(minutes=1))
    (req,) = hooks.requests
    assert _verifies(new_secret, req) and not _verifies(made["secret"], req)
    secret_id = query("select secret_id from outreach.eo_webhook_endpoints")[0]["secret_id"]
    assert admin.delete(f"/webhooks/{made['id']}").status_code == 204
    assert ok(admin.get("/webhooks")) == []
    # Its signing secret is gone from Vault too.
    assert query("select count(*) as n from vault.secrets where id = :id", id=secret_id)[0]["n"] == 0
