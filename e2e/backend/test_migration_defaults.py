"""specs/002-sending-rules T009 (FR-004, FR-017, FR-024, FR-026, FR-032): after migration 0046, a campaign row written the
way code before it did (none of the new columns given) reads back as today's behaviour."""

from conftest import execute, query


def test_a_campaign_made_before_0046_keeps_todays_rules(fresh) -> None:
    execute(
        "insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) values "
        "(cast(:ws as uuid), 'Made before 0046', 'draft', 'email', cast(:sched as jsonb))",
        ws=fresh["workspace_id"], sched='{"timezone": "UTC", "start": "09:00", "end": "17:00", "days": [1, 2, 3, 4, 5]}',
    )  # fmt: skip
    row = query("select * from outreach.eo_sequences where name = 'Made before 0046'")[0]
    assert (row["stop_on_reply"], row["stop_on_bounce"], row["stop_on_unsubscribe"]) == (True, True, True)
    assert row["stop_company"] is False
    assert row["send_priority"] == "followups"
    assert row["daily_limit"] is None and row["min_gap_minutes"] is None and row["max_gap_minutes"] is None
    assert (row["unsubscribe_link"], row["unsubscribe_text"]) == ("off", "Unsubscribe")
    assert row["include_recipient_name"] is False
    assert row["sender_tags"] == [] and row["sender_ids"] == []


def test_new_lists_and_values_exist(fresh) -> None:
    assert query("select count(*) as n from outreach.eo_bounces")[0]["n"] == 0
    checks = {r["def"] for r in query(
        "select pg_get_constraintdef(oid) as def from pg_constraint where contype = 'c' and conrelid in "
        "(cast('outreach.eo_exclusions' as regclass), cast('outreach.eo_step_runs' as regclass), cast('outreach.eo_inbound_events' as regclass))"
    )}  # fmt: skip
    assert any("'unsubscribed'" in c for c in checks)
    assert any("'bounced'" in c for c in checks)
    assert any("'deferred'" in c for c in checks)
