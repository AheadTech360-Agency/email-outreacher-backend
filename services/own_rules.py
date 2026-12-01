"""The pure rules behind Coldbrew's own sending (specs/002-sending-rules): what a lead's company is, which list keys an
address matches, the signed unsubscribe link token, per-weekday sending hours, and how many emails a campaign's settings
allow a day. No database and no network here, so every rule is unit-tested (tests/test_own_rules.py)."""

import base64
import hashlib
import hmac
import math
import re
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# ---------- Company domain (research R5) ----------

# Public email providers: a shared domain here is never a company (a reply from one Gmail user stops nobody else).
FREE_MAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "ymail.com",
    "rocketmail.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "gmx.com",
    "gmx.net", "gmx.de", "mail.com", "zoho.com", "zohomail.com", "yandex.com", "yandex.ru", "qq.com", "163.com", "126.com",
    "fastmail.com", "hey.com", "tutanota.com", "web.de", "mail.ru", "inbox.com", "comcast.net", "verizon.net", "att.net",
    "sbcglobal.net", "bellsouth.net", "cox.net", "charter.net", "earthlink.net", "btinternet.com", "orange.fr", "free.fr",
    "laposte.net", "libero.it", "yahoo.co.uk", "yahoo.co.in", "yahoo.fr", "yahoo.de", "yahoo.es", "yahoo.it",
    "yahoo.com.au", "yahoo.com.br", "hotmail.co.uk", "hotmail.fr", "hotmail.de", "hotmail.it", "hotmail.es",
    "live.co.uk", "live.fr", "outlook.fr", "outlook.de", "rediffmail.com",
})  # fmt: skip

# Second-level public suffixes, so "clinic.co.uk" (not "co.uk") is the company. A short list, not the full public
# suffix list: enough for the markets Coldbrew sells into.
SECOND_LEVEL = frozenset({
    "co.uk", "org.uk", "ac.uk", "gov.uk", "ltd.uk", "plc.uk", "me.uk", "com.au", "net.au", "org.au", "co.nz", "org.nz",
    "co.in", "net.in", "org.in", "co.za", "com.br", "com.mx", "com.ar", "com.pk", "com.sg", "com.my", "com.tr", "com.cn",
    "com.hk", "com.tw", "co.jp", "co.kr", "com.ph", "com.ng", "co.il", "com.sa", "com.eg",
})  # fmt: skip


def _host(value: str | None) -> str | None:
    """The host name in an email address, a URL or a bare domain; lower case, without www."""
    v = (value or "").strip().lower()
    if not v:
        return None
    if "@" in v and "://" not in v:
        v = v.rsplit("@", 1)[1]
    elif "://" in v or "/" in v:
        v = urlsplit(v if "://" in v else f"http://{v}").hostname or ""
    v = v.split(":")[0].strip(".")
    if v.startswith("www."):
        v = v[4:]
    return v if "." in v and re.fullmatch(r"[a-z0-9.-]+", v) else None


def registrable(value: str | None) -> str | None:
    """The part of a domain a company registers: acme.com for shop.eu.acme.com, clinic.co.uk for mail.clinic.co.uk."""
    host = _host(value)
    if not host:
        return None
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_free_mail(value: str | None) -> bool:
    host = _host(value)
    return bool(host) and (host in FREE_MAIL_DOMAINS or registrable(host) in FREE_MAIL_DOMAINS)


def company_domain(website: str | None = None, domain: str | None = None, email: str | None = None) -> str | None:
    """A lead's company, as a domain: their company website's, else their email address's; never a free-mail domain."""
    for value in (website, domain, email):
        if _host(value):
            return None if is_free_mail(value) else registrable(value)
    return None


# ---------- Keys an address is matched by on the lists (research R8) ----------


def _with_parents(host: str) -> list[str]:
    labels = host.split(".")
    return [".".join(labels[i:]) for i in range(len(labels) - 1)]  # never a bare top-level domain


def address_keys(email: str | None, domain: str | None = None) -> list[tuple[str, str]]:
    """The bounce-list / do-not-contact keys an address matches: itself, its domain and every parent domain (so an
    entry for acme.com also blocks ana@eu.acme.com), and the company's domain the same way."""
    keys: list[tuple[str, str]] = []
    address = (email or "").strip().lower()
    if "@" in address:
        keys.append(("email", address))
        if host := _host(address):
            keys += [("domain", d) for d in _with_parents(host)]
    if host := _host(domain):
        keys += [("domain", d) for d in _with_parents(host)]
    return list(dict.fromkeys(keys))


# ---------- Unsubscribe link token (research R9) ----------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes | None:
    try:
        data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        return None
    # Only the canonical spelling: base64's padding bits would otherwise let a changed last character decode the same.
    return data if _b64(data) == text else None


def unsubscribe_key(own_secret: str | None, api_secret: str | None) -> bytes:
    """UNSUBSCRIBE_SECRET when set, else a key derived from API_SECRET (so no new setting is required)."""
    if own_secret:
        return hashlib.sha256(b"coldbrew-unsubscribe:" + own_secret.encode()).digest()
    if api_secret:
        return hmac.new(api_secret.encode(), b"coldbrew-unsubscribe", hashlib.sha256).digest()
    raise ValueError("Set UNSUBSCRIBE_SECRET or API_SECRET to make unsubscribe links.")


def _mac(enrollment: bytes, key: bytes) -> str:
    return _b64(hmac.new(key, enrollment, hashlib.sha256).digest())[:22]


def make_token(enrollment_id: UUID, key: bytes) -> str:
    raw = enrollment_id.bytes
    return f"{_b64(raw)}.{_mac(raw, key)}"


def read_token(token: str, key: bytes) -> UUID | None:
    """The enrollment a token was made for, or None for anything that isn't exactly a token this key made."""
    if not isinstance(token, str) or len(token) > 64 or token.count(".") != 1:
        return None
    left, right = token.split(".")
    raw = _unb64(left)
    if raw is None or len(raw) != 16 or len(right) != 22:
        return None
    if not hmac.compare_digest(_mac(raw, key), right):
        return None
    return UUID(bytes=raw)


# ---------- Sending hours per weekday (research R2) ----------

DEFAULT_SCHEDULE = {"timezone": "America/New_York", "start": "09:00", "end": "17:00", "days": [1, 2, 3, 4, 5, 6]}
CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _minutes(clock: str) -> int:
    h, m = clock.split(":")
    return int(h) * 60 + int(m)


def normalize_schedule(raw: dict | None) -> dict:
    """{"timezone", "hours": {"1": {"start", "end"}, …}} for days 1 (Monday) to 7 that are on. An old schedule
    (start, end, days) becomes the same window on each of its days. Raises ValueError for one that can't be used."""
    raw = dict(raw or DEFAULT_SCHEDULE)
    timezone = raw.get("timezone") or DEFAULT_SCHEDULE["timezone"]
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"{timezone} isn't a timezone.") from exc
    if "hours" in raw and raw["hours"] is not None:
        hours = {str(k): {"start": v.get("start"), "end": v.get("end")} for k, v in dict(raw["hours"]).items()}
    else:
        old = {**DEFAULT_SCHEDULE, **raw}
        hours = {str(int(d)): {"start": old["start"], "end": old["end"]} for d in old["days"]}
    if not hours:
        raise ValueError("Pick at least one day to send on.")
    for day, w in hours.items():
        if day not in {"1", "2", "3", "4", "5", "6", "7"}:
            raise ValueError("Days go from 1 (Monday) to 7 (Sunday).")
        if not (isinstance(w["start"], str) and CLOCK.match(w["start"]) and isinstance(w["end"], str) and CLOCK.match(w["end"])):
            raise ValueError("Times look like 09:00.")
        if _minutes(w["start"]) >= _minutes(w["end"]):
            raise ValueError("Each day's window must start before it ends.")
    return {"timezone": timezone, "hours": dict(sorted(hours.items()))}


def legacy_fields(schedule: dict) -> dict:
    """The old start/end/days for a per-day schedule (earliest start, latest end, the days on), kept alongside `hours`
    so code that reads the old shape keeps working."""
    hours = schedule["hours"]
    return {"start": min(w["start"] for w in hours.values()), "end": max(w["end"] for w in hours.values()),
            "days": sorted(int(d) for d in hours)}  # fmt: skip


# ---------- Capacity (data-model §10) ----------


def capacity(hours: dict, min_gap: int, max_gap: int, mailbox_limits: list[int]) -> dict:
    """Emails a day the settings allow: per mailbox, the longest open day's minutes over the average send delay; then
    each mailbox's own daily limit caps its share."""
    longest = max((_minutes(w["end"]) - _minutes(w["start"]) for w in hours.values()), default=0)
    per = math.floor(longest / ((min_gap + max_gap) / 2)) if longest and (min_gap + max_gap) else 0
    return {"perMailboxPerDay": per, "mailboxes": len(mailbox_limits), "perDay": sum(min(per, lim) for lim in mailbox_limits),
            "windowHours": round(longest / 60, 2)}  # fmt: skip


# ---------- A/B variants (specs/004-sequence-variants research R2) ----------


def pick_variant(weights: dict[str, int], assigned: dict[str, int], paused: set[str]) -> str:
    """The variant a new lead gets at a step: the active one furthest below its share of the split, so shares match the
    split exactly rather than on average (weights: letter -> weight; assigned: letter -> leads given it so far). A
    paused variant gets no one, and its share goes to the others in proportion. Ties go to the earlier letter."""
    active = {letter: w for letter, w in weights.items() if letter not in paused and w > 0}
    if not active:
        raise ValueError("Every variant of this step is paused.")
    total = sum(active.values())
    after = sum(assigned.get(letter, 0) for letter in active) + 1
    return max(sorted(active), key=lambda letter: (active[letter] / total * after - assigned.get(letter, 0), -ord(letter[0])))
