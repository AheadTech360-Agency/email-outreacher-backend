# Research: Sending Rules (Phase 1)

**Feature**: `002-sending-rules` · **Date**: 2026-11-25 · **Spec**: [spec.md](./spec.md)

Facts were checked in this repo on 2026-11-25 (file:line). "Verify in tasks" marks external behaviour to confirm
while building, each with a fallback.

---

## R1. Where the campaign rules live: columns on `eo_sequences`

- **Decision**: New columns on `eo_sequences` (one migration, `0046`): `stop_on_reply`, `stop_on_bounce`,
  `stop_on_unsubscribe` (default true), `stop_company` (server default **false** so existing campaigns keep today's
  behaviour; the API's create default is true), `send_priority` (`followups` | `new_first`, default `followups`),
  `daily_limit` (null = none), `min_gap_minutes` / `max_gap_minutes` (null = workspace setting), `unsubscribe_link`
  (`off` | `all` | `first`, server default `off`; API create default `all`), `unsubscribe_text` (default
  `Unsubscribe`), `include_recipient_name` (default false), `sender_tags text[]` and `sender_ids uuid[]` (default empty
  = every connected sending mailbox).
- **Rationale**: Every rule is read by the scheduler for the campaign being sent; columns keep each one typed,
  checkable by constraints, and cheap to read in the existing `select(Enrollment, Sequence)` join
  (`services/own_sending.py:324-329`). Server defaults make FR-004/017/024/026/032 hold for existing rows with no
  data migration.
- **Alternatives**: a JSON `rules` column (no constraints, easy to drift); a separate `eo_campaign_rules` table (an
  extra join on the hottest query for no gain).
- New migrations use `models.TABLE_SCHEMA` / `OUTREACH_SCHEMA` (convention since 0042, e.g.
  `migrations/versions/0045_eo_users_permissions.py:16`), so the same migration runs on the shared database
  (`outreach`) and Coldbrew's own (`public`).

## R2. Per-weekday hours, without converting existing campaigns

- **Facts**: A schedule today is `{timezone, start, end, days}` (`services/own_mail.py:112-156`), stored in
  `eo_sequences.schedule` JSON; `in_window` and `next_send_time` read it.
- **Decision**: Add an optional `hours` key: `{"1": {"start": "08:00", "end": "12:00"}, …}` for each day that's on
  (1 = Monday … 7 = Sunday). `clean_schedule` turns an old-shape schedule into this shape on read (same window on each of
  `days`), so existing campaigns behave identically without touching their rows (FR-024). `in_window` /
  `next_send_time` use the day's own window. Days are local to the campaign's timezone (DST handled by `zoneinfo`).
- **Alternatives**: rewrite every row in the migration (risky, no benefit); a separate hours table (overkill).

## R3. Send priority and campaign daily limit in the scheduler

- **Facts**: Per mailbox, each pass sends at most one email: the earliest-due active enrollment
  (`own_sending.py:324-329`); gap and limits are checked before choosing it (`:306-323`).
- **Decision**: For each mailbox, select its due candidates (active, campaign active, `next_run_at <= now`), drop those
  whose campaign has reached its `daily_limit` today (count of `eo_step_runs` `sent` for the campaign since 00:00 UTC),
  then order by `(rank, next_run_at)` where `rank = 0` when the candidate matches its campaign's priority (a follow-up,
  `next_step_order > 1`, under `followups`; a first email under `new_first`) else 1. Take the first; then apply the
  gap using **that campaign's** delay (falling back to the workspace's). Still one email per mailbox per pass, still
  `FOR UPDATE SKIP LOCKED` (no double sends).
- **Rationale**: Smallest change to the existing loop; priority only matters when something has to wait (FR-019,
  US4 sc.3).
- Waiting emails keep their `next_run_at`, so "how long it's been due" breaks ties fairly on the next day (US4 sc.4).

## R4. Stop rules and company stop

- **Facts**: The trigger `eo_stop_enrollments_on_inbound` stops every active/paused enrollment of the lead in every
  sequence on a reply, bounce or unsubscribe (`migrations/versions/0036_eo_own_sending.py:186-200`). LinkedIn/Instagram
  replies use the same table (`services/own_social.py:242`).
- **Decision**:
  - Replace the trigger function (migration 0046) so it stops an enrollment only if its **own** campaign's rule for
    that event type is on (`join eo_sequences`). Social campaigns get the same columns with defaults on, so their
    behaviour doesn't change.
  - Company stop runs in Python right after a reply is recorded (in `read_inboxes` and `own_social.record_reply`):
    for each campaign of the replier whose `stop_company` is on, stop that campaign's other active/paused enrollments
    whose company domain matches, with `stop_reason = 'company_replied'`. Company domain (R5) needs the free-mail list,
    which is clearer in Python than SQL.
  - Whatever the stop rules, a bounce puts the address on the bounce list (R6) and an unsubscribe on the
    do-not-contact list (R7), and both are checked before every send, so FR-008/US1 sc.4–5 hold even with a rule off.
- **Alternatives**: all in SQL (free-mail list in SQL is awkward to maintain); all in Python (would lose the
  same-transaction guarantee the trigger gives for the lead's own enrollments).

## R5. Company domain

- **Decision**: `company_domain(lead) = registrable domain of lead.domain or lead.website, else of the email address`,
  unless it's on `FREE_MAIL_DOMAINS` (a constant list in `services/own_rules.py`: gmail.com, googlemail.com,
  outlook.com, hotmail.com, live.com, msn.com, yahoo.com, ymail.com, icloud.com, me.com, aol.com, proton.me,
  protonmail.com, gmx.com, mail.com, zoho.com, yandex.com, qq.com, 163.com …, plus country variants like
  `yahoo.co.uk`, `hotmail.fr`). "Registrable" = last two labels, or three when the second-to-last is a known second-level
  suffix (`co.uk`, `com.au`, `co.in`, `com.pk` …). No new dependency (a full public-suffix list is overkill here).
- **Alternatives**: `tldextract` (network download of the suffix list by default; another dependency).

## R6. Bounce list, and bounces at send time

- **Facts**: A send failure today is any exception → `failed`, retried after an hour, stopped after 3
  (`own_sending.py:401-415`). DSNs are always classified `bounce` (`own_mail.py:263-265`), whatever their status.
- **Decision**:
  - New table `eo_bounces` (global, like the do-not-contact list: a dead address is dead for every workspace):
    `key_type` (`email` | `domain`), `key_value`, `source` (`send_refused` | `delivery_notice` | `manual`),
    `sequence_id`, `lead_id`, `detail` (the server's answer), `added_by`, `created_at`; unique on `(key_type, key_value)`.
  - At send time, `smtplib.SMTPRecipientsRefused` with a 5xx code for the recipient, or `SMTPDataError`/`SMTPResponseException`
    with 5xx after RCPT, is a **permanent** bounce: step run status `bounced` (new value), an `eo_inbound_events` row of
    type `bounce` with a synthetic Message-ID (so the trigger applies the campaign's stop rule, R4), and a bounce-list
    entry. A 4xx is a temporary failure: today's retry path, unchanged. Authentication and connection errors stay
    failures (they're the mailbox's problem, not the address's).
  - DSNs: read the `Status:` of the `message/delivery-status` part; `5.x.x` → `bounce` + bounce-list entry (source
    `delivery_notice`); `4.x.x` → new inbound type `deferred` (recorded, stops nothing, not listed). A DSN with no
    status stays a bounce (today's behaviour).
  - Before enrolling and before each send, the address is checked against the bounce list (email and its domains, R8).
- **Alternatives**: reuse `eo_exclusions` for bounces (mixes "don't contact" with "can't deliver"; the user chose the
  do-not-contact list for unsubscribes only).

## R7. Blacklist = Coldbrew's do-not-contact list (`eo_exclusions`)

- **Facts**: One list for every workspace, keys `domain|email|phone|place_id|name_location`, reasons
  `current_client|past_client|do_not_contact|competitor|other` (`models.py:144-145`), managed at `/api/v1/exclusions`
  (Management/admin write, everyone reads) and on Coldbrew's Settings page
  (`components/settings/exclusions-settings.tsx`); checked before every send (`own_sending.py:343`).
- **Decision** (user, 2026-11-25: option A): migration 0046 adds reason `unsubscribed` and nullable columns `source`
  (`unsubscribe_link` | `reply_classification` | `manual`), `lead_id`, `sequence_id`. Unsubscribes insert
  `(email, address)` with reason `unsubscribed`; an existing entry for the address is left as is (never downgraded).
  The sending dashboard's Blacklist page uses the existing `/exclusions` endpoints (plus `source`/campaign/lead in the
  response). Coldbrew's Settings page gets the label for the new reason (one line in `REASON_LABEL` in `crud.py` and
  the frontend label map): the only change outside the sending dashboard (FR-034).

## R8. Matching domains and subdomains for sending

- **Facts**: `ExclusionRepo.matcher` matches exact keys; `person_keys` gives `(email, x)`, `(domain, email-domain)`,
  `(domain, company-domain)` (`crud.py:561-568,619-626`). So `competitor.com` doesn't block `a@eu.competitor.com`.
- **Decision**: A sending-only helper `address_keys(email, domain)` in `services/own_rules.py` adds every parent
  domain (`eu.competitor.com` → `competitor.com`), used by enrollment and the pre-send check for both lists (FR-011).
  `person_keys` (used by the rest of Coldbrew) is unchanged.

## R9. One-click unsubscribe

- **Decision**:
  - **Token**: `base64url(enrollment_id) + "." + base64url(HMAC-SHA256(key, enrollment_id))[:22]`; key =
    `UNSUBSCRIBE_SECRET` if set, else derived from `API_SECRET` (`HMAC(API_SECRET, "coldbrew-unsubscribe")`), so no new
    required setting. Verification is constant-time; an invalid token reveals nothing (FR-013, FR-015).
  - **URLs** on Coldbrew's public address (`APP_URL`, else the first `AUTHORIZED_URLS`, `config.py:85-88`):
    body link `…/unsubscribe/<token>`, header `List-Unsubscribe: <…/unsubscribe/<token>/one-click>, <mailto:…>` and
    `List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058). The mailto stays (FR-017).
  - **Frontend**: a public page `app/unsubscribe/[token]/page.tsx` (GET shows "Unsubscribe" button; link scanners only
    GET) and a route handler `app/unsubscribe/[token]/one-click/route.ts` (POST, used by the button and by mail
    providers). `/unsubscribe` is added to `AuthGate`'s public paths (`components/auth-gate.tsx:14`). The route handler
    calls the backend through the same server-side forwarding the app uses (`app/api/v1/[...path]/route.ts`), so the
    API secret stays on the server.
  - **Backend**: `POST /api/v1/unsubscribe/{token}`: behind `require_api_secret` but **not** sign-in (like webhooks are
    outside sign-in), idempotent: inserts an `eo_inbound_events` row of type `unsubscribe` (once per enrollment, unique
    synthetic Message-ID), which the trigger applies (R4), and adds the do-not-contact entry (R7).
  - **Body**: when on for the email being sent (`all`, or `first` and step 1), append `\n\n<text>: <url>` after the
    signature; computed at send time, so settings apply to emails not yet sent and old links keep working (FR-016).
- **Alternatives**: unsubscribe on the backend's own public domain (the API isn't public by design: everything goes
  through the frontend's server); a JWT (longer links, same security).

## R10. Mailbox tags and campaign mailbox selection

- **Decision**: `eo_sender_accounts.tags text[]` (lower-cased, trimmed, max 10 per mailbox, 32 chars each); campaign
  `sender_tags` + `sender_ids` (R1). The campaign's mailboxes = connected sending mailboxes in the workspace where
  `tags && sender_tags` or `id = any(sender_ids)`; both empty = all (today). `pick_sender` (`own_sending.py:102-112`)
  takes the campaign and filters by that set; the scheduler is unchanged for already-assigned leads (a thread never
  switches mailbox, FR-027). `PATCH /senders/{id}/tags`; tags show and filter on the Sending accounts page.

## R11. "Needs attention"

- **Decision**: Computed on read, no new table: `GET /campaigns/{id}/attention` returns items of kinds
  `failed_send` (latest `failed`/`bounced` step run per enrollment that hasn't moved on since, last 14 days),
  `mailbox_disconnected` (campaign mailboxes with status `failed`), `missing_variable` (paused enrollments whose latest
  skipped step run says a variable is empty), `overdue` (active enrollments with `next_run_at < now - 24h`, with the
  likely reason: daily limit reached / window closed / mailbox disconnected / no capacity). The campaign list gets an
  `attentionCount`. Items vanish when their cause is gone because they're recomputed (FR-030).
- **Alternatives**: an `eo_attention` table written by the scheduler (has to be cleared too; easy to go stale).

## R12. Editing lock

- **Facts**: `PUT /campaigns/{id}` edits anything at any status today; only removing an already-sent step is refused
  (`routers/campaigns.py:357-385`).
- **Decision**: While `status = 'active'`, `PUT` refuses (409, "Pause it to edit steps, settings or mailboxes") any
  change except `name`. Enrolling is a different endpoint and stays allowed. The editor shows the fields disabled with
  that sentence and a Pause button (FR-031).

## R13. Recipient name

- **Decision**: `Outgoing.to_name`; `build_message` uses `formataddr((to_name, to_email))` when set (`own_mail.py:85-103`).
  Name = `first last`, trimmed; empty → bare address.

## R14. Harness additions (tests first, FR-033)

- **Refusing recipients at send time**: GreenMail accepts every recipient (Phase 0 spike T006), so the harness adds a
  small **SMTP gate**: an `aiosmtpd` server (harness-only dependency, pinned) listening with the harness's TLS
  certificate on `127.0.0.1:3466` (SMTPS) with AUTH, which answers `550 5.1.1` for recipients at `@bounce.test`, `451
  4.2.0` for `@later.test`, and relays everything else unchanged to GreenMail's local SMTP (3025). Mailboxes that a
  bounce test uses point at 3466 instead of 3465. Started/stopped by `up`/`down`; its port joins the safety gate's local
  checks. **Verify in tasks** that `aiosmtpd`'s implicit-TLS mode works with Python's strict client context; fallback:
  STARTTLS on the gate with the mailbox set to `starttls`.
- **Unsubscribe in the harness**: `APP_URL=http://localhost:3100` (already set), so links point at the harness dashboard;
  the backend suite calls the one-click URL over HTTP, the browser suite clicks the page's button.
- **Fixtures**: `fixtures.bounce_for(..., status="5.1.1" | "4.2.0")`; three leads at one company domain
  (`acme.test`); two leads at a free-mail domain for the "a public domain isn't a company" case. Free-mail detection
  needs a real free-mail domain, so those two use `@gmail.com` addresses; the harness's mailboxes only ever send to
  GreenMail (127.0.0.1), which accepts every address and never relays, so nothing reaches Gmail.
- **Safety**: the gate never relays anywhere but 127.0.0.1:3025; real free-mail addresses in fixtures are only ever
  delivered to GreenMail (it accepts every address and never relays; Phase 0 SC-005 checks still apply).

---

## Spike result (T003, 2026-11-25): ✅ SMTP gate works

- `aiosmtpd 1.4.6` runs on Python 3.14.0. Implicit TLS (`Controller(ssl_context=…)`) with the harness's `localhost` /
  `127.0.0.1` certificate; Python's strict default client context (`VERIFY_X509_STRICT` on, `SSL_CERT_FILE` = harness
  bundle) connects to `127.0.0.1:3466` and logs in; a wrong password gets `535`.
- `send_message` to `nobody@bounce.test` raises `SMTPRecipientsRefused {'nobody@bounce.test': 550}`, to
  `slow@later.test` `{…: 451}`; a normal recipient is relayed to GreenMail (127.0.0.1:3025) and arrives in its mailbox.
- `auth_require_tls=False` is needed because aiosmtpd only counts STARTTLS as TLS; its warning is silenced in
  `smtp_gate.py` with that reason. No fallback needed.

---

## Measured (2026-11-26, this machine)

| Check | Result |
|---|---|
| T057 full harness suite, 3 runs in a row | **3/3 identical**: backend 92 passed / 0 failed / 0 skipped (8m39s–9m47s), browser 13 passed / 0 failed (1m53s–2m14s) |
| Phase 0 suite inside it | all 42 Phase 0 backend + 4 browser tests still pass |
| T058 backend unit tests | 843 passed (804 before + 33 `own_rules` + 6 allowlist from Phase 0 already counted); the same 3 live-DB-only failures as the baseline |
| T058 frontend | 23/23 node tests; `tsc --noEmit` and `eslint` clean on every changed path |
| T059 migrations down to 0045 and back to 0047 with data | leads, emails, users, do-not-contact entries intact; versions 0045 → 0047. On downgrade, "unsubscribed" entries become "do_not_contact" (the old check allows nothing else) and the bounce list table is dropped |
| T060 out-of-scope files | CheapSequencer files unchanged (mtime 2026-11-14); outside `app/config` only the planned `auth-gate.tsx`, `exclusions-settings.tsx`, `lib/api.ts` (type) and the shared `/exclusions` endpoint's extra fields |

### Notes found while building

- **Phase 0's 5-minute backend target** (001 SC-002) no longer holds: the suite grew from 42 to 92 tests. Phase 1 set no
  runtime target; splitting `test` into parallel suites is a candidate follow-up.
- **New-campaign defaults changed two Phase 0 assumptions**, as specified (FR-004, FR-017): company stop is on (so the
  seed's leads now each have their own company domain, as real leads do), and the unsubscribe header now also carries the
  one-click URL (the Phase 0 assertion checks the mailto is still there).
- **Step runs are stamped with the pass's `now`** (was: the database's clock). Same in production; in the harness it lets
  the per-campaign daily limit and send delay follow the test clock.
- **Only a 5xx answer to RCPT is a bounce at send time.** A 5xx after DATA (content/policy) stays a failure: it says
  nothing about the address.
- **US8 was built ahead of its tests**: `Outgoing.to_name` landed with US3's `build_message` change; its tests passed on
  first run.
