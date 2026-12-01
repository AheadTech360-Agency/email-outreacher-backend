# Implementation Plan: Warm While Sending (Phase 6)

**Branch**: `007-warm-while-sending` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/007-warm-while-sending/spec.md`

## Summary

A sending mailbox can keep warming while it sends. The switch is off by default (user decision).

- **Rule**: one participation rule (research R1) replaces the four `pool == "warming"` checks in the warmer, the list
  and the panel.
- **Counts**: campaign and warm-up counts stay in their own tables, so they never mix (R2).
- **Ramp**: kept across pool moves (R3).
- **API**: the switch has a manager-only toggle endpoint, and it is part of the form (R4).
- **UI**: the panel shows Warm-up, Campaigns and Total, plus the Warm-up tab. The list shows "Warming too", and the
  capacity summary gains a warm-up part (R6).
- **Storage**: migration 0052 adds one column, off for everyone (R7).

## Technical Context

**Language/Version**: Python 3.14 (backend, harness); TypeScript with Next.js 16.4.3 and React 19.3 (dashboard; versions unchanged)

**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async + asyncpg, Alembic 1.20, shadcn/Radix (Switch, Sheet); no new packages

**Storage**: Supabase Postgres; migration `0052_eo_warm_while_sending` (one boolean column on `eo_sender_accounts`, default false)

**Testing**: E2E harness (GreenMail, local Supabase, test clock; pytest + httpx, Playwright) with exact counts; backend unit test for the participation rule; frontend node/tsc/eslint

**Target Platform**: Linux server (API, Celery worker) and the web dashboard; local development on Windows

**Project Type**: web application (existing backend and frontend folders)

**Performance Goals**: no new heavy queries. The panel and list stay within Phase 5's budgets (panel p95 < 1 s, list < 2 s).

**Constraints**:
- Off by default.
- Switched-off behaviour is identical to Phase 5.
- Warm-up mail is never a reply.
- Tracking stays off for campaign mail.
- Short harness runs.

**Scale/Scope**:
- Backend: one migration, a helper in `warmup.py`, small changes in `warm_send`, `warm_engage`, the senders router and the analytics panel/capacity.
- Frontend: the switch in the form and panel, the badge, the capacity lines and the summary part.
- Harness: two backend files and one browser file.

## Constitution Check

The gates come from `CLAUDE.md` and the user's standing decisions; the constitution file is still the template.

| # | Gate | Before | After design |
|---|---|---|---|
| G1 | Python stack only | PASS | PASS |
| G2 | Next.js 16.4.3; no new packages | PASS | PASS: shadcn Switch exists |
| G3 | Only the sending dashboard changes; CheapSequencer untouched | PASS | PASS: warmer, senders router, analytics, config components |
| G4 | Tracking off (campaign mail) | PASS | PASS: warm-up opens are the warmer's own, as today |
| G5 | No OAuth | PASS | PASS |
| G6 | Tests first, real mail server, no paid calls | PASS | PASS |
| G7 | No secrets exposed | PASS | PASS |
| G8 | Smallest viable diff | PASS | PASS: one column, one rule helper |
| G9 | No pushes or commits unless asked | PASS | PASS |
| G10 | No invented contracts | PASS | PASS: `contracts/api.md` |
| G11 | Off by default (user decision) | PASS | PASS: column default false, tested |
| G12 | Short harness runs | PASS | PASS |

## Project Structure

```text
specs/007-warm-while-sending/  spec, plan, research, data-model, quickstart, contracts/api.md, tasks.md

email-outreacher-backend-master/
├── migrations/versions/0052_eo_warm_while_sending.py   # new
├── models.py                    # SenderAccount.warm_while_sending
├── services/warmup.py           # takes_part / TAKES_PART; used by warm_send and warm_engage
├── services/analytics.py        # mailbox_view and capacity: warm-up for switched-on sending mailboxes
├── routers/senders.py           # SenderIn/SenderOut field, PATCH /warm-while-sending, pool move keeps the ramp
└── tests/test_warm_participation.py                    # new unit tests

email-outreacher-master/
├── components/config/sender-sheet.tsx       # the switch in the form (sending pool)
├── components/config/mailbox-panel.tsx      # toggle (managers), read-only state, three capacity lines, Warm-up tab
├── components/config/mailbox-page.tsx       # "Warming too" badge + status on sending rows
├── components/config/capacity-summary.tsx   # warm-up part
└── lib/config-api.ts                        # fields and the toggle call

e2e/
├── backend/test_migration_0052.py, test_warm_while_sending.py   # new
└── browser/tests/warm-while-sending.spec.ts                      # new
```

## Key flows

1. **Toggle on**: PATCH → `warm_while_sending = true`, and `warmup_started_at` is set if empty. The next `warm_send`
   tick includes the mailbox as a sender and a partner.
2. **Warm tick**: `warm_send` selects `TAKES_PART`. For each mailbox, it uses its own target, gap and the workspace
   cap, as today. `warm_engage` does the same.
3. **Send tick**: unchanged. `send_due` uses `eo_sender_usage` and the campaign limit only.

## Risks

- **Warm-up mail read as a reply in a sending mailbox.** Mitigation: the reader already filters markers. A harness
  scenario reads a switched-on mailbox's inbox after warm-up and asserts zero inbound events (SC-003).
- **The engage pass and the campaign reader touching the same INBOX.** Engage marks warm-up mail seen and moves it out
  of spam. The campaign reader uses PEEK and skips marked mail. The harness covers a day with both.
- **Partner randomness in tests.** Mitigation: partner targets of 6 make missing the switched-on mailbox under 0.1%
  likely. Assertions count totals, not who got which.

## Complexity Tracking

No Constitution Check violations.
