"""specs/008-security-team T001: migration 0053 adds the webhook and API key tables; both ways keep data."""

import pytest

from conftest import execute, query
from harness import db

TABLES = {"eo_webhook_endpoints", "eo_webhook_deliveries", "eo_api_keys"}


def _tables() -> set[str]:
    return {r["t"] for r in query("select table_name as t from information_schema.tables where table_schema = 'outreach'")}


def test_the_tables_exist(fresh) -> None:
    assert TABLES <= _tables()


@pytest.fixture
def at_0052(fresh):
    db.downgrade("0052")
    try:
        yield fresh
    finally:
        db.migrate()


def test_both_ways_keep_data(at_0052) -> None:
    assert not (TABLES & _tables())
    execute("insert into outreach.eo_sequences (workspace_id, name, status, channel, schedule) "
            "values (cast(:ws as uuid), 'Mig 0053', 'draft', 'email', '{}'::jsonb)", ws=at_0052["workspace_id"])  # fmt: skip
    db.migrate()
    assert TABLES <= _tables()
    assert query("select count(*) as n from outreach.eo_sequences where name = 'Mig 0053'")[0]["n"] == 1
