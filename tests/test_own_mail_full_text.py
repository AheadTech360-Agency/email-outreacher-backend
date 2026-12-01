"""services/own_mail.py for the Master Inbox (specs/003-master-inbox): the full text of an answer (research R1) and the
References header of an answer from the inbox (research R4)."""

import email
import email.policy
from email.message import EmailMessage

from services import own_mail as m


def _msg(body: str, subtype: str = "plain") -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Message-ID"] = "ana@acme.test", "send1@coldbrew.test", "Re: hi", "<a@acme.test>"
    msg.set_content(body, subtype=subtype)
    return email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)  # type: ignore[return-value]


def test_plain_text_is_kept_whole() -> None:
    got = m.full_text(_msg("Hello Ava,\n\nYes, let's talk.\nThursday works.\n\nAna"))
    assert got.body == "Hello Ava,\n\nYes, let's talk.\nThursday works.\n\nAna"
    assert got.quoted == "" and got.has_attachments is False and got.truncated is False


def test_the_quoted_email_is_kept_apart() -> None:
    got = m.full_text(_msg("Sounds good.\n\nOn Mon, 23 Nov 2026, Ava <send1@coldbrew.test> wrote:\n> Quick idea\n> Worth a chat?"))
    assert got.body == "Sounds good."
    assert got.quoted.startswith("On Mon, 23 Nov 2026") and "> Worth a chat?" in got.quoted


def test_quote_lines_without_a_header_go_to_quoted() -> None:
    got = m.full_text(_msg("Yes please.\n> Quick idea\n> Worth a chat?"))
    assert got.body == "Yes please." and got.quoted == "> Quick idea\n> Worth a chat?"


def test_html_only_mail_becomes_plain_text() -> None:
    got = m.full_text(_msg("<html><head><style>p{color:red}</style></head><body><p>Hi Ava,</p><p>Yes &amp; thanks.</p>"
                           "<br>Ana</body></html>", "html"))  # fmt: skip
    assert got.body == "Hi Ava,\n\nYes & thanks.\n\nAna"
    assert "color" not in got.body


def test_attachments_are_flagged_never_kept() -> None:
    msg = EmailMessage()
    msg["From"], msg["Message-ID"] = "ana@acme.test", "<b@acme.test>"
    msg.set_content("See attached.")
    msg.add_attachment(b"%PDF-1.4 secret text", maintype="application", subtype="pdf", filename="brochure.pdf")
    msg.add_attachment("attached notes, not the answer", subtype="plain", filename="notes.txt")
    got = m.full_text(email.message_from_bytes(msg.as_bytes(), policy=email.policy.default))  # type: ignore[arg-type]
    assert got.body == "See attached." and got.has_attachments is True
    assert "notes" not in got.body and "secret" not in got.body


def test_more_than_100_kb_is_cut() -> None:
    got = m.full_text(_msg("x" * 150_000 + "\n\nOn Mon, Ava wrote:\n> hi"))
    assert got.truncated is True
    assert len(got.body.encode()) + len(got.quoted.encode()) <= m.FULL_TEXT_LIMIT
    assert got.body.startswith("xxx")


def test_an_empty_answer() -> None:
    got = m.full_text(_msg(""))
    assert (got.body, got.quoted, got.has_attachments, got.truncated) == ("", "", False, False)


# ---------- References on an answer (R4) ----------


def _built(**changes) -> EmailMessage:
    base = {"from_name": "Ava", "from_email": "send1@coldbrew.test", "to_email": "ana@acme.test", "subject": "Re: hi",
            "body": "Thanks", "in_reply_to": "<lead@acme.test>"}  # fmt: skip
    msg, _ = m.build_message(m.Outgoing(**(base | changes)))
    return msg


def test_without_references_the_header_is_as_before() -> None:
    msg = _built()
    assert msg["In-Reply-To"] == "<lead@acme.test>" and msg["References"] == "<lead@acme.test>"


def test_references_list_the_thread() -> None:
    msg = _built(references=["<first@coldbrew.test>", "<lead@acme.test>"])
    assert msg["In-Reply-To"] == "<lead@acme.test>"
    assert msg["References"] == "<first@coldbrew.test> <lead@acme.test>"
