"""specs/004-sequence-variants T005: migration 0050 adds variants, subsequences and their runs, and the step-run columns;
both ways."""

import pytest

from conftest import execute, query
from harness import db


def _columns(table: str) -> set[str]:
    return {r["column_name"] for r in query(
        "select column_name from information_schema.columns where table_schema = 'outreach' and table_name = :t", t=table)}


def test_new_tables_and_columns(fresh) -> None:
    tables = {r["t"] for r in query("select tablename as t from pg_tables where schemaname = 'outreach'")}
    assert {"eo_step_variants", "eo_subsequences", "eo_subsequence_steps", "eo_subsequence_runs"} <= tables
    assert "split" in _columns("eo_sequence_steps")
    assert {"variant_id", "variant", "subsequence_id", "subsequence_step"} <= _columns("eo_step_runs")


def _campaign_and_enrollment(ws: str) -> tuple[str, str]:
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
            "values (cast(:ws as uuid), 'Mig 0050', 'draft', 'email', '{}'::jsonb)", ws=ws)  # fmt: skip
    seq = str(query("select id from outreach.eo_sequences where name = 'Mig 0050'")[0]["id"])
    lead = str(query("select id from outreach.eo_leads where email = 'lead1@leads.test'")[0]["id"])
    execute("insert into outreach.eo_enrollments (workspace_id, sequence_id, lead_id, status) "
            "values (cast(:ws as uuid), cast(:s as uuid), cast(:l as uuid), 'completed')", ws=ws, s=seq, l=lead)  # fmt: skip
    return seq, str(query("select id from outreach.eo_enrollments where sequence_id = cast(:s as uuid)", s=seq)[0]["id"])


def test_a_lead_runs_a_subsequence_once_and_trigger_fields_are_checked(fresh) -> None:
    ws = fresh["workspace_id"]
    seq, enr = _campaign_and_enrollment(ws)
    execute("insert into outreach.eo_subsequences (workspace_id, sequence_id, name, trigger, tag) "
            "values (cast(:ws as uuid), cast(:s as uuid), 'Booking', 'tag', 'interested')", ws=ws, s=seq)  # fmt: skip
    sub = str(query("select id from outreach.eo_subsequences where name = 'Booking'")[0]["id"])
    insert_run = ("insert into outreach.eo_subsequence_runs (workspace_id, subsequence_id, enrollment_id, lead_id, started_at) "
                  "select cast(:ws as uuid), cast(:sub as uuid), e.id, e.lead_id, now() from outreach.eo_enrollments e where e.id = cast(:e as uuid)")
    execute(insert_run, ws=ws, sub=sub, e=enr)
    with pytest.raises(Exception, match="eo_subsequence_runs_once_key"):
        execute(insert_run, ws=ws, sub=sub, e=enr)
    with pytest.raises(Exception, match="trigger_fields"):
        execute("insert into outreach.eo_subsequences (workspace_id, sequence_id, name, trigger) "
                "values (cast(:ws as uuid), cast(:s as uuid), 'Bad', 'tag')", ws=ws, s=seq)  # fmt: skip


@pytest.fixture
def at_0049(fresh):
    db.downgrade("0049")
    try:
        yield fresh
    finally:
        db.migrate()


def test_both_ways_keep_step_runs(at_0049) -> None:
    db.migrate()
    ws = at_0049["workspace_id"]
    _, enr = _campaign_and_enrollment(ws)
    execute("insert into outreach.eo_step_runs (workspace_id, enrollment_id, status, subject, body, variant) "
            "values (cast(:ws as uuid), cast(:e as uuid), 'sent', 'Hi', 'Body', 'B')", ws=ws, e=enr)  # fmt: skip
    db.downgrade("0049")
    assert query("select subject, body from outreach.eo_step_runs") == [{"subject": "Hi", "body": "Body"}]
    assert "variant" not in _columns("eo_step_runs")
    db.migrate()
    assert query("select variant from outreach.eo_step_runs") == [{"variant": None}]
