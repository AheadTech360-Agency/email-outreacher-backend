"""Sending analytics (specs/005-sending-analytics): every number the analytics views show, worked out on read from
what Phases 1–3 record. One definition per number (research R2), so the dashboard, a campaign's view, its steps and
the campaign list never disagree. Nothing here writes.

Days are UTC days, today included (research R4); only the hour-of-day chart uses the campaign's own time zone.

Each number is one count over one of four row sets, written out once below (`_RUNS`, `_EVENTS`, `_UNSUBS`,
`_ANSWERS`), grouped by whatever a view needs (nothing, the UTC day, the campaign, the hour, the step, the variant or
the mailbox):
- Sent: step runs `sent` or `bounced` (a send refused for good is recorded as `bounced`). Dry runs, retryable
  failures and skips are never counted.
- Bounced: of those, the `bounced` ones and the `sent` ones a later bounce notice points at (its `in_reply_to` is the
  email's Message-ID). A run is one email, so an email counts once however many notices come. A bounce belongs to the
  day the email was sent, so Delivered (Sent − Bounced) is never negative for a range.
- Contacted: distinct leads with a Sent email.
- Replied, Out of office: distinct leads with a `reply` / `auto_reply` event. Unmatched mail has no enrollment and is
  never counted. The daily chart counts reply events instead (a lead replying on two days shows on both).
- Interested / Not interested: replied leads whose conversation's current tag is that tag.
- Unsubscribed: distinct leads with an unsubscribe event or an `unsubscribed` blacklist entry for the campaign (by
  link, by reply or from the Master Inbox), on the first of those times.
- Answered from the inbox: answers people sent from the Master Inbox, never part of Sent.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from models import OUTREACH_SCHEMA
from services.own_rules import normalize_schedule

CAMPAIGN_RANGES = {"7d": 7, "30d": 30}
DASHBOARD_DAYS = (7, 14, 30)


# ---------- Ranges, days and zones ----------


def day_range(days: int, now: datetime) -> tuple[date, date]:
    """The last `days` UTC days, today included: (first day, today)."""
    today = now.astimezone(UTC).date()
    return today - timedelta(days=days - 1), today


def days_between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def campaign_range(key: str, created_at: datetime, now: datetime) -> tuple[date, date]:
    """A campaign's range: the last 7 or 30 days, or all its life (from the day it was made)."""
    if key in CAMPAIGN_RANGES:
        return day_range(CAMPAIGN_RANGES[key], now)
    if key == "all":
        today = now.astimezone(UTC).date()
        return min(created_at.astimezone(UTC).date(), today), today
    raise ValueError(f"{key} isn't a range: use 7d, 30d or all.")


def campaign_zone(schedule: dict | None) -> str:
    """The campaign's time zone, read the way the sending window reads it; UTC when it can't be read."""
    try:
        return normalize_schedule(schedule or None)["timezone"]
    except (ValueError, TypeError, KeyError, AttributeError):
        return "UTC"


# ---------- The row sets every number counts ----------


def _t(table: str) -> str:
    return f'"{OUTREACH_SCHEMA}"."{table}"'


@dataclass(frozen=True)
class Scope:
    """One workspace, a time range [start, end), and optionally one campaign or one mailbox (specs/006-mailbox-panel)."""

    workspace_id: UUID
    start: datetime
    end: datetime
    sequence_id: UUID | None = None
    sender_id: UUID | None = None

    @classmethod
    def days(cls, workspace_id: UUID, first: date, last: date, sequence_id: UUID | None = None, sender_id: UUID | None = None) -> "Scope":
        return cls(workspace_id, datetime.combine(first, time(0), UTC), datetime.combine(last + timedelta(days=1), time(0), UTC), sequence_id,
                   sender_id)  # fmt: skip

    def params(self) -> dict:
        return {"ws": self.workspace_id, "start": self.start, "end": self.end, "seq": self.sequence_id, "box": self.sender_id}

    def campaign(self, column: str) -> str:
        return f"and {column} = :seq" if self.sequence_id is not None else ""

    def mailbox(self, column: str) -> str:
        return f"and {column} = :box" if self.sender_id is not None else ""


def _runs(s: Scope) -> str:
    """Sent emails (campaign steps and subsequence emails), with whether each bounced."""
    return f"""
        select r.id, r.enrollment_id, e.lead_id, e.sequence_id, r.ran_at as ts, r.step_id, r.variant, r.subsequence_id,
               r.sender_account_id, (r.status = 'bounced' or nb.in_reply_to is not null) as bounced
        from {_t("eo_step_runs")} r
        join {_t("eo_enrollments")} e on e.id = r.enrollment_id
        left join (select distinct in_reply_to from {_t("eo_inbound_events")}
                   where workspace_id = :ws and type = 'bounce' and in_reply_to is not null) nb
               on r.status = 'sent' and nb.in_reply_to = r.message_id
        where r.workspace_id = :ws and r.status in ('sent', 'bounced') and r.ran_at >= :start and r.ran_at < :end
              {s.campaign("e.sequence_id")} {s.mailbox("r.sender_account_id")}
    """


def _events(s: Scope, types: tuple[str, ...]) -> str:
    """Inbound events of these types matched to a lead in a campaign, with the conversation's current tag."""
    kinds = ", ".join(f"'{k}'" for k in types)
    return f"""
        select ev.id, ev.enrollment_id, ev.lead_id, e.sequence_id, ev.received_at as ts, ev.type, ev.in_reply_to, c.tag
        from {_t("eo_inbound_events")} ev
        join {_t("eo_enrollments")} e on e.id = ev.enrollment_id
        left join {_t("eo_conversations")} c on c.enrollment_id = ev.enrollment_id
        where ev.workspace_id = :ws and ev.type in ({kinds}) and ev.received_at >= :start and ev.received_at < :end
              {s.campaign("e.sequence_id")} {_emailed_from(s)}
    """


def _emailed_from(s: Scope) -> str:
    """With a mailbox scope: only events of leads this mailbox emailed. An event's email can only be one of theirs, so
    this narrows the rows without changing what's counted (specs/006-mailbox-panel, research R7)."""
    if s.sender_id is None:
        return ""
    return f"and ev.enrollment_id in (select mr.enrollment_id from {_t('eo_step_runs')} mr where mr.sender_account_id = :box)"


def _unsubs(s: Scope) -> str:
    """Each lead who unsubscribed from a campaign, at the first time it was recorded in the range."""
    return f"""
        select lead_id, sequence_id, min(ts) as ts from (
            select ev.lead_id, e.sequence_id, ev.received_at as ts
            from {_t("eo_inbound_events")} ev join {_t("eo_enrollments")} e on e.id = ev.enrollment_id
            where ev.workspace_id = :ws and ev.type = 'unsubscribe' and ev.received_at >= :start and ev.received_at < :end
                  {s.campaign("e.sequence_id")} {s.mailbox("e.sender_account_id")}
            union all
            select x.lead_id, x.sequence_id, x.created_at
            from {_t("eo_exclusions")} x join {_t("eo_sequences")} q on q.id = x.sequence_id
            where q.workspace_id = :ws and x.reason = 'unsubscribed' and x.lead_id is not null
                  and x.created_at >= :start and x.created_at < :end {s.campaign("x.sequence_id")}
                  {_enrolled_on(s, "x")}
        ) u group by lead_id, sequence_id
    """


def _enrolled_on(s: Scope, alias: str) -> str:
    """With a mailbox scope: only a lead whose enrollment in that campaign sends from it (an unsubscribe has no email of
    its own, so it belongs to the mailbox the lead heard from; specs/006-mailbox-panel research R2)."""
    if s.sender_id is None:
        return ""
    return (f"and exists (select 1 from {_t('eo_enrollments')} me where me.lead_id = {alias}.lead_id "
            f"and me.sequence_id = {alias}.sequence_id and me.sender_account_id = :box)")  # fmt: skip


def _answers(s: Scope) -> str:
    """Answers people sent from the Master Inbox."""
    return f"""
        select m.id, c.lead_id, c.sequence_id, m.sent_at as ts
        from {_t("eo_inbox_messages")} m join {_t("eo_conversations")} c on c.id = m.conversation_id
        where m.workspace_id = :ws and m.kind = 'answer' and m.sent_at >= :start and m.sent_at < :end
              {s.campaign("c.sequence_id")}
    """


# What a count is grouped by: one total, the UTC day, the campaign.
TOTAL, DAY, CAMPAIGN = "'all'", "to_char(x.ts at time zone 'UTC', 'YYYY-MM-DD')", "x.sequence_id::text"


async def _count(session: AsyncSession, s: Scope, rows: str, by: str = TOTAL, *, where: str = "true", leads: bool = False,
                 extra: dict | None = None) -> dict[str, int]:  # fmt: skip
    """Count the rows (or their distinct leads) of a row set, grouped by `by`: {key: count}."""
    what = "count(distinct x.lead_id)" if leads else "count(*)"
    sql = f"select {by} as k, {what} as n from ({rows}) x where {where} group by 1"
    result = await session.execute(text(sql), s.params() | (extra or {}))
    return {str(k): int(n) for k, n in result.all()}


async def _counts(session: AsyncSession, s: Scope, rows: str, by: str, measures: dict[str, tuple[str, bool]],
                  extra: dict | None = None) -> dict[str, dict[str, int]]:  # fmt: skip
    """Several counts over one row set in one pass, grouped by `by`: {measure: {key: count}}. Each measure is
    (where, distinct leads?)."""
    cols = ", ".join(f"count({'distinct x.lead_id' if leads else '*'}) filter (where {where})" for where, leads in measures.values())
    result = await session.execute(text(f"select {by} as k, {cols} from ({rows}) x group by 1"), s.params() | (extra or {}))
    out: dict[str, dict[str, int]] = {name: {} for name in measures}
    for k, *counts in result.all():
        for name, n in zip(measures, counts, strict=True):
            out[name][str(k)] = int(n)
    return out


def _one(counts: dict[str, int]) -> int:
    return counts.get("all", 0)


# The measures most views count together: emails (Sent, Bounced) and replies (leads, and of them each tag).
EMAILS = {"sent": ("true", False), "bounced": ("x.bounced", False)}
REPLIES = {"replied": ("true", True), "interested": ("x.tag = 'interested'", True), "not_interested": ("x.tag = 'not_interested'", True)}


# ---------- Totals, days and campaigns ----------


async def totals(session: AsyncSession, s: Scope) -> dict[str, int]:
    """The summary counts for a scope (FR-004)."""
    emails = await _counts(session, s, _runs(s), TOTAL, EMAILS | {"contacted": ("true", True)})
    replies = await _counts(session, s, _events(s, ("reply",)), TOTAL, REPLIES)
    sent, bounced = _one(emails["sent"]), _one(emails["bounced"])
    return {
        "contacted": _one(emails["contacted"]),
        "sent": sent,
        "bounced": bounced,
        "delivered": sent - bounced,
        "replied": _one(replies["replied"]),
        "interested": _one(replies["interested"]),
        "notInterested": _one(replies["not_interested"]),
        "outOfOffice": _one(await _count(session, s, _events(s, ("auto_reply",)), leads=True)),
        "unsubscribed": _one(await _count(session, s, _unsubs(s), leads=True)),
        "answeredFromInbox": _one(await _count(session, s, _answers(s))),
    }


async def daily(session: AsyncSession, s: Scope, first: date, last: date) -> list[dict]:
    """One row per UTC day of the range, oldest first, days with nothing included (FR-002). Replies here are events."""
    emails = await _counts(session, s, _runs(s), DAY, EMAILS)
    replies = await _counts(session, s, _events(s, ("reply",)), DAY, {"replied": ("true", False), "interested": ("x.tag = 'interested'", False)})
    sent, bounced, replied, interested = emails["sent"], emails["bounced"], replies["replied"], replies["interested"]
    unsubscribed = await _count(session, s, _unsubs(s), DAY, leads=True)
    out = []
    for d in days_between(first, last):
        k = d.isoformat()
        out.append({"day": k, "sent": sent.get(k, 0), "replied": replied.get(k, 0), "interested": interested.get(k, 0),
                    "bounced": bounced.get(k, 0), "unsubscribed": unsubscribed.get(k, 0)})  # fmt: skip
    return out


async def enrollment_counts(session: AsyncSession, workspace_id: UUID, sequence_ids: list[UUID] | None = None) -> dict[str, dict[str, int]]:
    """Per campaign, now (not by range): enrolled, queued (active with an email still to come) and finished
    (completed or stopped)."""
    only = "and sequence_id = any(:ids)" if sequence_ids is not None else ""
    rows = (await session.execute(text(f"""
        select sequence_id::text, count(*),
               count(*) filter (where status = 'active' and next_run_at is not null),
               count(*) filter (where status in ('completed', 'stopped'))
        from {_t("eo_enrollments")} where workspace_id = :ws {only} group by 1
    """), {"ws": workspace_id, "ids": sequence_ids})).all()  # fmt: skip
    return {k: {"enrolled": int(a), "queued": int(q), "finished": int(f)} for k, a, q, f in rows}


async def campaign_rows(session: AsyncSession, s: Scope) -> list[dict]:
    """Every campaign of the workspace with its range counts and its enrolled and finished leads (FR-003), most sent
    first."""
    campaigns = (await session.execute(text(f"""
        select id, name, status, channel from {_t("eo_sequences")} where workspace_id = :ws
    """), {"ws": s.workspace_id})).all()  # fmt: skip
    emails = await _counts(session, s, _runs(s), CAMPAIGN, EMAILS)
    replies = await _counts(session, s, _events(s, ("reply",)), CAMPAIGN, REPLIES)
    sent, bounced, replied, interested = emails["sent"], emails["bounced"], replies["replied"], replies["interested"]
    people = await enrollment_counts(session, s.workspace_id)
    out = []
    for cid, name, status, channel in campaigns:
        k = str(cid)
        out.append({"id": cid, "name": name, "status": status, "channel": channel, "sent": sent.get(k, 0), "replied": replied.get(k, 0),
                    "interested": interested.get(k, 0), "bounced": bounced.get(k, 0),
                    "enrolled": people.get(k, {}).get("enrolled", 0), "finished": people.get(k, {}).get("finished", 0)})  # fmt: skip
    return sorted(out, key=lambda r: (-r["sent"], r["name"].lower()))


async def overview(session: AsyncSession, workspace_id: UUID, days: int, now: datetime) -> dict:
    """The dashboard (US1): totals, replies per day and the campaigns table for the last `days` days."""
    first, last = day_range(days, now)
    s = Scope.days(workspace_id, first, last)
    return {
        "range": {"days": days, "from": first.isoformat(), "to": last.isoformat()},
        "totals": await totals(session, s),
        "daily": await daily(session, s, first, last),
        "campaigns": await campaign_rows(session, s),
    }


# ---------- One campaign (US2, US3) ----------


def _attributed_replies(s: Scope, types: tuple[str, ...] = ("reply",)) -> str:
    """Reply events, each with the email it belongs to (research R3, FR-007): the sent email whose Message-ID the reply
    refers to, else the last email sent to the lead before it. That email's step, variant, subsequence and mailbox
    get the reply. The email may be outside the range; the reply is what's counted in it."""
    return f"""
        select x.*, a.step_id, a.variant, a.subsequence_id, a.sender_account_id from ({_events(s, types)}) x
        left join lateral (
            select r.step_id, r.variant, r.subsequence_id, r.sender_account_id
            from {_t("eo_step_runs")} r
            where r.enrollment_id = x.enrollment_id and r.status = 'sent'
                  and (r.message_id = x.in_reply_to or r.ran_at <= x.ts)
            order by (r.message_id is not distinct from x.in_reply_to) desc, r.ran_at desc
            limit 1
        ) a on true
    """


# Groupings for one campaign: the hour of day in its zone, the step, the step's variant, the subsequence, the mailbox.
HOUR, STEP, MAILBOX = "extract(hour from x.ts at time zone :zone)::int::text", "x.step_id::text", "x.sender_account_id::text"
VARIANT, SUBSEQUENCE = "x.step_id::text || ':' || coalesce(x.variant, '')", "x.subsequence_id::text"


async def _variants(session: AsyncSession, s: Scope, replies: str, steps: list) -> list[dict]:
    """Each step that has variants, its variants side by side (FR-008): sent, delivered, replies and interested, by the
    variant of the email each reply answers. Paused variants are included and marked."""
    rows = (await session.execute(text(f"""
        select step_id, letter, paused from {_t("eo_step_variants")} where step_id = any(:ids) order by letter
    """), {"ids": [step_id for step_id, _ in steps]})).all() if steps else []  # fmt: skip
    if not rows:
        return []
    emails = await _counts(session, s, _runs(s), VARIANT, EMAILS)
    answers = await _counts(session, s, replies, VARIANT, REPLIES)
    sent, bounced, replied, interested = emails["sent"], emails["bounced"], answers["replied"], answers["interested"]
    out = []
    for step_id, order in steps:
        mine = [r for r in rows if r.step_id == step_id]
        if not mine:
            continue
        cells = []
        for r in mine:
            k = f"{step_id}:{r.letter}"
            cells.append({"letter": r.letter, "paused": r.paused, "sent": sent.get(k, 0), "delivered": sent.get(k, 0) - bounced.get(k, 0),
                          "replied": replied.get(k, 0), "interested": interested.get(k, 0)})  # fmt: skip
        out.append({"step": order, "rows": cells})
    return out


async def _subsequences(session: AsyncSession, s: Scope, replies: str) -> tuple[list[dict], list[dict]]:
    """Each subsequence's outcomes (FR-009), and its row in the step table. Runs by status are as they are now; emails
    and replies are counted in the range. Replies after start: leads who replied after their run started, the reply
    that started it excluded."""
    subs = (await session.execute(text(f"""
        select id, name, position from {_t("eo_subsequences")} where sequence_id = :seq order by position, created_at
    """), {"seq": s.sequence_id})).all()  # fmt: skip
    if not subs:
        return [], []
    runs = (await session.execute(text(f"""
        select subsequence_id::text, status, coalesce(stop_reason, ''), count(*) from {_t("eo_subsequence_runs")}
        where subsequence_id = any(:ids) group by 1, 2, 3
    """), {"ids": [x.id for x in subs]})).all()  # fmt: skip
    after = dict((await session.execute(text(f"""
        select r.subsequence_id::text, count(distinct ev.lead_id) from {_t("eo_subsequence_runs")} r
        join {_t("eo_inbound_events")} ev on ev.enrollment_id = r.enrollment_id and ev.type = 'reply' and ev.received_at > r.started_at
             and ev.id is distinct from r.trigger_event_id and ev.received_at >= :start and ev.received_at < :end
        where r.subsequence_id = any(:ids) group by 1
    """), {"ids": [x.id for x in subs], "start": s.start, "end": s.end})).all())  # fmt: skip
    emails = await _counts(session, s, _runs(s), SUBSEQUENCE, EMAILS)
    sent, bounced = emails["sent"], emails["bounced"]
    replied = await _count(session, s, replies, SUBSEQUENCE, leads=True)
    out, step_rows = [], []
    for sub in subs:
        k = str(sub.id)
        mine = [(status, reason, int(n)) for sid, status, reason, n in runs if sid == k]
        stopped: dict[str, int] = {}
        for status, reason, n in mine:
            if status == "stopped":
                stopped[reason or "other"] = stopped.get(reason or "other", 0) + n
        out.append({"id": sub.id, "name": sub.name, "started": sum(n for _, _, n in mine),
                    "active": sum(n for status, _, n in mine if status == "active"),
                    "completed": sum(n for status, _, n in mine if status == "completed"), "stopped": stopped,
                    "sent": sent.get(k, 0), "replied_after": int(after.get(k, 0))})  # fmt: skip
        step_rows.append({"kind": "subsequence", "order": sub.position, "label": sub.name, "sent": sent.get(k, 0),
                          "delivered": sent.get(k, 0) - bounced.get(k, 0), "bounced": bounced.get(k, 0), "replied": replied.get(k, 0)})  # fmt: skip
    return out, step_rows


async def _campaign(session: AsyncSession, workspace_id: UUID, campaign_id: UUID):
    return (await session.execute(text(f"""
        select id, name, status, channel, schedule, created_at from {_t("eo_sequences")} where workspace_id = :ws and id = :id
    """), {"ws": workspace_id, "id": campaign_id})).first()  # fmt: skip


async def campaign_view(session: AsyncSession, workspace_id: UUID, campaign_id: UUID, range_key: str, now: datetime) -> dict | None:
    """A campaign's analytics (US2, US3) for 7d, 30d or all; None when it isn't the workspace's. Raises ValueError for
    an unknown range."""
    row = await _campaign(session, workspace_id, campaign_id)
    if row is None:
        return None
    first, last = campaign_range(range_key, row.created_at, now)
    s = Scope.days(workspace_id, first, last, campaign_id)
    zone = campaign_zone(row.schedule)
    email = row.channel == "email"
    people = (await enrollment_counts(session, workspace_id, [campaign_id])).get(str(campaign_id), {"enrolled": 0, "queued": 0, "finished": 0})
    replies = _attributed_replies(s)

    by_tag = await _count(session, s, replies, "coalesce(x.tag, 'untagged')", leads=True)
    hours = await _count(session, s, _runs(s), HOUR, extra={"zone": zone}) if email else {}

    steps = (await session.execute(text(f"""
        select id, step_order from {_t("eo_sequence_steps")} where sequence_id = :id order by step_order
    """), {"id": campaign_id})).all()  # fmt: skip
    step_emails = await _counts(session, s, _runs(s), STEP, EMAILS)
    step_sent, step_bounced = step_emails["sent"], step_emails["bounced"]
    step_replied = await _count(session, s, replies, STEP, leads=True)
    step_rows = []
    for step_id, order in steps:
        k = str(step_id)
        sent, bounced = step_sent.get(k, 0), step_bounced.get(k, 0)
        step_rows.append({"kind": "step", "order": order, "label": f"Email {order}" if email else f"Step {order}", "sent": sent,
                          "delivered": sent - bounced, "bounced": bounced, "replied": step_replied.get(k, 0)})  # fmt: skip

    box_emails = await _counts(session, s, _runs(s), MAILBOX, EMAILS)
    box_sent, box_bounced = box_emails["sent"], box_emails["bounced"]
    box_replied = await _count(session, s, replies, MAILBOX, leads=True)
    variants = await _variants(session, s, replies, steps) if email else []
    subsequences, sub_rows = await _subsequences(session, s, replies) if email else ([], [])

    ids = [UUID(k) for k in {*box_sent, *box_replied} if k not in ("None", "")]
    boxes = (await session.execute(text(f"""
        select id, from_email, provider from {_t("eo_sender_accounts")} where workspace_id = :ws and id = any(:ids) order by from_email
    """), {"ws": workspace_id, "ids": ids})).all() if ids else []  # fmt: skip

    return {
        "campaign": {"id": row.id, "name": row.name, "status": row.status, "channel": row.channel, "timezone": zone},
        "range": {"key": range_key, "from": first.isoformat(), "to": last.isoformat()},
        "totals": await totals(session, s) | people,
        "daily": await daily(session, s, first, last),
        "reply_breakdown": {"interested": by_tag.get("interested", 0), "not_interested": by_tag.get("not_interested", 0),
                            "neutral": by_tag.get("neutral", 0), "untagged": by_tag.get("untagged", 0),
                            "out_of_office": _one(await _count(session, s, _events(s, ("auto_reply",)), leads=True))},  # fmt: skip
        "hours": [{"hour": h, "sent": hours.get(str(h), 0)} for h in range(24)],
        "steps": step_rows + sub_rows,
        "variants": variants,
        "subsequences": subsequences,
        "mailboxes": [{"id": b.id, "email": b.from_email, "provider": b.provider, "sent": box_sent.get(str(b.id), 0),
                       "bounced": box_bounced.get(str(b.id), 0), "replied": box_replied.get(str(b.id), 0)} for b in boxes],  # fmt: skip
    }


# ---------- Tags (US4) ----------

TAGS = ("interested", "not_interested", "neutral", "out_of_office", "unsubscribe")


def _tag_counts(found: dict[tuple[str, str], int]) -> list[dict]:
    out = []
    for tag in TAGS:
        person, ai = found.get((tag, "person"), 0), found.get((tag, "auto"), 0)
        out.append({"tag": tag, "person": person, "ai": ai, "total": person + ai})
    return out


async def tags(session: AsyncSession, workspace_id: UUID, days: int, now: datetime) -> dict:
    """Conversations by tag and by who set it (a person, or automatically: the AI), for conversations whose latest
    answer falls in the last `days` UTC days (FR-010). Overall, and per campaign with any; all five tags always."""
    first, last = day_range(days, now)
    s = Scope.days(workspace_id, first, last)
    rows = (await session.execute(text(f"""
        select c.sequence_id, q.name, c.tag, coalesce(c.tag_source, 'auto'), count(*)
        from {_t("eo_conversations")} c join {_t("eo_sequences")} q on q.id = c.sequence_id
        where c.workspace_id = :ws and c.tag is not null and c.last_inbound_at >= :start and c.last_inbound_at < :end
        group by 1, 2, 3, 4
    """), s.params())).all()  # fmt: skip
    overall: dict[tuple[str, str], int] = {}
    per: dict[UUID, tuple[str, dict[tuple[str, str], int]]] = {}
    for sequence_id, name, tag, source, n in rows:
        overall[(tag, source)] = overall.get((tag, source), 0) + int(n)
        found = per.setdefault(sequence_id, (name, {}))[1]
        found[(tag, source)] = found.get((tag, source), 0) + int(n)
    return {
        "range": {"days": days, "from": first.isoformat(), "to": last.isoformat()},
        "overall": _tag_counts(overall),
        "by_campaign": [{"campaign_id": cid, "campaign": name, "tags": _tag_counts(found)}
                        for cid, (name, found) in sorted(per.items(), key=lambda kv: kv[1][0].lower())],  # fmt: skip
    }


# ---------- The campaign list (US5) ----------

ALL_TIME = (datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC))


async def campaign_totals(session: AsyncSession, workspace_id: UUID, ids: list[UUID]) -> dict[UUID, dict[str, int]]:
    """All-time Sent, Replies, Bounced, Enrolled and Finished per campaign, in one batch (FR-011), with the same
    definitions as each campaign's own analytics."""
    if not ids:
        return {}
    s = Scope(workspace_id, *ALL_TIME)
    emails = await _counts(session, s, _runs(s), CAMPAIGN, EMAILS)
    sent, bounced = emails["sent"], emails["bounced"]
    replied = await _count(session, s, _events(s, ("reply",)), CAMPAIGN, leads=True)
    people = await enrollment_counts(session, workspace_id, ids)
    return {
        i: {"sent": sent.get(str(i), 0), "replied": replied.get(str(i), 0), "bounced": bounced.get(str(i), 0),
            "enrolled": people.get(str(i), {}).get("enrolled", 0), "finished": people.get(str(i), {}).get("finished", 0)}  # fmt: skip
        for i in ids
    }


# ---------- Mailbox panel (specs/006-mailbox-panel) ----------

WARMUP_MIN_RECEIVED = 10  # fewer received in 7 days: too early to judge placement (research R4)
WARMUP_MIN_INBOX = 0.8  # the warn level the warming list already shows


def warmup_status(*, received: int, inbox: int, spam: int, target_today: int, daily_target: int) -> str:
    """A warming mailbox's verdict from what warm-up records: too_early, needs_review, ramping or ready (FR-014).
    Placement is judged before the ramp, because landing in spam matters even while ramping. Received mail whose
    landing isn't known yet doesn't count against it."""
    if received < WARMUP_MIN_RECEIVED:
        return "too_early"
    landed = inbox + spam
    if landed and inbox / landed < WARMUP_MIN_INBOX:
        return "needs_review"
    if target_today < daily_target:
        return "ramping"
    return "ready"


def warmup_days_left(*, target_today: int, daily_target: int, ramp_per_day: int) -> int:
    """Days until today's warm-up target reaches the full one at the workspace's ramp (0 when reached, or no ramp)."""
    if target_today >= daily_target or ramp_per_day <= 0:
        return 0
    return -(-(daily_target - target_today) // ramp_per_day)


async def _mailbox(session: AsyncSession, workspace_id: UUID, sender_id: UUID):
    return (await session.execute(text(f"""
        select id, from_email, from_name, provider, label, pool, status, tags, last_checked_at, last_error, daily_limit,
               warmup_daily_target, warmup_started_at, warm_while_sending
        from {_t("eo_sender_accounts")} where workspace_id = :ws and id = :id
    """), {"ws": workspace_id, "id": sender_id})).first()  # fmt: skip


async def _usage(session: AsyncSession, ids: list[UUID], day: date) -> dict[UUID, int]:
    """What each mailbox counted against its daily limit on a UTC day: the engine's own count (eo_sender_usage), which
    takes campaign steps, subsequence emails and Master Inbox answers (research R3)."""
    if not ids:
        return {}
    rows = await session.execute(text(f"""
        select sender_account_id, sent from {_t("eo_sender_usage")} where sender_account_id = any(:ids) and day = :day
    """), {"ids": ids, "day": day})  # fmt: skip
    return {a: int(n) for a, n in rows.all()}


def _room(used: int, limit: int, status: str, paused: bool) -> int:
    return 0 if status != "ok" or paused else max(0, limit - used)


async def _failures(session: AsyncSession, s: Scope) -> dict:
    """Campaign and subsequence send attempts from the mailbox that failed in the range (FR-012): how many, and the last
    five with their campaign, lead and error, newest first."""
    rows = (await session.execute(text(f"""
        select r.ran_at, r.error, q.id as campaign_id, q.name as campaign_name, l.first_name, l.last_name, l.email,
               count(*) over () as total
        from {_t("eo_step_runs")} r
        left join {_t("eo_enrollments")} e on e.id = r.enrollment_id
        left join {_t("eo_sequences")} q on q.id = e.sequence_id
        left join {_t("eo_leads")} l on l.id = e.lead_id
        where r.workspace_id = :ws and r.sender_account_id = :box and r.status = 'failed' and r.ran_at >= :start and r.ran_at < :end
        order by r.ran_at desc
        limit 5
    """), s.params())).all()  # fmt: skip
    return {
        "count_30d": int(rows[0].total) if rows else 0,
        "recent": [{"at": r.ran_at, "campaign_id": r.campaign_id, "campaign_name": r.campaign_name,
                    "lead_name": " ".join(p for p in (r.first_name, r.last_name) if p) or None, "lead_email": r.email,
                    "error": r.error or "No error was recorded."} for r in rows],  # fmt: skip
    }


async def _warmup(session: AsyncSession, s: Scope, box, stats: dict, target: int, ramp_per_day: int) -> dict:
    """A warming mailbox's Warm-up tab (FR-013, FR-014): today against the ramp, the last 7 days as warm-up records
    them (warmup.stats), failures in the range, and warm-up sent and received per UTC day."""
    params = s.params()
    failures = (await session.execute(text(f"""
        select count(*) over () as total, sent_at, error from {_t("eo_warmup_messages")}
        where from_account_id = :box and status = 'failed' and sent_at >= :start and sent_at < :end
        order by sent_at desc limit 1
    """), params)).first()  # fmt: skip
    per_day = await session.execute(text(f"""
        select to_char(sent_at at time zone 'UTC', 'YYYY-MM-DD') as k,
               count(*) filter (where from_account_id = :box) as sent, count(*) filter (where to_account_id = :box) as received
        from {_t("eo_warmup_messages")}
        where (from_account_id = :box or to_account_id = :box) and status = 'sent' and sent_at >= :start and sent_at < :end
        group by 1
    """), params)  # fmt: skip
    found = {k: (int(sent), int(received)) for k, sent, received in per_day.all()}
    first, last = s.start.date(), (s.end - timedelta(days=1)).date()
    return {
        "sent_today": stats["sent_today"], "target_today": target, "daily_target": box.warmup_daily_target,
        "days_left": warmup_days_left(target_today=target, daily_target=box.warmup_daily_target, ramp_per_day=ramp_per_day),
        "received_7d": stats["received_7d"], "inbox_7d": stats["inbox_7d"], "spam_7d": stats["spam_7d"],
        "rescued_7d": stats["rescued_7d"], "replied_7d": stats["replied_7d"],
        "status": warmup_status(received=stats["received_7d"], inbox=stats["inbox_7d"], spam=stats["spam_7d"], target_today=target,
                                daily_target=box.warmup_daily_target),
        "failures_30d": int(failures.total) if failures else 0,
        "last_failure": {"at": failures.sent_at, "error": failures.error or "No error was recorded."} if failures else None,
        "daily": [{"day": d.isoformat(), "sent": found.get(d.isoformat(), (0, 0))[0], "received": found.get(d.isoformat(), (0, 0))[1]}
                  for d in days_between(first, last)],
    }  # fmt: skip


async def mailbox_view(session: AsyncSession, workspace_id: UUID, sender_id: UUID, now: datetime) -> dict | None:
    """One mailbox's panel (specs/006-mailbox-panel US1, US2, US4) over the last 30 UTC days, today included; None when
    it isn't the workspace's. Counts use the definitions above narrowed to the mailbox (research R2): emails by the
    mailbox that sent them, replies and out-of-office by the mailbox of the email they answer, unsubscribes by the
    mailbox the lead's enrollment sends from."""
    from services import own_settings, warmup

    box = await _mailbox(session, workspace_id, sender_id)
    if box is None:
        return None
    settings = await own_settings.load(session, workspace_id)
    first, last = day_range(30, now)
    s = Scope.days(workspace_id, first, last, sender_id=sender_id)
    today = last.isoformat()

    warm = None
    if box.pool == "warming":
        stats = (await warmup.stats(session, [box.id], now))[box.id]
        target = warmup.target_today(box, now, settings)
        capacity = {"pool": "warming", "day": today, "sent": stats["sent_today"], "target": target}
        warm = await _warmup(session, s, box, stats, target, settings.warmup_ramp_per_day)
    else:
        used = (await _usage(session, [box.id], last)).get(box.id, 0)
        capacity = {"pool": "sending", "day": today, "used": used, "limit": box.daily_limit,
                    "left": _room(used, box.daily_limit, box.status, settings.sending_paused), "full": used >= box.daily_limit,
                    "warmup": None}  # fmt: skip
        if box.warm_while_sending:  # specs/007-warm-while-sending: it warms too; the two counts stay apart
            stats = (await warmup.stats(session, [box.id], now))[box.id]
            target = warmup.target_today(box, now, settings)
            capacity["warmup"] = {"sent": stats["sent_today"], "target": target}
            warm = await _warmup(session, s, box, stats, target, settings.warmup_ramp_per_day)

    # One pass over the mailbox's emails: Sent and Bounced by day and campaign; one for its leads; one for its replies.
    by = f"{DAY} || '|' || coalesce({CAMPAIGN}, '')"
    emails = await _counts(session, s, _runs(s), by, EMAILS)
    sent_day: dict[str, int] = {}
    bounced_day: dict[str, int] = {}
    sent_campaign: dict[str, int] = {}
    for key, n in emails["sent"].items():
        day, campaign = key.split("|", 1)
        sent_day[day] = sent_day.get(day, 0) + n
        sent_campaign[campaign] = sent_campaign.get(campaign, 0) + n
    for key, n in emails["bounced"].items():
        day = key.split("|", 1)[0]
        bounced_day[day] = bounced_day.get(day, 0) + n
    days = [d.isoformat() for d in days_between(first, last)]
    daily_rows = [{"day": k, "sent": sent_day.get(k, 0), "bounced": bounced_day.get(k, 0)} for k in days]
    sent_by_day = [r["sent"] for r in daily_rows]

    leads = await _counts(session, s, f"""
        select x.*, (x.subsequence_id is null and st.step_order = 1) as first_email
        from ({_runs(s)}) x left join {_t("eo_sequence_steps")} st on st.id = x.step_id
    """, TOTAL, {"contacted": ("true", True), "first": ("x.first_email", True)})  # fmt: skip
    replies = await _counts(session, s, f"select * from ({_attributed_replies(s, ('reply', 'auto_reply'))}) y where y.sender_account_id = :box",
                            TOTAL, {"replied": ("x.type = 'reply'", True), "interested": ("x.type = 'reply' and x.tag = 'interested'", True),
                                    "away": ("x.type = 'auto_reply'", True)})  # fmt: skip

    campaigns = (await session.execute(text(f"""
        select q.id, q.name, q.status, coalesce(w.waiting, 0) as waiting
        from {_t("eo_sequences")} q
        left join (select sequence_id, count(*) as waiting from {_t("eo_enrollments")}
                   where sender_account_id = :box and status = 'active' and next_run_at is not null group by 1) w on w.sequence_id = q.id
        where q.workspace_id = :ws and (q.id = any(:sent_ids) or w.waiting > 0)
    """), s.params() | {"sent_ids": [UUID(k) for k in sent_campaign if k]})).all()  # fmt: skip
    campaigns = sorted(campaigns, key=lambda c: (-sent_campaign.get(str(c.id), 0), c.name))

    return {
        "mailbox": {"id": box.id, "from_email": box.from_email, "from_name": box.from_name, "provider": box.provider, "label": box.label,
                    "pool": box.pool, "status": box.status, "tags": list(box.tags or []), "last_checked_at": box.last_checked_at,
                    "last_error": box.last_error},  # fmt: skip
        "capacity": capacity,
        "activity": {"today": sent_by_day[-1], "yesterday": sent_by_day[-2], "last7": sum(sent_by_day[-7:]), "last30": sum(sent_by_day),
                     "daily": daily_rows},  # fmt: skip
        "outcomes": {"sent": sum(sent_by_day), "bounced": sum(bounced_day.values()), "contacted": _one(leads["contacted"]),
                     "first_contacts": _one(leads["first"]), "replied": _one(replies["replied"]), "interested": _one(replies["interested"]),
                     "out_of_office": _one(replies["away"]), "unsubscribed": _one(await _count(session, s, _unsubs(s), leads=True))},  # fmt: skip
        "campaigns": [{"id": c.id, "name": c.name, "status": c.status, "sent_30d": sent_campaign.get(str(c.id), 0), "waiting": int(c.waiting)}
                      for c in campaigns],  # fmt: skip
        "failures": await _failures(session, s),
        "warmup": warm,
    }


async def capacity(session: AsyncSession, workspace_id: UUID, now: datetime) -> dict:
    """The sending pool's room today (FR-006, research R3): connected mailboxes of all, what they all counted today, the
    summed limits of the connected ones and the room left under them, and under the workspace cap when it's lower."""
    from services import own_settings, warmup

    day = now.astimezone(UTC).date()
    boxes = (await session.execute(text(f"""
        select id, status, daily_limit, warm_while_sending, warmup_daily_target, warmup_started_at
        from {_t("eo_sender_accounts")} where workspace_id = :ws and pool = 'sending'
    """), {"ws": workspace_id})).all()  # fmt: skip
    used = await _usage(session, [b.id for b in boxes], day)
    settings = await own_settings.load(session, workspace_id)
    connected = [b for b in boxes if b.status == "ok"]
    sent = sum(used.values())
    left = sum(_room(used.get(b.id, 0), b.daily_limit, b.status, settings.sending_paused) for b in connected)
    if settings.workspace_daily_cap is not None:
        left = min(left, max(0, settings.workspace_daily_cap - sent))
    # The warm-up part (specs/007-warm-while-sending): connected sending mailboxes that keep warming.
    warming = [b for b in connected if b.warm_while_sending]
    warm_stats = await warmup.stats(session, [b.id for b in warming], now) if warming else {}
    return {"day": day.isoformat(), "connected": len(connected), "total": len(boxes), "sent_today": sent,
            "limit": sum(b.daily_limit for b in connected), "left": left, "cap": settings.workspace_daily_cap,
            "warmup_sent_today": sum(w["sent_today"] for w in warm_stats.values()),
            "warmup_target": sum(warmup.target_today(b, now, settings) for b in warming)}  # fmt: skip
