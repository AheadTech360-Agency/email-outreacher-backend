"""specs/006-mailbox-panel US2 (FR-002, FR-012): a mailbox's failed sends in 30 days with their errors, and a failed
connection's error in the header.

send1 sends through the SMTP gate, which refuses slow@later.test for now (451, temporary): each attempt is a failed
send, retried an hour later, and the lead is stopped after its third failed attempt (MAX_FAILURES = 3).
"""

from datetime import UTC, datetime, timedelta

from conftest import FIRST_STEP, add_sender, enroll, enrollments, execute, fast_rules, mailbox_panel, make_campaign, pin_morning, query
from harness import fixtures
from harness.settings import PORTS
from harness.ticks import run_send

SEND1 = "send1@coldbrew.test"


def _due_now(clock, campaign_id: str) -> None:
    execute("update outreach.eo_enrollments set next_run_at = :t where sequence_id = cast(:c as uuid) and status = 'active'",
            t=clock.now, c=campaign_id)  # fmt: skip


def _failures(api, clock) -> tuple[dict, dict]:
    pin_morning(clock)
    sender = add_sender(api, SEND1, smtp_port=PORTS["smtp_gate"])
    campaign = make_campaign(api, [FIRST_STEP], name="Failing", rules=fast_rules(), mailboxes={"tags": [], "senderIds": [sender["id"]]})
    enroll(api, campaign["id"], ["slow"])
    failed = lambda: query("select count(*) as n from outreach.eo_step_runs where status = 'failed'")[0]["n"]  # noqa: E731
    state = lambda: (enrollments(campaign["id"])[fixtures.LEADS["slow"].email]["status"])  # noqa: E731
    for _ in range(8):  # a pass may wait (the window, the gap); stop once the lead is stopped
        if state() != "active":
            break
        _due_now(clock, campaign["id"])
        run_send(clock.now)
        if failed() == 2:
            assert state() == "active"  # two failed attempts don't stop it: it's retried an hour later
        clock.advance(hours=1, minutes=1)
    assert failed() == 3
    assert (state(), enrollments(campaign["id"])[fixtures.LEADS["slow"].email]["stop_reason"]) == ("stopped", "failed")
    # Back to the real clock's days, so the API's "last 30 days" holds them.
    execute("update outreach.eo_step_runs set ran_at = ran_at - make_interval(days => :d)",
            d=max(0, (clock.now.date() - datetime.now(UTC).date()).days))  # fmt: skip
    return sender, campaign


def test_failed_attempts_with_their_error(api, clock) -> None:
    sender, campaign = _failures(api, clock)
    runs = query("select ran_at, error from outreach.eo_step_runs where status = 'failed' order by ran_at desc")
    assert len(runs) == 3 and all(r["error"] for r in runs)
    failures = mailbox_panel(api, sender["id"])["failures"]
    assert failures["count30d"] == 3
    lead = fixtures.LEADS["slow"]
    assert [f | {"at": None} for f in failures["recent"]] == [
        {"at": None, "campaignId": campaign["id"], "campaignName": "Failing", "leadName": f"{lead.first_name} {lead.last_name}",
         "leadEmail": lead.email, "error": r["error"]}
        for r in runs
    ]  # fmt: skip
    assert [datetime.fromisoformat(f["at"]) for f in failures["recent"]] == [r["ran_at"] for r in runs]  # newest first
    assert "451" in failures["recent"][0]["error"]


def test_a_failure_older_than_30_days_drops_out(api, clock) -> None:
    sender, _ = _failures(api, clock)
    execute("update outreach.eo_step_runs set ran_at = ran_at - interval '31 days' where id = "
            "(select id from outreach.eo_step_runs where status = 'failed' order by ran_at limit 1)")  # fmt: skip
    failures = mailbox_panel(api, sender["id"])["failures"]
    assert failures["count30d"] == 2 and len(failures["recent"]) == 2
    assert all(datetime.fromisoformat(f["at"]) > datetime.now(UTC) - timedelta(days=30) for f in failures["recent"])


def test_a_clean_mailbox_has_no_failures(api) -> None:
    sender = add_sender(api, SEND1)
    assert mailbox_panel(api, sender["id"])["failures"] == {"count30d": 0, "recent": []}


def test_a_failed_connection_shows_its_error(api) -> None:
    sender = add_sender(api, "spare1@coldbrew.test", password="not-the-password")
    mailbox = mailbox_panel(api, sender["id"])["mailbox"]
    assert mailbox["status"] == "failed"
    assert "refused the username or password" in (mailbox["lastError"] or "")
