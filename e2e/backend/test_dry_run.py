"""US2 scenario 6, FR-020: with live sending off (the engine's default everywhere but the harness), nothing reaches any
inbox; each step is logged once as a dry run and the lead doesn't move on."""

from datetime import timedelta

from conftest import FIRST_STEP, add_sender, enroll, enrollments, follow_up, make_campaign, next_due, query
from harness import fixtures, mail
from harness.ticks import run_send


def test_dry_run_sends_nothing_and_logs_each_step_once(api, clock) -> None:
    add_sender(api, "send1@coldbrew.test")
    campaign = make_campaign(api, [FIRST_STEP, follow_up(2)])
    enroll(api, campaign["id"], ["lead1"])

    clock.set(max(clock.now, next_due(campaign["id"]) + timedelta(minutes=1)))
    first = run_send(clock.now, live=False)
    assert first["dry_run"] == 1 and first["sent"] == 0
    # Again, later: still logged only once, and still not moved on.
    later = next_due(campaign["id"])
    clock.set(max(clock.now, later + timedelta(minutes=1)))
    assert run_send(clock.now, live=False)["dry_run"] == 0

    runs = query("select status, subject from outreach.eo_step_runs")
    assert [r["status"] for r in runs] == ["dry_run"]
    assert runs[0]["subject"] == fixtures.LEADS["lead1"].first_email[0]
    row = enrollments(campaign["id"])[fixtures.LEADS["lead1"].email]
    assert row["status"] == "active" and row["next_step_order"] == 1
    assert mail.messages(fixtures.LEADS["lead1"].email) == []
