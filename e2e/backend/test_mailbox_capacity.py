"""specs/006-mailbox-panel US3 (FR-004–FR-007): the sending pool's capacity today, what counts against a mailbox's
limit, the workspace cap, the UTC day and a paused workspace.

Three sending mailboxes with limits 30, 20 and 30; the third is paused. Today they counted 10, 20 and 0.
"""

from datetime import UTC, datetime, timedelta

from conftest import (
    FIRST_STEP, add_sender, answer, capacity, conversation_of, due_now, enroll, fast_rules, lead_says, mailbox_panel, make_campaign, ok,
    pin_morning, align_days, set_settings, set_usage,
)
from harness.ticks import run_send

S1, S2, S3 = "send1@coldbrew.test", "send2@coldbrew.test", "spare1@coldbrew.test"


def _setup(api) -> dict[str, dict]:
    boxes = {S1: add_sender(api, S1, daily_limit=30), S2: add_sender(api, S2, daily_limit=20), S3: add_sender(api, S3, daily_limit=30)}
    ok(api.patch(f"/senders/{boxes[S3]['id']}/status", json={"paused": True}))
    today = datetime.now(UTC).date()
    set_usage(S1, today, 10)
    set_usage(S2, today, 20)
    return boxes


def _full(api) -> dict[str, bool]:
    return {s["fromEmail"]: s["fullToday"] for s in ok(api.get("/senders"))}


def test_the_summary_and_full_mailboxes(api) -> None:
    boxes = _setup(api)
    today = datetime.now(UTC).date().isoformat()
    assert capacity(api) == {"day": today, "connected": 2, "total": 3, "sentToday": 30, "limit": 50, "left": 20, "cap": None, "warmupSentToday": 0, "warmupTarget": 0}
    assert _full(api) == {S1: False, S2: True, S3: False}
    assert mailbox_panel(api, boxes[S1]["id"])["capacity"] == {"pool": "sending", "day": today, "used": 10, "limit": 30, "left": 20, "full": False, "warmup": None}
    assert mailbox_panel(api, boxes[S2]["id"])["capacity"] == {"pool": "sending", "day": today, "used": 20, "limit": 20, "left": 0, "full": True, "warmup": None}
    # Paused: no room left, whatever its limit.
    assert mailbox_panel(api, boxes[S3]["id"])["capacity"]["left"] == 0


def test_a_lower_workspace_cap_limits_the_room_left(api) -> None:
    _setup(api)
    set_settings(api, workspaceDailyCap=40)
    summary = capacity(api)
    assert (summary["cap"], summary["sentToday"], summary["limit"], summary["left"]) == (40, 30, 50, 10)
    set_settings(api, workspaceDailyCap=100)  # higher than the limits: the limits decide
    assert capacity(api)["left"] == 20


def test_yesterday_isnt_today(api) -> None:
    boxes = _setup(api)
    set_usage(S1, datetime.now(UTC).date() - timedelta(days=1), 7)
    assert capacity(api)["sentToday"] == 30
    assert mailbox_panel(api, boxes[S1]["id"])["capacity"]["used"] == 10


def test_a_paused_workspace_has_no_room(api) -> None:
    boxes = _setup(api)
    set_settings(api, sendingPaused=True)
    assert capacity(api)["left"] == 0
    assert mailbox_panel(api, boxes[S1]["id"])["capacity"]["left"] == 0


def test_a_master_inbox_answer_counts_against_the_limit_but_isnt_a_campaign_send(api, sales_api, clock) -> None:
    pin_morning(clock)
    sender = add_sender(api, S1)
    campaign = make_campaign(api, [FIRST_STEP], rules=fast_rules(), mailboxes={"tags": [], "senderIds": [sender["id"]]})
    enroll(api, campaign["id"], ["lead1"])
    due_now(clock, campaign["id"])
    run_send(clock.advance(minutes=2))
    lead_says(clock, "lead1", "reply", sender=S1)
    align_days(clock)
    before = mailbox_panel(api, sender["id"])
    assert before["activity"]["today"] == 1
    ok(answer(sales_api, conversation_of(api, "lead1")["id"], "Thursday at 3pm works."))
    after = mailbox_panel(api, sender["id"])
    assert after["capacity"]["used"] == before["capacity"]["used"] + 1
    assert after["activity"] == before["activity"] and after["outcomes"]["sent"] == before["outcomes"]["sent"] == 1
