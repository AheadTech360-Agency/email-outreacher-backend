# Implementation Plan: Mailbox Panel (Phase 5)

**Branch**: `006-mailbox-panel` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/006-mailbox-panel/spec.md`

## Summary

The mailbox pages get CheapSequencer's per-inbox side panel (reference §3):

- **Panel**: capacity today (UTC), sending activity with a 30-day chart, 30-day campaign outcomes, failed sends with their errors, and the campaigns using the mailbox.
- **Warm-up tab** for warming mailboxes, with a derived status.
- **Capacity summary** above the sending list.
- **List badges**: a "full" mark and the warm-up status.

Technical approach:

- **Computation**: everything is computed on read, extending Phase 4's `services/analytics.py` with `mailbox_view` and `capacity`. They reuse its row sets narrowed to one mailbox, so the panel equals Analytics by construction (research R1, R2).
- **Capacity**: read from `eo_sender_usage`, the same count the engine checks (R3).
- **Warm-up**: the status is a pure function over what warm-up already records (R4).
- **API**: one endpoint per panel open (R5).
- **UI**: the existing shadcn `Sheet` and Phase 4's charts (R6).
- **Storage**: migration `0051` adds one index (R7).

## Technical Context

**Language/Version**: Python 3.14 (backend, harness); TypeScript with Next.js 16.4.3 and React 19.3 (dashboard; versions unchanged)

**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async + asyncpg, Alembic 1.20, shadcn/Radix (Sheet, Tabs), Phase 4's SVG chart components; no new packages

**Storage**: Supabase Postgres; migration `0051_eo_mailbox_panel_index` (one index on `eo_step_runs (sender_account_id, ran_at)`; no new tables or columns)

**Testing**: E2E harness (`e2e/`, GreenMail + local Supabase + stand-in AI; pytest + httpx, `@playwright/test`) with exact expected numbers; a backend unit test for the warm-up status; frontend node/tsc/eslint

**Target Platform**: Linux server (API) and the web dashboard; local development on Windows

**Project Type**: web application (existing backend and frontend folders)

**Performance Goals**: panel p95 under 1 s, and the list with summary under 2 s, at 100,000 sends and 20,000 warm-up messages per workspace (SC-002)

**Constraints**:
- Read-only over Phases 0–4 and warm-up.
- One definition per number, shared with Analytics.
- Workspace isolation on every query.
- Tracking off.
- Short harness runs: affected files while building, one full run at the end.

**Scale/Scope**:
- Backend: one migration, two service functions plus a status helper, three endpoints (two new, one with added fields).
- Dashboard: a panel component (Overview and Warm-up tabs), a capacity summary, list badges, and keyboard-reachable rows.
- Harness: five backend suites, one browser suite and a speed script.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The gates come from `CLAUDE.md` and the user's standing decisions; the constitution file is still the template.

| # | Gate | Before | After design |
|---|---|---|---|
| G1 | Python stack only | PASS | PASS |
| G2 | Next.js 16.4.3; no new packages | PASS | PASS: Sheet, Tabs and Phase 4 charts already exist |
| G3 | Only the sending dashboard changes; CheapSequencer untouched | PASS | PASS: mailboxes pages, sender router, analytics service; legacy `routers/mailboxes.py` (CheapSequencer) untouched |
| G4 | Tracking off | PASS | PASS: no opens or clicks of campaign mail; warm-up's own open/rescue records are internal to the warmer |
| G5 | No OAuth | PASS | PASS |
| G6 | Tests first, real mail server, no paid calls | PASS | PASS: failures via a wrong password at GreenMail; stand-in AI for tags |
| G7 | No secrets exposed | PASS | PASS: the panel returns no SMTP or IMAP credentials, only the existing `lastError` text |
| G8 | Smallest viable diff | PASS | PASS: no new tables; `_attributed_replies` gains an optional types argument with the old default |
| G9 | No GitHub pushes or commits unless asked | PASS | PASS |
| G10 | No invented contracts | PASS | PASS: `contracts/api.md` from FR-001…FR-017 |
| G11 | Short harness runs (user preference, 2026-11-30) | PASS | PASS: quickstart and tasks iterate on affected files |

## Project Structure

```text
specs/006-mailbox-panel/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md            # /sp.tasks

email-outreacher-backend-master/
├── migrations/versions/0051_eo_mailbox_panel_index.py  # new
├── services/analytics.py        # + mailbox_view, capacity, warmup_status; _attributed_replies(types=("reply",))
├── routers/senders.py           # + GET /senders/capacity, GET /senders/{id}/panel; SenderOut.full_today, warmup_status
└── tests/test_warmup_status.py  # new unit tests

email-outreacher-master/
├── components/config/mailbox-panel.tsx      # new: Sheet with Overview and Warm-up tabs, manager actions
├── components/config/capacity-summary.tsx   # new: summary above the sending list
├── components/config/mailbox-page.tsx       # row → panel (button, keyboard), badges, summary
└── lib/config-api.ts                        # panel and capacity types and calls

e2e/
├── backend/test_mailbox_panel.py, test_mailbox_capacity.py, test_mailbox_failures.py,
│   test_mailbox_warmup.py, test_migration_0051.py            # new
├── browser/tests/mailbox-panel.spec.ts                       # new
└── harness/perf_mailbox.py                                   # new
```

**Structure Decision**: the same placement as Phases 1–4. Per-mailbox numbers live next to the Phase 4 definitions they reuse, and the mailbox endpoints stay in the sender router.

## Key flows

1. **Open panel**: row click or Enter → `GET /senders/{id}/panel`. The backend:
   - loads the mailbox, scoped to the workspace (404 otherwise);
   - reads capacity from usage (sending) or `warmup.stats` and `target_today` (warming);
   - builds `Scope.days(ws, today−29, today)` and narrows `_runs`, `_attributed_replies` and `_events(("auto_reply",))` to the mailbox (R2), and `_unsubs` to the enrollment's mailbox;
   - lists the last 5 failed runs;
   - groups the campaigns;
   - for warming mailboxes, adds the warm-up numbers and status.
2. **List**: `GET /senders` (with `fullToday` and `warmupStatus`), plus `GET /senders/capacity` on the sending page.
3. **Manager action from the panel**: it calls the existing endpoint, as the list menu does today, then reloads the list and the panel.

## Risks

- **Mailbox attribution differs between views.** If unsubscribes and replies are attributed differently, the panel and Analytics can disagree. Mitigation: R2 rules match the campaign view's mailbox table for Sent, Bounced and Replied, and a harness test checks agreement (SC-004).
- **Row click change for managers.** Today a manager's row click opens the edit form; now it opens the panel, with Edit one click further. Mitigation: Edit is the first action in the panel header, and the row's "..." menu keeps Edit.
- **Warm-up test time.** Warm-up statuses need several test days of warming. Mitigation: seed warm-up messages directly for the status cases. One live warm tick checks the counts end to end.

## Complexity Tracking

No Constitution Check violations.
