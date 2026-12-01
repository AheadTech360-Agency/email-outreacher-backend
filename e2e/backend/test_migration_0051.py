"""specs/005-sending-analytics T003: migration 0051 adds three indexes for analytics, nothing else; both ways keep data."""

import pytest

from conftest import execute, query
from harness import db

INDEXES = {"eo_step_runs_workspace_ran_idx", "eo_inbound_events_workspace_received_idx", "eo_exclusions_sequence_created_idx"}


def _indexes() -> set[str]:
    return {r["i"] for r in query("select indexname as i from pg_indexes where schemaname = 'outreach'")}


def test_the_three_indexes_exist(fresh) -> None:
    assert INDEXES <= _indexes()


@pytest.fixture
def at_0050(fresh):
    db.downgrade("0050")
    try:
        yield fresh
    finally:
        db.migrate()


def test_both_ways_keep_data(at_0050) -> None:
    assert not (INDEXES & _indexes())
    ws = at_0050["workspace_id"]
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
            "values (cast(:ws as uuid), 'Mig 0051', 'draft', 'email', '{}'::jsonb)", ws=ws)  # fmt: skip
    db.migrate()
    assert INDEXES <= _indexes()
    assert query("select count(*) as n from outreach.eo_sequences where name = 'Mig 0051'")[0]["n"] == 1
