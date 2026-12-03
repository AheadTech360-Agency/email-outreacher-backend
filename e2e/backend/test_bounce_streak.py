"""Only back-to-back bounces pause a campaign (specs/010-coldbrew-own-sending US4): three in a row pause it, with the
reason and an attention item; a sent email in between starts the count again; every bounced address is on the
bounce list; starting it again clears the count."""

from datetime import timedelta

from harness import fixtures, mail
from harness.settings import PORTS
from harness.ticks import run_send

from backend.conftest import (
    SENDER, add_leads, add_sender, all_day, attention, bounces, execute, first_email, icp_campaign, lead_id, ok, queue_leads,
    send_events, send_rounds,
)  # fmt: skip

EXTRA = ["bouncea", "bounceb", "bouncec", "bounced"]
# The order they're due in: bounce, bounce, sent, bounce, bounce, bounce (the third in a row), then one that waits.
ORDER = ["nobody", "bouncea", "lead1", "bounceb", "bouncec", "bounced", "lead2"]
STREAK = [1, 2, 0, 1, 2, 3]


def _address(key: str) -> str:
    return fixtures.LEADS[key].email if key in fixtures.LEADS else f"{key}@{fixtures.BOUNCE_DOMAIN}"


def test_three_bounces_in_a_row_pause_the_campaign(api, clock, fresh) -> None:
    add_leads([(k, _address(k)) for k in EXTRA])
    add_sender(api, SENDER, smtp_port=PORTS["smtp_gate"])  # the gate refuses @bounce.test for good (550)
    ok(api.get("/campaigns"))
    campaign_id = str(icp_campaign(fresh["icp_id"])["id"])
    all_day(campaign_id)
    assert queue_leads(api, ORDER)["queued"] == len(ORDER)
    start = clock.now + timedelta(minutes=1)
    for n, key in enumerate(ORDER):
        execute("update outreach.eo_enrollments set next_run_at = :t where lead_id = :l", t=start + timedelta(minutes=n), l=lead_id(key))

    clock.set(start)
    for n, expected in enumerate(STREAK):
        clock.set(max(clock.now, start + timedelta(minutes=n)))
        run_send(clock.now)
        campaign = icp_campaign(fresh["icp_id"])
        assert campaign["bounce_streak"] == expected, (ORDER[n], campaign["bounce_streak"])
        assert campaign["status"] == ("paused" if expected == 3 else "active"), ORDER[n]
        clock.advance(minutes=16)

    campaign = icp_campaign(fresh["icp_id"])
    assert campaign["pause_reason"] == "3 bounces in a row"
    assert {"kind": "auto_paused", "reason": "3 bounces in a row"} in attention(api, campaign_id)["items"]
    listed = {b["keyValue"] for b in bounces(api)}
    for key in ["nobody", *EXTRA]:  # every bounced address is on the bounce list, and the bounce is on its Coldbrew email
        assert _address(key) in listed
        assert first_email(key)["sequence_stop_reason"] == "bounced" and send_events(key) == ["queued", "bounced"]
    assert first_email("lead1")["sequence_stop_reason"] is None

    # Paused: lead2 waits.
    clock.advance(minutes=16)
    assert run_send(clock.now)["sent"] == 0 and mail.messages(fixtures.LEADS["lead2"].email) == []

    # Started again by a person: the count starts over, the item is gone, and lead2 gets their email.
    ok(api.patch(f"/campaigns/{campaign_id}/status", json={"status": "active"}))
    campaign = icp_campaign(fresh["icp_id"])
    assert (campaign["status"], campaign["bounce_streak"], campaign["pause_reason"]) == ("active", 0, None)
    assert all(i["kind"] != "auto_paused" for i in attention(api, campaign_id)["items"])
    send_rounds(clock, 1, campaign_id=campaign_id)
    assert len(mail.messages(fixtures.LEADS["lead2"].email)) == 1
