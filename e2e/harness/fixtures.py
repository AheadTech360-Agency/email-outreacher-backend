"""The harness's fixed test data (data-model §2–4) and builders for the messages tests drop into mailboxes.

Everything here is fictional. Addresses are on the reserved `.test` top-level domain, which can never be a real
mailbox. Passwords are not here: they're random per `up` (HARNESS_MAILBOX_PASSWORD / HARNESS_ACCOUNT_PASSWORD).
"""

import email
import email.policy
import email.utils
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage

SENDER_DOMAIN = "coldbrew.test"
LEAD_DOMAIN = "leads.test"
BLOCKED_DOMAIN = "blocked.test"  # on the do-not-contact list
COMPANY_DOMAIN = "acme.test"  # three leads at one company (company stop)
# A real free-mail domain, because free-mail detection needs one. Harness mailboxes only ever send to GreenMail on
# 127.0.0.1, which accepts every address and never relays, so nothing reaches Gmail.
FREE_MAIL_DOMAIN = "gmail.com"
BOUNCE_DOMAIN = "bounce.test"  # the SMTP gate refuses these recipients: 550 5.1.1 (permanent)
LATER_DOMAIN = "later.test"  # the SMTP gate refuses these recipients: 451 4.2.0 (temporary)
FORWARD_DOMAIN = "forward.test"  # Phase 2: where Master Inbox forwards go (a colleague's mailbox)
FORWARD_TO = f"colleague@{FORWARD_DOMAIN}"


@dataclass(frozen=True)
class Mailbox:
    address: str
    role: str  # sending | warming | spare | lead


MAILBOXES = [
    Mailbox(f"send1@{SENDER_DOMAIN}", "sending"),
    Mailbox(f"send2@{SENDER_DOMAIN}", "sending"),
    Mailbox(f"warm1@{SENDER_DOMAIN}", "warming"),
    Mailbox(f"warm2@{SENDER_DOMAIN}", "warming"),
    Mailbox(f"spare1@{SENDER_DOMAIN}", "spare"),
    Mailbox(f"spare2@{SENDER_DOMAIN}", "spare"),
    *[Mailbox(f"lead{n}@{LEAD_DOMAIN}", "lead") for n in range(1, 11)],
    Mailbox(f"blocked1@{BLOCKED_DOMAIN}", "lead"),
    # Phase 1 (specs/002-sending-rules quickstart): one company, free mail, and the SMTP gate's refused domains.
    *[Mailbox(f"{name}@{COMPANY_DOMAIN}", "lead") for name in ("ana", "ben", "cy")],
    *[Mailbox(f"freelancer{n}@{FREE_MAIL_DOMAIN}", "lead") for n in (1, 2)],
    Mailbox(f"slow@{LATER_DOMAIN}", "lead"),
    # Phase 2 (specs/003-master-inbox): a colleague the Master Inbox forwards to.
    Mailbox(FORWARD_TO, "spare"),
    # Phase 3 (specs/004-sequence-variants): 40 leads for split and spintax tests, seeded only when a test asks.
    *[Mailbox(f"many{n:02}@many.test", "lead") for n in range(1, 41)],
]
BY_ADDRESS = {m.address: m for m in MAILBOXES}


def greenmail_users(password: str) -> str:
    """The -Dgreenmail.users value: every mailbox, all with the harness's mailbox password."""
    return ",".join(f"{m.address}:{password}" for m in MAILBOXES)


@dataclass(frozen=True)
class Account:
    email: str
    name: str
    role: str  # admin | management | sales
    in_workspace: bool


ACCOUNTS = [
    Account(f"admin@{SENDER_DOMAIN}", "E2E Admin", "admin", False),  # admins open every workspace
    Account(f"manager@{SENDER_DOMAIN}", "E2E Manager", "management", True),
    Account(f"sales@{SENDER_DOMAIN}", "E2E Sales", "sales", True),
    # Phase 2 (FR-017): a Prospector never opens the sending dashboard.
    Account(f"prospector@{SENDER_DOMAIN}", "E2E Prospector", "prospector", True),
]
MANAGER = ACCOUNTS[1]
SALES = ACCOUNTS[2]
PROSPECTOR = ACCOUNTS[3]

WORKSPACE_NAME = "E2E Workspace"
ICP_NAME = "E2E Med Spas"
PERSONA_NAME = "Ava Brooks"
PERSONA_SIGNATURE = "Ava Brooks\nGrowth, Coldbrew E2E"


@dataclass(frozen=True)
class SeedLead:
    key: str  # stable name tests use
    first_name: str
    last_name: str
    company: str
    email: str | None
    linkedin_url: str | None = None
    first_email: tuple[str, str] | None = None  # approved step-1 (subject, body); None = no approved email
    # The company's own domain (its website). None: the email's domain is the company's (acme.test, blocked.test...).
    # Each lead1..10 works at a different company, as real leads do (company stop, specs/002-sending-rules US1).
    company_domain: str | None = None


def _first(n: int, first: str, company: str) -> tuple[str, str]:
    return (f"Quick idea for {company}", f"Hi {first},\n\nE2E first email number {n} for {company}.\n\nWorth a chat?")


_PEOPLE = [("Mia", "Lopez", "Glow Med Spa"), ("Noah", "Patel", "Pure Skin Studio"), ("Emma", "Chen", "Radiant Clinic"),
           ("Liam", "Garcia", "Bloom Aesthetics"), ("Olivia", "Kim", "Velvet Spa"), ("Lucas", "Nguyen", "Halo Skin"),
           ("Ava", "Rossi", "Lumen Med Spa"), ("Ethan", "Silva", "Aura Wellness"), ("Sofia", "Haddad", "Fern Clinic"),
           ("Leo", "Novak", "Crest Aesthetics")]  # fmt: skip

SEED_LEADS: list[SeedLead] = [
    SeedLead(f"lead{n}", first, last, company, f"lead{n}@{LEAD_DOMAIN}",
             first_email=None if n == 10 else _first(n, first, company),  # lead10: no approved first email
             company_domain=company.lower().replace(" ", "-") + ".test")
    for n, (first, last, company) in enumerate(_PEOPLE, start=1)
] + [
    SeedLead("no_email", "Nadia", "Quinn", "Quiet Spa", None, linkedin_url="https://www.linkedin.com/in/e2e-no-email"),
    SeedLead("blocked", "Boris", "Vale", "Blocked Clinic", f"blocked1@{BLOCKED_DOMAIN}", first_email=_first(99, "Boris", "Blocked Clinic")),
    # Phase 1
    *[SeedLead(key, first, last, "Acme Clinics", f"{key}@{COMPANY_DOMAIN}", first_email=_first(n, first, "Acme Clinics"))
      for n, (key, first, last) in enumerate([("ana", "Ana", "Diaz"), ("ben", "Ben", "Ito"), ("cy", "Cy", "Moreau")], start=20)],
    *[SeedLead(f"freelancer{n}", first, "Ray", f"{first} Studio", f"freelancer{n}@{FREE_MAIL_DOMAIN}", first_email=_first(30 + n, first, f"{first} Studio"))
      for n, first in ((1, "Fay"), (2, "Gus"))],
    SeedLead("nobody", "No", "Body", "Gone Clinic", f"nobody@{BOUNCE_DOMAIN}", first_email=_first(40, "No", "Gone Clinic")),
    SeedLead("slow", "Sam", "Low", "Slow Clinic", f"slow@{LATER_DOMAIN}", first_email=_first(41, "Sam", "Slow Clinic")),
]  # fmt: skip
ACME = ["ana", "ben", "cy"]
MANY_DOMAIN = "many.test"
# Phase 3: not in the shared seed (seed.add_many_leads adds the first n when a test asks), each at its own company.
MANY_LEADS: list[SeedLead] = [
    SeedLead(f"many{n:02}", "Pat", f"Many{n:02}", f"Many Clinic {n:02}", f"many{n:02}@{MANY_DOMAIN}",
             first_email=_first(100 + n, "Pat", f"Many Clinic {n:02}"), company_domain=f"many-clinic-{n:02}.test")
    for n in range(1, 41)
]  # fmt: skip
MANY = [lead.key for lead in MANY_LEADS]
LEADS = {lead.key: lead for lead in SEED_LEADS + MANY_LEADS}


# ---------- Messages tests drop into mailboxes ----------


def _message(sender: str, to: str, subject: str, body: str, in_reply_to: str | None = None, when: datetime | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = email.utils.make_msgid(domain=sender.split("@")[-1])
    msg["Date"] = email.utils.format_datetime(when) if when else email.utils.formatdate(localtime=False)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    return msg


def reply_from(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None,
               text: str = "Thanks, this sounds interesting. Can we talk Thursday?", *, html_only: bool = False,
               attachment: bool = False, quote: bool = True, subject: str | None = None) -> EmailMessage:  # fmt: skip
    """A lead's answer threaded on `in_reply_to` (In-Reply-To and References). `text` is what they wrote; under it the
    usual "On … wrote:" quote unless quote=False. html_only: only a text/html part (no text/plain), as some mail apps
    send. attachment: a small PDF attached. subject: instead of "Re: <original>"."""
    body = f"{text}\n\nOn Mon, someone wrote:\n> {original_subject}" if quote else text
    msg = _message(lead_address, to_sender, subject or f"Re: {original_subject}", body, in_reply_to, when)
    if html_only:
        paragraphs = "".join(f"<p>{line}</p>" for line in body.split("\n") if line.strip())
        msg.set_content(f"<html><body>{paragraphs}</body></html>", subtype="html")
    if attachment:
        msg.add_attachment(b"%PDF-1.4 e2e", maintype="application", subtype="pdf", filename="brochure.pdf")
    return msg


def interested_reply(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None) -> EmailMessage:
    """The stand-in AI tags this Interested (harness.ticks.stand_in_tagger)."""
    return reply_from(lead_address, to_sender, original_subject, in_reply_to, when, text="Yes, I'm interested in this. Send me a time.")


def not_interested_reply(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None) -> EmailMessage:
    """The stand-in AI tags this Not interested."""
    return reply_from(lead_address, to_sender, original_subject, in_reply_to, when, text="Thanks, but we're not interested right now.")


def quoted_reply(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None) -> EmailMessage:
    """Several lines of the lead's own words, then the email they answer quoted with ">" lines."""
    text = "Hi Ava,\n\nGood timing. We are looking at this for next quarter.\nCould you share pricing?\n\nBest,\nMia"
    body = f"{text}\n\nOn Mon, 23 Nov 2026 at 10:00, Ava Brooks <{to_sender}> wrote:\n> {original_subject}\n> Worth a chat?"
    return _message(lead_address, to_sender, f"Re: {original_subject}", body, in_reply_to, when)


LONG_REPLY_BYTES = 120_000


def long_reply(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None) -> EmailMessage:
    """About 120 kB of the lead's own words: more than the 100 kB kept per message (specs/003-master-inbox FR-004)."""
    line = "We have a lot of questions about this and want to go through each of them in detail. "
    text = "Here is everything.\n" + "\n".join(line for _ in range(LONG_REPLY_BYTES // len(line) + 1))
    return reply_from(lead_address, to_sender, original_subject, in_reply_to, when, text=text, quote=False)


def unsubscribe_from(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None) -> EmailMessage:
    return reply_from(lead_address, to_sender, original_subject, in_reply_to, when, text="Please remove me from your list. Unsubscribe.")


def out_of_office_from(lead_address: str, to_sender: str, original_subject: str, in_reply_to: str, when: datetime | None = None) -> EmailMessage:
    msg = _message(lead_address, to_sender, f"Automatic reply: {original_subject}",
                   "I'm out of the office until next week with limited access to email.", in_reply_to, when)  # fmt: skip
    msg["Auto-Submitted"] = "auto-replied"
    return msg


def bounce_for(lead_address: str, to_sender: str, original_message_id: str, original_subject: str, when: datetime | None = None,
               status: str = "5.1.1") -> EmailMessage:  # fmt: skip
    """A realistic delivery status notification (RFC 3464) from the recipient's mail server, written out the way a
    real server sends one, with the original email's headers inside it (how the engine matches it to what it sent)."""
    domain = lead_address.split("@")[1]
    date = email.utils.format_datetime(when) if when else email.utils.formatdate(localtime=False)
    boundary = "=_e2e_dsn_boundary"
    permanent = status.startswith("5")  # 5.x.x: failed for good; 4.x.x: delayed, the server keeps trying
    code, action = ("550", "failed") if permanent else ("451", "delayed")
    human = (f"Your message could not be delivered to {lead_address}.\n{code} {status} The email account that you tried to "
             "reach does not exist.") if permanent else (f"Delivery to {lead_address} is delayed; the server will keep "
                                                         f"trying.\n{code} {status} Try again later.")  # fmt: skip
    diagnostic = f"{code} {status} {'user unknown' if permanent else 'try again later'}"
    raw = f"""\
From: Mail Delivery System <mailer-daemon@mx.{domain}>
To: {to_sender}
Subject: Undelivered Mail Returned to Sender
Message-ID: {email.utils.make_msgid(domain="mx." + domain)}
Date: {date}
Auto-Submitted: auto-replied
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="{boundary}"

--{boundary}
Content-Type: text/plain; charset=us-ascii

This is the mail system at host mx.{domain}.

{human}

--{boundary}
Content-Type: message/delivery-status

Reporting-MTA: dns; mx.{domain}

Final-Recipient: rfc822; {lead_address}
Original-Recipient: rfc822; {lead_address}
Action: {action}
Status: {status}
Diagnostic-Code: smtp; {diagnostic}

--{boundary}
Content-Type: text/rfc822-headers

From: {to_sender}
To: {lead_address}
Subject: {original_subject}
Message-ID: {original_message_id}

--{boundary}--
"""
    return email.message_from_bytes(raw.replace("\n", "\r\n").encode(), policy=email.policy.default)  # type: ignore[return-value]


def warmup_like(sender: str, to: str, when: datetime | None = None) -> EmailMessage:
    """A message carrying the warmer's own header, as warm-up mail does (services/warmup.HEADER)."""
    msg = _message(sender, to, "Catching up next week", "Hi,\n\nShall we catch up next week?\n\nThanks!", None, when)
    msg["X-Coldbrew-Warmup"] = "1"
    return msg
