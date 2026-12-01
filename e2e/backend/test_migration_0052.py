"""specs/006-mailbox-panel T002: migration 0052 adds one index for per-mailbox counts, nothing else; both ways keep data."""

import pytest

from conftest import execute, query
from harness import db

INDEX = "eo_step_runs_sender_ran_idx"


def _indexes() -> set[str]:
    return {r["i"] for r in query("select indexname as i from pg_indexes where schemaname = 'outreach'")}


def test_the_index_exists(fresh) -> None:
    assert INDEX in _indexes()


@pytest.fixture
def at_0051(fresh):
    db.downgrade("0051")
    try:
        yield fresh
    finally:
        db.migrate()


def test_both_ways_keep_data(at_0051) -> None:
    assert INDEX not in _indexes()
    ws = at_0051["workspace_id"]
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
            "values (cast(:ws as uuid), 'Mig 0052', 'draft', 'email', '{}'::jsonb)", ws=ws)  # fmt: skip
    db.migrate()
    assert INDEX in _indexes()
    assert query("select count(*) as n from outreach.eo_sequences where name = 'Mig 0052'")[0]["n"] == 1
