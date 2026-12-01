"""US2 scenario 1, FR-013: adding a mailbox and testing its connection against the real mail server."""

import os

from conftest import add_sender, ok
from harness import fixtures, mail


def test_a_mailbox_with_the_right_details_connects(api) -> None:
    sender = add_sender(api, "send1@coldbrew.test")
    assert sender["_test"]["ok"] is True, sender["_test"]
    assert sender["status"] == "ok"
    assert sender["smtpPasswordSet"] is True


def test_a_wrong_password_is_refused_and_nothing_is_sent(api) -> None:
    sender = add_sender(api, "spare1@coldbrew.test", password="not-the-password")
    result = sender["_test"]
    assert result["ok"] is False
    assert sender["status"] == "failed"
    assert "refused the username or password" in (result["smtpError"] or "")
    # Testing a connection only signs in: no message anywhere.
    for box in fixtures.MAILBOXES:
        assert mail.messages(box.address) == [], box.address


def test_a_saved_password_is_never_returned(api) -> None:
    add_sender(api, "send1@coldbrew.test")
    password = os.environ["HARNESS_MAILBOX_PASSWORD"]
    for path in ("/senders",):
        assert password not in api.get(path).text


def test_sales_can_see_mailboxes_but_not_add_them(api, sales_api) -> None:
    add_sender(api, "send1@coldbrew.test")
    listed = ok(sales_api.get("/senders"))
    assert [s["fromEmail"] for s in listed] == ["send1@coldbrew.test"]
    res = sales_api.post("/senders", json={"fromEmail": "send2@coldbrew.test", "smtpHost": "localhost", "smtpPort": 3465,
                                           "smtpSecurity": "ssl", "smtpUsername": "send2@coldbrew.test", "smtpPassword": "x"})  # fmt: skip
    assert res.status_code == 403, res.text
