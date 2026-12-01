"""Reading and writing the harness's mailboxes, the way a person's mail client would: over IMAPS with the default,
certificate-checking SSL context (the test CA comes from SSL_CERT_FILE). Plus GreenMail's admin API to purge mail.

Tests use this to see what arrived (`messages`, `wait_for`) and to drop in what a lead or their mail server sent back
(`append_at`, with the IMAP internal date set to the test clock so the inbox reader's look-back window finds it).
"""

import email
import email.policy
import imaplib
import os
import ssl
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from email.message import EmailMessage

from harness.settings import MAIL_HOST, PORTS

TIMEOUT = 15


def _password() -> str:
    pw = os.environ.get("HARNESS_MAILBOX_PASSWORD")
    if not pw:
        raise RuntimeError("HARNESS_MAILBOX_PASSWORD isn't set: load the harness settings first (settings.activate).")
    return pw


@contextmanager
def connect(address: str, password: str | None = None) -> Iterator[imaplib.IMAP4_SSL]:
    imap = imaplib.IMAP4_SSL(MAIL_HOST, PORTS["imaps"], ssl_context=ssl.create_default_context(), timeout=TIMEOUT)
    try:
        imap.login(address, password or _password())
        yield imap
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass


def _quote(folder: str) -> str:
    return '"' + folder.replace('"', '\\"') + '"'


def folders(address: str) -> list[str]:
    with connect(address) as imap:
        _, rows = imap.list()
    out = []
    for row in rows or []:
        text = row.decode() if isinstance(row, bytes) else str(row)
        out.append(text.rsplit(" ", 1)[-1].strip('"'))
    return out


def ensure_folder(address: str, folder: str) -> None:
    if folder.upper() == "INBOX" or folder in folders(address):
        return
    with connect(address) as imap:
        typ, data = imap.create(_quote(folder))
        if typ != "OK":
            raise RuntimeError(f"Couldn't create {folder} in {address}: {data}")


def messages(address: str, folder: str = "INBOX") -> list[EmailMessage]:
    """Every message in the folder, oldest first, without marking any read."""
    if folder.upper() != "INBOX" and folder not in folders(address):
        return []
    with connect(address) as imap:
        typ, _ = imap.select(_quote(folder), readonly=True)
        if typ != "OK":
            return []
        _, ids = imap.search(None, "ALL")
        out: list[EmailMessage] = []
        for num in (ids[0] or b"").split():
            _, data = imap.fetch(num, "(BODY.PEEK[])")
            raw = next((part[1] for part in data if isinstance(part, tuple)), b"")
            out.append(email.message_from_bytes(raw, policy=email.policy.default))  # type: ignore[arg-type]
        return out


def wait_for(address: str, predicate: Callable[[EmailMessage], bool], folder: str = "INBOX", timeout: float = 20,
             what: str = "a matching message") -> EmailMessage:  # fmt: skip
    """The first message that matches, waiting up to `timeout` seconds. Fails naming the mailbox and what was expected."""
    deadline = time.monotonic() + timeout
    seen = 0
    while True:
        found = messages(address, folder)
        seen = len(found)
        for msg in found:
            if predicate(msg):
                return msg
        if time.monotonic() > deadline:
            subjects = [m.get("Subject") for m in found]
            raise AssertionError(f"{address} {folder}: no {what} within {timeout:.0f}s ({seen} messages there: {subjects})")
        time.sleep(0.5)


def append_at(address: str, folder: str, message: EmailMessage | bytes, when: datetime) -> None:
    """Put a message in a mailbox as if it arrived at `when` (the test clock)."""
    ensure_folder(address, folder)
    raw = bytes(message) if isinstance(message, EmailMessage) else message
    with connect(address) as imap:
        typ, data = imap.append(_quote(folder), None, imaplib.Time2Internaldate(when), raw)
        if typ != "OK":
            raise RuntimeError(f"Couldn't add a message to {address} {folder}: {data}")


def move(address: str, predicate: Callable[[EmailMessage], bool], source: str, target: str) -> int:
    """Move matching messages between folders (e.g. a warm-up email into Junk). Returns how many moved."""
    ensure_folder(address, target)
    moved = 0
    with connect(address) as imap:
        imap.select(_quote(source))
        _, ids = imap.search(None, "ALL")
        for num in (ids[0] or b"").split():
            _, data = imap.fetch(num, "(BODY.PEEK[])")
            raw = next((part[1] for part in data if isinstance(part, tuple)), b"")
            if predicate(email.message_from_bytes(raw, policy=email.policy.default)):  # type: ignore[arg-type]
                imap.copy(num, _quote(target))
                imap.store(num, "+FLAGS", "\\Deleted")
                moved += 1
        imap.expunge()
    return moved


def purge_all() -> None:
    """Empty every mailbox on the harness's mail server (GreenMail admin API; research spike T006)."""
    req = urllib.request.Request(f"http://127.0.0.1:{PORTS['greenmail_api']}/api/mail/purge", method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
        if res.status != 200:
            raise RuntimeError(f"GreenMail purge answered {res.status}")


def message_id(msg: EmailMessage) -> str:
    return (msg.get("Message-ID") or "").strip()
