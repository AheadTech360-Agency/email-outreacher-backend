# Implementation Plan: Sending Rules (Phase 1)

**Branch**: `002-sending-rules` | **Date**: 2026-11-25 | **Spec**: [spec.md](./spec.md)
**Input**: Feature specification from `specs/002-sending-rules/spec.md`

## Summary

Give each campaign CheapSequencer-style control and make stops hold across campaigns. Campaign rules become columns
on `eo_sequences` (stop rules, company stop, send priority, daily limit, send delay, unsubscribe link, recipient name,
mailbox selection) with server defaults that keep existing campaigns exactly as they are; per-weekday hours are an
optional `hours` key in the existing schedule JSON. The stop trigger is replaced to honour each campaign's rules;
company stop runs after a reply is recorded. A new global bounce list (`eo_bounces`) is fed by permanent refusals at
send time and 5.x.x delivery notices; unsubscribes go to Coldbrew's existing do-not-contact list (user's decision),
which gains an "Unsubscribed" reason and a source. A signed, per-enrollment one-click unsubscribe link (RFC 8058) is
served by a public page on the app's own address and forwarded server-side to a no-sign-in backend endpoint. The
scheduler picks each mailbox's next email by the campaign's priority and drops campaigns at their daily limit;
"Needs attention" is computed on read. Every scenario is tested first in the Phase 0 harness, extended with a small
SMTP gate that refuses chosen recipients. Details: [research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.14 (backend, harness), TypeScript / Next.js 16.4.3 + React 19.3 (dashboard; unchanged versions)
**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async, Alembic 1.20, smtplib/imaplib; harness-only: `aiosmtpd` (pinned) for the SMTP gate
**Storage**: Supabase Postgres; migration `0046_eo_sending_rules` (new columns on `eo_sequences`, `eo_sender_accounts`, `eo_exclusions`; new `eo_bounces`; widened checks on `eo_step_runs`, `eo_inbound_events`; replaced stop trigger)
**Testing**: E2E harness (`e2e/backend` pytest, `e2e/browser` Playwright) written before code; backend unit tests in `tests/` for pure helpers (company domain, token, schedule, capacity)
**Target Platform**: Railway (API + worker), Vercel (frontend); harness on Windows 11 + Docker Desktop
**Project Type**: web (existing backend + frontend) + existing `e2e/` harness
**Performance Goals**: one scheduler pass stays one query per mailbox for candidates (no N+1 per enrollment); unsubscribe request answers in < 1 s
**Constraints**: existing campaigns unchanged unless edited (FR-004/017/024/026/032); no tracking; no Rust/OAuth; CheapSequencer code untouched; Next.js 16.4.3; nothing pushed; outside the sending dashboard only the do-not-contact reason label changes (FR-034)
**Scale/Scope**: tens of campaigns and mailboxes per workspace, thousands of enrollments; ~35 new E2E scenarios, ~8 browser tests

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The constitution (`.specify/memory/constitution.md`) is still the unfilled template, so gates come from `CLAUDE.md`'s
default policies and the user's standing constraints (as in Phase 0).

| Gate | Pre | Post | Evidence |
|---|---|---|---|
| Smallest viable change; no unrelated refactor | ✅ | ✅ | Rules as columns with server defaults; scheduler loop changed in place; `person_keys` untouched (sending-only `address_keys`, R8) |
| No invented contracts | ✅ | ✅ | Every changed endpoint in [contracts/api.md](./contracts/api.md); email and pages in [contracts/email-and-unsubscribe.md](./contracts/email-and-unsubscribe.md) |
| No hard-coded secrets | ✅ | ✅ | Unsubscribe key from `UNSUBSCRIBE_SECRET` or derived from `API_SECRET` (R9) |
| Tests first, acceptance inline | ✅ | ✅ | FR-033; every story's E2E tests precede its code in tasks |
| Explicit error paths | ✅ | ✅ | 409 lock / no mailbox, 422 validation, 404 invalid link (same for every invalid case) |
| User constraints (Python, no OAuth, tracking off, Next 16.4.3, no push, sending dashboard only, CheapSequencer untouched) | ✅ | ✅ | Only `exclusions` reason label touches the rest of Coldbrew, as the user chose option A |
| Security | ✅ | ✅ | Unguessable HMAC tokens, constant-time compare, no lead data on the public page, scanner-safe GET, API secret still required behind the public page |

No violations. (Ratifying a constitution with `/sp.constitution` is still recommended.)

## Project Structure

### Documentation (this feature)

```text
specs/002-sending-rules/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/api.md  contracts/email-and-unsubscribe.md
├── checklists/requirements.md
└── tasks.md            # /sp.tasks
```

### Source Code

```text
email-outreacher-backend-master/
├── migrations/versions/0046_eo_sending_rules.py   # NEW (data-model §1–8)
├── models.py                       # new columns, Bounce model, widened checks
├── config.py                       # + unsubscribe_secret (optional)
├── services/own_rules.py           # NEW: FREE_MAIL_DOMAINS, company_domain, address_keys, unsubscribe token, capacity
├── services/own_mail.py            # per-day hours in clean_schedule/in_window/next_send_time; to_name; unsubscribe link
│                                   #   + headers in build_message; DSN status 5.x.x vs 4.x.x (deferred)
├── services/own_sending.py         # pick_sender by campaign mailboxes; send_due priority + campaign daily limit +
│                                   #   campaign delay + bounce-list check + permanent-refusal bounce; read_inboxes
│                                   #   company stop + list entries
├── services/own_social.py          # record_reply also runs company stop (rules default on, unchanged otherwise)
├── services/attention.py           # NEW: needs-attention items (R11)
├── crud.py                         # BounceRepo; ExclusionRepo.add_unsubscribe; REASON_LABEL + "unsubscribed"
├── routers/campaigns.py            # rules/mailboxes in/out, lock, attention endpoint, start check, new skip reasons
├── routers/senders.py              # tags PATCH, ?tag filter, /sender-tags
├── routers/bounces.py              # NEW: bounce list CRUD
├── routers/unsubscribe.py          # NEW: POST /unsubscribe/{token} (secret, no sign-in)
├── routers/exclusions.py           # source/lead/campaign in responses; reason unsubscribed
├── main.py                         # include bounces (protected) and unsubscribe (secret only)
└── tests/test_own_rules.py         # NEW unit tests for pure helpers

email-outreacher-master/
├── app/config/campaigns/[id]/page.tsx, new/page.tsx      # settings tabs, needs attention, lock banner
├── components/config/campaign-editor.tsx                 # rules, hours per day, delay, limit, capacity, mailboxes
├── components/config/campaign-rules.tsx                  # NEW: the settings sections
├── components/config/attention-list.tsx                  # NEW
├── components/config/mailbox-page.tsx, sender-sheet.tsx  # tags
├── app/config/lists/page.tsx + components/config/lists.tsx # NEW: Bounce list + Blacklist tabs
├── components/config/shell.tsx                           # nav: "Lists"
├── lib/config-api.ts                                     # new calls and types
├── app/unsubscribe/[token]/page.tsx                      # NEW public page
├── app/unsubscribe/[token]/one-click/route.ts            # NEW public POST handler
├── components/auth-gate.tsx                              # "/unsubscribe" public
└── components/settings/exclusions-settings.tsx           # label for "Unsubscribed" (FR-034)

e2e/
├── harness/smtp_gate.py            # NEW: aiosmtpd SMTPS gate on 3466 (550 @bounce.test, 451 @later.test, else relay)
├── harness/{services,settings,safety,fixtures}.py  # start/stop gate, port, new fixtures/leads, DSN status option
├── requirements-e2e.txt            # + aiosmtpd==<pinned>
├── backend/test_stop_rules.py  test_lists.py  test_unsubscribe.py  test_priority.py
├── backend/test_campaign_limits.py  test_mailbox_tags.py  test_attention_and_lock.py  test_recipient_name.py
└── browser/tests/campaign-rules.spec.ts  lists.spec.ts  unsubscribe.spec.ts  tags.spec.ts  attention.spec.ts
```

**Structure Decision**: Extend the existing own-sending modules in place, put the new pure rules in one module
(`services/own_rules.py`) that can be unit-tested, and add new routers only for the two new resources (bounce list,
unsubscribe). Dashboard work stays under `app/config` + `components/config`, except the public unsubscribe page and the
one-line label on Coldbrew's Settings page.

## Order of work (feeds /sp.tasks)

1. Harness: SMTP gate + fixtures + migration applied in harness (foundation for every story's tests).
2. Migration 0046 + models + `own_rules` helpers with unit tests.
3. Stories in priority order, each: E2E tests (red) → backend → dashboard → browser test (green):
   US1 stop rules → US2 lists → US3 unsubscribe → US4 priority → US5 limits/hours/delay → US6 tags → US7 attention/lock → US8 recipient name.
4. Regression: Phase 0 suite, backend `pytest`, frontend tests, 3 consecutive full harness runs.

## Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Replacing the stop trigger changes behaviour for existing campaigns | Leads not stopped | Server defaults all `true`; a migration test asserts existing rows read stop_on_* = true; Phase 0 inbound tests must still pass unchanged |
| Scheduler change double-sends or starves a campaign | Reputation / missed sends | Keep one-per-mailbox-per-pass and `SKIP LOCKED`; E2E tests for "never twice", priority, and per-campaign limit across two campaigns on one mailbox |
| Unsubscribe link abused (guessing, scanners) | Wrong people unsubscribed | HMAC token, constant-time check, POST-only effect, same 404 for every invalid case |
| `aiosmtpd` implicit TLS with Python's strict client context | Bounce-at-send tests blocked | Spike first in tasks; fallback STARTTLS on the gate |
| Shared do-not-contact list now grows from unsubscribes | Main Coldbrew skips those people when finding leads | Intended (user chose A); entries show reason "Unsubscribed" and source on both pages; removable by managers |

## Follow-ups

- Phase 2 (Master Inbox + reply tags) will add "Interested / Not interested" and can reuse the attention list.
- Consider an ADR for the stop-rule model (trigger per campaign + Python company stop) and the public unsubscribe path.

📋 Architectural decision detected: public one-click unsubscribe served by the frontend's public page and forwarded
server-side to a no-sign-in, secret-guarded backend endpoint with HMAC per-enrollment tokens; and stop rules moved into
a per-campaign trigger plus application-level company stop. Document reasoning and tradeoffs? Run
`/sp.adr sending-rules-unsubscribe-and-stops`

## Complexity Tracking

No constitution violations to justify.
