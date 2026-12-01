"""specs/004-sequence-variants US4 (FR-020): the campaign shows how many leads each variant was sent to and how far each
subsequence got; Sales read it all and change none of it."""

from conftest import campaign_with_subsequences, conversation_of, lead_says, ok, set_tag, start_campaign, tick, variants_step

AB = [("A: idea", "Variant A."), ("B: question", "Variant B.")]
BOOKING = {"name": "Booking link", "trigger": "tag", "tag": "interested", "steps": [{"delayDays": 0, "body": "My calendar."}]}


def test_variant_counts_and_subsequence_stats(api, sales_api, clock) -> None:
    campaign = campaign_with_subsequences(api, clock, ["lead1", "lead2"], [BOOKING], steps=[variants_step(AB)])
    lead_says(clock, "lead1", "reply")
    ok(set_tag(sales_api, conversation_of(api, "lead1")["id"], "interested"))
    tick(clock)
    out = ok(api.get(f"/campaigns/{campaign['id']}"))
    assert {v["letter"]: v["sent"] for v in out["steps"][0]["variants"]} == {"A": 1, "B": 1}
    assert out["stats"]["variants"] == {"1": {"A": 1, "B": 1}}
    (sub,) = ok(sales_api.get(f"/campaigns/{campaign['id']}/subsequences"))
    assert sub["name"] == "Booking link" and sub["stats"] == {"started": 1, "active": 0, "completed": 1, "stopped": 0}


def test_sales_change_nothing(api, sales_api, clock) -> None:
    campaign = start_campaign(api, clock, ["lead1"], steps=[variants_step(AB)], send=False)
    cid = campaign["id"]
    ok(api.patch(f"/campaigns/{cid}/status", json={"status": "paused"}))
    sub = ok(api.post(f"/campaigns/{cid}/subsequences", json=BOOKING))
    body = {"name": campaign["name"], "channel": "email", "steps": [variants_step(AB)]}
    writes = [
        ("POST", f"/campaigns/{cid}/subsequences", BOOKING | {"name": "Another"}),
        ("PUT", f"/campaigns/{cid}/subsequences/{sub['id']}", BOOKING),
        ("PATCH", f"/campaigns/{cid}/subsequences/{sub['id']}/status", {"status": "paused"}),
        ("DELETE", f"/campaigns/{cid}/subsequences/{sub['id']}", None),
        ("PATCH", f"/campaigns/{cid}/steps/1/variants/B", {"paused": True}),
        ("PUT", f"/campaigns/{cid}", body),
    ]
    for method, path, payload in writes:
        assert sales_api.request(method, path, json=payload).status_code == 403, (method, path)
    assert sales_api.get(f"/campaigns/{cid}/subsequences").status_code == 200
    assert ok(sales_api.get(f"/campaigns/{cid}"))["steps"][0]["variants"][1]["letter"] == "B"
