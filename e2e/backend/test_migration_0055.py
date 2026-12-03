"""specs/010-coldbrew-own-sending T001: migration 0055 adds eo_sequences.bounce_streak (0) and pause_reason (null) for
the three-bounces-in-a-row rule; both ways keep data."""

import pytest

from conftest import execute, query
from harness import db


def _columns() -> set[str]:
    return {r["c"] for r in query("select column_name as c from information_schema.columns where table_schema = 'outreach' "
                                  "and table_name = 'eo_sequences'")}  # fmt: skip


@pytest.fixture
def at_0054(fresh):
    db.downgrade("0054")
    try:
        yield fresh
    finally:
        db.migrate()


def test_existing_campaigns_start_at_zero(at_0054) -> None:
    assert not ({"bounce_streak", "pause_reason"} & _columns())
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
            "values (cast(:ws as uuid), 'Mig 0055', 'active', 'email', '{}'::jsonb)", ws=at_0054["workspace_id"])  # fmt: skip
    db.migrate()
    row = query("select bounce_streak, pause_reason from outreach.eo_sequences where name = 'Mig 0055'")[0]
    assert (row["bounce_streak"], row["pause_reason"]) == (0, None)
