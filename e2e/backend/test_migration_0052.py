"""specs/007-warm-while-sending T001: migration 0052 adds eo_sender_accounts.warm_while_sending, off for every
mailbox; both ways keep data."""

import pytest

from conftest import execute, query
from harness import db


def _has_column() -> bool:
    return bool(query("select 1 as x from information_schema.columns where table_schema = 'outreach' "
                      "and table_name = 'eo_sender_accounts' and column_name = 'warm_while_sending'"))  # fmt: skip


@pytest.fixture
def at_0051(fresh):
    db.downgrade("0051")
    try:
        yield fresh
    finally:
        db.migrate()


def test_existing_mailboxes_are_off_after_the_upgrade(at_0051) -> None:
    assert not _has_column()
    execute("insert into outreach.eo_sender_accounts (workspace_id, from_email, smtp_host, smtp_port, smtp_security, smtp_username, status) "
            "values (cast(:ws as uuid), 'send1@coldbrew.test', '127.0.0.1', 1, 'ssl', 'x', 'ok')", ws=at_0051["workspace_id"])  # fmt: skip
    db.migrate()
    assert _has_column()
    assert query("select warm_while_sending as w from outreach.eo_sender_accounts where from_email = 'send1@coldbrew.test'")[0]["w"] is False
