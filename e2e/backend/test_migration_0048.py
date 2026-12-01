"""specs/003-master-inbox T006: migration 0048 adds the Master Inbox's tables and columns, and gives answers recorded
before it a conversation (tag from the latest answer, read, no AI), both ways."""

from datetime import UTC, datetime, timedelta

import pytest

from conftest import execute, query
from harness import db

T0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def test_new_tables_columns_and_source(fresh) -> None:
    cols = {r["column_name"] for r in query(
        "select column_name from information_schema.columns where table_schema = 'outreach' and table_name = 'eo_inbound_events'")}
    assert {"body", "quoted", "has_attachments", "truncated"} <= cols
    tables = {r["t"] for r in query("select tablename as t from pg_tables where schemaname = 'outreach'")}
    assert {"eo_conversations", "eo_inbox_messages"} <= tables
    execute("insert into outreach.eo_exclusions (key_type, key_value, reason, source) "
            "values ('email', 'mig@leads.test', 'unsubscribed', 'master_inbox')")  # fmt: skip
    assert query("select source from outreach.eo_exclusions where key_value = 'mig@leads.test'")[0]["source"] == "master_inbox"


def _insert_enrollment(ws: str, sequence: str, lead: str) -> str:
    execute("insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, status) "
            "values (cast(:ws as uuid), cast(:s as uuid), cast(:l as uuid), 'stopped')", ws=ws, s=sequence, l=lead)  # fmt: skip
    return str(query("select id from outreach.eo_enrollments where sequence_id = cast(:s as uuid) and lead_id = cast(:l as uuid)",
                     s=sequence, l=lead)[0]["id"])  # fmt: skip


def _event(ws: str, enrollment: str, kind: str, n: int, at: datetime) -> None:
    execute("insert into outreach.eo_inbound_events (workspace_id, enrollment_id, type, message_id, from_email, subject, snippet, received_at) "
            "values (cast(:ws as uuid), cast(:e as uuid), :t, :m, 'x@leads.test', 'Re: hi', 'old snippet', :at)",
            ws=ws, e=enrollment, t=kind, m=f"<mig{n}@leads.test>", at=at)  # fmt: skip


@pytest.fixture
def at_0047(fresh):
    """The database at 0047 for the test, back at head afterwards (whatever happens)."""
    db.downgrade("0047")
    try:
        yield fresh
    finally:
        db.migrate()


def test_backfill_gives_old_answers_a_conversation(at_0047) -> None:
    ws = at_0047["workspace_id"]
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
            "values (cast(:ws as uuid), 'Before 0048', 'active', 'email', '{}'::jsonb)", ws=ws)  # fmt: skip
    seq = str(query("select id from outreach.eo_sequences where name = 'Before 0048'")[0]["id"])
    kinds = {"lead1@leads.test": ["reply"], "lead2@leads.test": ["auto_reply"], "lead3@leads.test": ["unsubscribe"],
             "lead4@leads.test": ["bounce"], "lead5@leads.test": ["reply", "bounce"]}  # fmt: skip
    ids: dict[str, str] = {}
    n = 0
    for address, events in kinds.items():
        ids[address] = _insert_enrollment(ws, seq, str(query("select id from outreach.eo_leads where lower(email) = :e", e=address)[0]["id"]))
        for i, kind in enumerate(events):
            n += 1
            _event(ws, ids[address], kind, n, T0 + timedelta(minutes=i))
    calls_before = query("select count(*) as n from outreach.eo_provider_calls")[0]["n"]

    db.migrate()

    rows = {str(r["enrollment_id"]): r for r in query("select * from outreach.eo_conversations")}
    assert len(rows) == 5
    tag = {address: rows[ids[address]]["tag"] for address in kinds}
    assert tag == {"lead1@leads.test": "neutral", "lead2@leads.test": "out_of_office", "lead3@leads.test": "unsubscribe",
                   "lead4@leads.test": None, "lead5@leads.test": "neutral"}  # fmt: skip
    assert all(r["read_at"] is not None for r in rows.values())
    assert rows[ids["lead1@leads.test"]]["tag_source"] == "auto" and rows[ids["lead4@leads.test"]]["tag_source"] is None
    assert rows[ids["lead1@leads.test"]]["last_reply_at"] == T0 and rows[ids["lead2@leads.test"]]["last_reply_at"] is None
    assert rows[ids["lead5@leads.test"]]["last_message_at"] == T0 + timedelta(minutes=1)
    # Old answers keep only their snippet (body NULL: "full text wasn't kept"), and no AI was called.
    assert {r["body"] for r in query("select body from outreach.eo_inbound_events")} == {None}
    assert query("select count(*) as n from outreach.eo_provider_calls")[0]["n"] == calls_before


def test_downgrade_maps_master_inbox_entries_and_upgrade_again(at_0047) -> None:
    db.migrate()
    execute("insert into outreach.eo_exclusions (key_type, key_value, reason, source) "
            "values ('email', 'back@leads.test', 'unsubscribed', 'master_inbox')")  # fmt: skip
    db.downgrade("0047")
    assert query("select source from outreach.eo_exclusions where key_value = 'back@leads.test'")[0]["source"] == "manual"
    tables = {r["t"] for r in query("select tablename as t from pg_tables where schemaname = 'outreach'")}
    assert "eo_conversations" not in tables and "eo_inbox_messages" not in tables
    db.migrate()
    assert query("select count(*) as n from outreach.eo_conversations")[0]["n"] == 0
