"""Coldbrew's own sending, the parts with no database: filling in a step's text, building the email (threaded under the
first one), the sending window, and telling what an incoming email is (a reply, a bounce, an unsubscribe, an
out-of-office). services/own_sending.py runs them against the database; routers/campaigns.py serves the dashboard.
"""

import random
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from email.message import EmailMessage, Message
from email.utils import formataddr, getaddresses, make_msgid, parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

# ---------- Text ----------

VARIABLE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*(?:\|([^}]*))?\}\}")
VARIABLES = {
    "firstName": "Their first name",
    "lastName": "Their last name",
    "company": "Their company",
    "title": "Their job title",
    "email1Subject": "The subject of the first email Coldbrew wrote for them",
    "email1Body": "The body of the first email Coldbrew wrote for them",
    "senderName": "The sending mailbox's name (or its persona's)",
    "signature": "The persona's signature",
    "followUp": "A follow-up Coldbrew writes for this lead with your follow-up prompts (emails 2 to 5 only)",
}
# Steps {{followUp}} can be used in: Coldbrew has a follow-up prompt for each (follow-up 2 to 5).
FOLLOW_UP_STEPS = range(2, 6)
# What a LinkedIn or Instagram step can use: no email parts, no signature (a DM has none).
SOCIAL_VARIABLES = {
    "firstName": "Their first name",
    "lastName": "Their last name",
    "company": "Their company",
    "title": "Their job title",
    "senderName": "The name of the mailbox the account belongs to (or its persona's)",
    "aiMessage": "A message Coldbrew writes for this lead with the channel's prompt (Prompts page): the connection note for a LinkedIn request, or the message",
}


class MissingValue(Exception):
    """A step uses a value this lead doesn't have, with no fallback ({{firstName|there}} gives one)."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def render(template: str, values: dict[str, str]) -> str:
    """{{name}} is replaced by its value; {{name|fallback}} uses the fallback when the value is empty. A value that's
    empty with no fallback raises MissingValue, so an email never goes out with a hole in it."""

    def one(m: re.Match) -> str:
        name, fallback = m.group(1), m.group(2)
        value = (values.get(name) or "").strip()
        if value:
            return value
        if fallback is not None:
            return fallback.strip()
        raise MissingValue(name)

    return VARIABLE.sub(one, template)


def unknown_variables(template: str, allowed: dict[str, str] | None = None) -> list[str]:
    """Names in {{...}} that aren't variables, so a typo is caught when the step is saved, not when it sends."""
    return sorted({m.group(1) for m in VARIABLE.finditer(template)} - set(VARIABLES if allowed is None else allowed))


# ---------- The email ----------


@dataclass
class Outgoing:
    from_name: str
    from_email: str
    to_email: str
    subject: str
    body: str
    signature: str = ""
    # The first email's Message-ID, for a follow-up in the same thread.
    in_reply_to: str | None = None
    # One-click unsubscribe (specs/002-sending-rules US3): the lead's page, the text before it in the body, and the URL
    # mail apps POST to (RFC 8058). None: no link in this email, and the mailto header only, as before.
    unsubscribe_url: str | None = None
    unsubscribe_text: str = "Unsubscribe"
    one_click_url: str | None = None
    # The lead's name for the To field ("Mia Lopez <mia@…>"); empty: the bare address.
    to_name: str = ""
    # The References header for an answer from the Master Inbox (specs/003-master-inbox R4): the thread's Message-IDs,
    # oldest first. None: References is In-Reply-To, as every campaign email has it.
    references: list[str] | None = None


def build_message(o: Outgoing) -> tuple[EmailMessage, str]:
    """The email, plain text, with its own Message-ID (returned: replies point back at it). A follow-up carries
    In-Reply-To and References so it lands in the same thread. Every email can be unsubscribed from in one click."""
    msg = EmailMessage()
    domain = o.from_email.rsplit("@", 1)[-1]
    message_id = make_msgid(domain=domain)
    msg["Message-ID"] = message_id
    msg["From"] = formataddr((o.from_name, o.from_email)) if o.from_name else o.from_email
    msg["To"] = formataddr((o.to_name, o.to_email)) if o.to_name.strip() else o.to_email
    msg["Subject"] = o.subject
    if o.in_reply_to:
        msg["In-Reply-To"] = o.in_reply_to
        msg["References"] = " ".join(o.references) if o.references else o.in_reply_to
    mailto = f"<mailto:{o.from_email}?subject=unsubscribe>"
    if o.one_click_url:
        # RFC 8058: mail apps offer their own Unsubscribe button and POST here; the mailto stays as a fallback.
        msg["List-Unsubscribe"] = f"<{o.one_click_url}>, {mailto}"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    else:
        msg["List-Unsubscribe"] = mailto
    body = o.body.rstrip()
    if o.signature.strip():
        body = f"{body}\n\n{o.signature.strip()}"
    if o.unsubscribe_url:
        body = f"{body}\n\n{o.unsubscribe_text.strip() or 'Unsubscribe'}: {o.unsubscribe_url}"
    msg.set_content(body + "\n")
    return msg, message_id


def reply_subject(first_subject: str) -> str:
    return first_subject if first_subject.lower().startswith("re:") else f"Re: {first_subject}"


# ---------- When ----------

DEFAULT_SCHEDULE = {"timezone": "America/New_York", "start": "09:00", "end": "17:00", "days": [1, 2, 3, 4, 5, 6]}


def _clock(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def clean_schedule(raw: dict | None) -> dict:
    """A sending window that can be used: a real timezone, start before end, days 1 (Monday) to 7 (Sunday)."""
    s = {**DEFAULT_SCHEDULE, **(raw or {})}
    ZoneInfo(s["timezone"])  # raises for an unknown zone
    if _clock(s["start"]) >= _clock(s["end"]):
        raise ValueError("The sending window must start before it ends.")
    days = sorted({int(d) for d in s["days"]})
    if not days or any(d < 1 or d > 7 for d in days):
        raise ValueError("Pick at least one day to send on.")
    return {"timezone": s["timezone"], "start": s["start"], "end": s["end"], "days": days}


def _windows(schedule: dict) -> tuple[ZoneInfo, dict[int, tuple[time, time]]]:
    """The timezone and each sending day's own window (specs/002-sending-rules FR-021). An old schedule (start, end,
    days) is the same window on each of its days, so it behaves exactly as before."""
    from services.own_rules import normalize_schedule

    n = normalize_schedule(schedule)
    return ZoneInfo(n["timezone"]), {int(d): (_clock(w["start"]), _clock(w["end"])) for d, w in n["hours"].items()}


def in_window(schedule: dict, now: datetime) -> bool:
    zone, windows = _windows(schedule)
    local = now.astimezone(zone)
    window = windows.get(local.isoweekday())
    return window is not None and window[0] <= local.time() < window[1]


def next_send_time(schedule: dict, after: datetime, rng: random.Random | None = None) -> datetime:
    """A random moment inside the window, on or after `after`: the first sending day it fits in. Spreading the
    times keeps a mailbox from sending in bursts."""
    rng = rng or random.Random()
    zone, windows = _windows(schedule)
    local = after.astimezone(zone)
    for offset in range(0, 15):
        day = (local + timedelta(days=offset)).date()
        window = windows.get(day.isoweekday())
        if window is None:
            continue
        open_at = datetime.combine(day, window[0], zone)
        close_at = datetime.combine(day, window[1], zone)
        earliest = max(open_at, local) if offset == 0 else open_at
        if earliest >= close_at:
            continue
        span = (close_at - earliest).total_seconds()
        # Most of the day's sends land in its first part, so a day's work isn't pushed past closing.
        return (earliest + timedelta(seconds=rng.uniform(0, span * 0.6))).astimezone(UTC)
    raise ValueError("No sending day in the next two weeks.")


# ---------- What came in ----------

BOUNCE_FROM = re.compile(r"^(mailer-daemon|postmaster|mail-daemon|mailerdaemon)@", re.I)
AUTO_SUBJECT = re.compile(r"^(automatic reply|auto(matic)?[- ]?(reply|response)|out of (the )?office|ooo\b|away from|abwesenheit|réponse automatique)", re.I)
UNSUBSCRIBE = re.compile(r"\b(unsubscribe|remove me|take me off|stop (emailing|contacting|sending)|do not (email|contact)|don'?t (email|contact) me|opt[ -]?out)\b", re.I)
QUOTE_START = re.compile(r"^(on .{0,200}wrote:|-{2,}\s*original message|from:\s)", re.I | re.M)
MESSAGE_ID = re.compile(r"<[^<>\s]+>")


@dataclass
class Inbound:
    type: str  # reply | bounce | unsubscribe | auto_reply
    message_id: str
    from_email: str
    subject: str
    snippet: str
    received_at: datetime
    # Message-IDs it points at: ours, for matching it to the email it answers.
    refers_to: list[str] = field(default_factory=list)
    # For a bounce: whose address failed.
    failed_recipient: str | None = None


def _text_of(msg: Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and not part.get_filename():
                try:
                    return part.get_content() if hasattr(part, "get_content") else part.get_payload(decode=True).decode(errors="replace")
                except Exception:  # noqa: BLE001
                    payload = part.get_payload(decode=True) or b""
                    return payload.decode(errors="replace")
        return ""
    try:
        return msg.get_content() if hasattr(msg, "get_content") else (msg.get_payload(decode=True) or b"").decode(errors="replace")
    except Exception:  # noqa: BLE001
        return (msg.get_payload(decode=True) or b"").decode(errors="replace")


def own_words(text: str) -> str:
    """What they wrote, without the quoted email under it."""
    m = QUOTE_START.search(text)
    kept = text[: m.start()] if m else text
    return "\n".join(line for line in kept.splitlines() if not line.lstrip().startswith(">")).strip()


# ---------- The full text of an answer (specs/003-master-inbox R1) ----------

FULL_TEXT_LIMIT = 100_000  # bytes kept per message, the lead's words and the quoted email together (FR-004)


@dataclass
class FullText:
    body: str  # what they wrote
    quoted: str  # the earlier email quoted under it
    has_attachments: bool
    truncated: bool


class _HtmlText(HTMLParser):
    """Plain text from an HTML-only email: paragraphs and line breaks kept, styles and scripts dropped."""

    BLOCK = {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "table", "ul", "ol"}
    SKIP = {"style", "script", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.SKIP:
            self._skipping += 1
        elif tag == "br":
            self.parts.append("\n")
        elif tag in self.BLOCK:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)

    def text(self) -> str:
        lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in "".join(self.parts).split("\n")]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def html_to_text(html: str) -> str:
    parser = _HtmlText()
    parser.feed(html)
    parser.close()
    return parser.text()


def _is_attachment(part: Message) -> bool:
    return not part.is_multipart() and (part.get_content_disposition() == "attachment" or bool(part.get_filename()))


def _part_text(part: Message) -> str:
    try:
        return part.get_content() if hasattr(part, "get_content") else (part.get_payload(decode=True) or b"").decode(errors="replace")
    except Exception:  # noqa: BLE001 - a broken charset still gives readable text
        return (part.get_payload(decode=True) or b"").decode(errors="replace")


def _cut(text: str, limit: int) -> str:
    return text.encode()[: max(0, limit)].decode(errors="ignore")


def full_text(msg: Message) -> FullText:
    """The whole answer as plain text: the text/plain part, else the text/html part made plain; what they wrote apart
    from the quoted email under it (the same rules as own_words); attachments flagged, never kept; 100 kB at most."""
    plain = html = None
    attachments = False
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.is_multipart():
            continue
        if _is_attachment(part):
            attachments = True
            continue
        kind = part.get_content_type()
        if kind == "text/plain" and plain is None:
            plain = _part_text(part)
        elif kind == "text/html" and html is None:
            html = _part_text(part)
    text = (plain if plain is not None else html_to_text(html or "")).replace("\r\n", "\n")
    start = QUOTE_START.search(text)
    head, tail = (text[: start.start()], text[start.start():]) if start else (text, "")
    own = [line for line in head.splitlines() if not line.lstrip().startswith(">")]
    quoted_lines = [line for line in head.splitlines() if line.lstrip().startswith(">")]
    body = "\n".join(own).strip()
    quoted = "\n".join([*quoted_lines, tail.strip()] if tail.strip() else quoted_lines).strip()
    truncated = len(body.encode()) + len(quoted.encode()) > FULL_TEXT_LIMIT
    if truncated:
        body = _cut(body, FULL_TEXT_LIMIT)
        quoted = _cut(quoted, FULL_TEXT_LIMIT - len(body.encode()))
    return FullText(body, quoted, attachments, truncated)


def _failed_recipient(msg: Message) -> str | None:
    if header := msg.get("X-Failed-Recipients"):
        return header.split(",")[0].strip().lower()
    for part in msg.walk():
        if part.get_content_type() == "message/delivery-status":
            for block in part.get_payload() if isinstance(part.get_payload(), list) else []:
                for key in ("Final-Recipient", "Original-Recipient"):
                    if value := block.get(key):
                        return value.split(";")[-1].strip().lower()
    return None


DSN_STATUS = re.compile(r"^Status:\s*([245]\.\d{1,3}\.\d{1,3})", re.I | re.M)


def dsn_status(msg: Message) -> str | None:
    """The RFC 3464 status of a delivery notice ("5.1.1" failed for good, "4.2.0" delayed), or None."""
    for part in msg.walk():
        if part.get_content_type() == "message/delivery-status":
            payload = part.get_payload()
            blocks = payload if isinstance(payload, list) else []
            for block in blocks:
                if value := block.get("Status"):
                    return value.strip().split()[0]
            text = payload if isinstance(payload, str) else (part.as_string() if not blocks else "")
            if m := DSN_STATUS.search(text or ""):
                return m.group(1)
    return None


def _references(msg: Message) -> list[str]:
    ids: list[str] = []
    for header in ("In-Reply-To", "References"):
        ids += MESSAGE_ID.findall(msg.get(header) or "")
    # A bounce carries the original email inside it: its Message-ID is the one we sent.
    for part in msg.walk():
        if part.get_content_type() in ("message/rfc822", "text/rfc822-headers"):
            inner = part.get_payload()
            inner = inner[0] if isinstance(inner, list) and inner else inner
            if isinstance(inner, Message):
                ids += MESSAGE_ID.findall(inner.get("Message-ID") or "")
            elif isinstance(inner, str):
                found = re.search(r"^Message-ID:\s*(<[^>]+>)", inner, re.I | re.M)
                ids += [found.group(1)] if found else []
    return list(dict.fromkeys(ids))


def is_warmup(msg: Message, markers: list[str]) -> bool:
    """Warm-up mail (mailboxes trading emails to build their reputation): a warm-up header ("X-Warmup", "X-Lemwarm"...)
    or one of the workspace's markers (OWN_WARMUP_MARKERS) in the subject or body. Never a reply, whoever sent it."""
    if any("warmup" in name.lower().replace("-", "") or name.lower().startswith(("x-lemwarm", "x-mailwarm")) for name in msg.keys()):
        return True
    if not markers:
        return False
    haystack = f"{msg.get('Subject') or ''}\n{_text_of(msg)}".lower()
    return any(m.lower() in haystack for m in markers if m.strip())


def classify(msg: Message, fallback_time: datetime | None = None, warmup_markers: list[str] | None = None) -> Inbound | None:
    """What an incoming email is. None when it has no Message-ID (it can't be stored once), or when it's warm-up mail."""
    if is_warmup(msg, warmup_markers or []):
        return None
    message_id = (MESSAGE_ID.findall(msg.get("Message-ID") or "") or [None])[0]
    if not message_id:
        return None
    from_email = parseaddr(msg.get("From") or "")[1].lower()
    subject = (msg.get("Subject") or "").strip()
    try:
        received = parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
    except (TypeError, ValueError):
        received = None
    received = (received or fallback_time or datetime.now(UTC)).astimezone(UTC)
    text = own_words(_text_of(msg))
    snippet = re.sub(r"\s+", " ", text)[:280]
    refs = _references(msg)

    report = msg.get_content_type() == "multipart/report" and "delivery-status" in (msg.get_param("report-type") or "")
    if report or BOUNCE_FROM.match(from_email):
        # A 4.x.x status only says delivery is delayed (the server keeps trying): recorded, never a bounce
        # (specs/002-sending-rules FR-006). No status at all is a bounce, as before.
        kind = "deferred" if (dsn_status(msg) or "").startswith("4") else "bounce"
        return Inbound(kind, message_id, from_email, subject, snippet, received, refs, _failed_recipient(msg))
    auto = (msg.get("Auto-Submitted") or "no").lower() not in ("", "no") or msg.get("X-Autoreply") or msg.get("X-Autorespond")
    if auto or (msg.get("Precedence") or "").lower() in ("auto_reply", "bulk", "junk") or AUTO_SUBJECT.match(subject):
        return Inbound("auto_reply", message_id, from_email, subject, snippet, received, refs)
    if UNSUBSCRIBE.search(text[:600]) or subject.lower().strip() in ("unsubscribe", "remove", "stop"):
        return Inbound("unsubscribe", message_id, from_email, subject, snippet, received, refs)
    return Inbound("reply", message_id, from_email, subject, snippet, received, refs)


def addresses(value: str | None) -> list[str]:
    return [a.lower() for _, a in getaddresses([value or ""]) if a]
