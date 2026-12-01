# Implementation Plan: Sending Analytics (Phase 4)

**Branch**: `005-sending-analytics` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/005-sending-analytics/spec.md`

## Summary

The sending dashboard gets CheapSequencer-style analytics:

- a workspace dashboard (7/14/30 days: summary, replies per day, campaigns table);
- per-campaign analytics (tiles, daily outcomes, reply breakdown, hours in the campaign's time zone, steps, variants, subsequences, mailboxes);
- a Tags view linking to the filtered Master Inbox;
- richer campaign list columns.

Technical approach:

- **Computation**: everything is computed on read with SQL aggregates in a new `services/analytics.py`, using one written definition per number (research R2).
- **Reply attribution**: a reply belongs to the email it answers (`in_reply_to`), else the last email sent before it.
- **Storage**: nothing new. Migration `0050` adds three indexes.
- **Charts**: small SVG components with table fallbacks, no new package.

## Technical Context

**Language/Version**: Python 3.14 (backend, harness); TypeScript with Next.js 16.4.3 and React 19.3 (dashboard; versions unchanged)

**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async + asyncpg, Alembic 1.20, shadcn/Radix; no new packages (charts are hand-built SVG)

**Storage**: Supabase Postgres; migration `0050_eo_analytics_indexes` (three indexes on `eo_step_runs`, `eo_inbound_events`, `eo_exclusions`; no new tables or columns)

**Testing**: E2E harness (`e2e/`, GreenMail + local Supabase + stand-in AI; pytest + httpx, `@playwright/test`) with exact expected numbers; backend unit tests for the date and range helpers; frontend node/tsc/eslint

**Target Platform**: Linux server (API) and the web dashboard; local development on Windows

**Project Type**: web application (existing backend and frontend folders)

**Performance Goals**: dashboard and campaign analytics under 2 s at 100,000 sent emails per workspace (SC-002); tags under 1 s

**Constraints**: read-only over Phase 1–3 data; one definition per number shared by every view; no tracking metrics; workspace isolation on every query

**Scale/Scope**:
- Backend: one migration, one service (`analytics`), one router (`analytics`), and a small campaign-list addition.
- Dashboard: one page (Analytics: Dashboard and Tags tabs), a campaign Analytics tab, about 4 chart components, campaign list columns, and the Master Inbox reading filters from the URL.
- Harness: about 4 backend suites, 1 browser suite and a speed script.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The gates come from `CLAUDE.md` and the user's standing decisions; the constitution file is still the template.

| # | Gate | Before | After design |
|---|---|---|---|
| G1 | Python stack only | PASS | PASS |
| G2 | Next.js 16.4.3; no new packages | PASS | PASS: SVG charts, no chart library |
| G3 | Only the sending dashboard changes; CheapSequencer untouched | PASS | PASS: the one outside touch is the Master Inbox (sending dashboard) reading URL filters |
| G4 | Tracking off | PASS | PASS: no opens or clicks anywhere |
| G5 | No OAuth | PASS | PASS |
| G6 | Tests first, real mail server, no paid calls | PASS | PASS: exact-number scenarios in the harness |
| G7 | No secrets exposed | PASS | PASS |
| G8 | Smallest viable diff | PASS | PASS: no new tables; existing `stats` untouched |
| G9 | No GitHub pushes or commits unless asked | PASS | PASS |
| G10 | No invented contracts | PASS | PASS: `contracts/api.md` from FR-001…FR-014 |

## Project Structure

```text
specs/005-sending-analytics/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md            # /sp.tasks

email-outreacher-backend-master/
├── migrations/versions/0050_eo_analytics_indexes.py   # new
├── services/analytics.py        # new: ranges, totals, daily, hours, steps (with attribution), variants, subsequences, mailboxes, tags, campaign_totals
├── routers/analytics.py         # new: /analytics/overview, /analytics/campaigns/{id}, /analytics/tags
├── routers/campaigns.py         # CampaignOut.analytics + createdBy (batch from analytics.campaign_totals)
├── main.py                      # include the analytics router
└── tests/test_analytics_ranges.py                      # new unit tests: day lists, ranges, time zones

email-outreacher-master/
├── app/config/analytics/page.tsx                       # new: Dashboard and Tags tabs, range picker
├── components/config/analytics/{stat-tile,bar-chart,hour-chart,campaign-analytics,tags-view}.tsx   # new
├── app/config/campaigns/[id]/page.tsx                  # Analytics tab
├── app/config/campaigns/page.tsx                       # list columns
├── app/config/inbox/page.tsx, components/config/inbox/inbox-list.tsx   # starting filters from the URL
├── components/config/shell.tsx                         # NAV: Analytics
└── lib/config-api.ts                                   # analytics types and calls

e2e/
├── backend/test_analytics_overview.py, test_analytics_campaign.py, test_analytics_variants.py,
│   test_analytics_tags.py, test_migration_0050.py      # new
├── browser/tests/analytics.spec.ts                     # new
└── harness/perf_analytics.py                           # new
```

**Structure Decision**: the same placement as Phases 1–3. One service holds every definition, so each view reads the same numbers, and there is one router per resource.

## Key flows

1. **Overview**: range → `analytics.overview(session, ws, days)` → totals, daily and the campaign rows, each one aggregate query per measure, filtered by `workspace_id` and the time range.
2. **Campaign**: range → totals plus enrolled, queued and finished; daily; reply breakdown; hours (campaign zone); steps with the attribution `LATERAL`; variants; subsequences; mailboxes.
3. **Tags**: conversations by tag and source, where `last_inbound_at` falls in the range, overall and per campaign. The links go to `/config/inbox?view=all&tag=…&campaignId=…`.

## Risks

- **Slow attribution at volume.** The `LATERAL` per reply runs over replies only, which are about 100× fewer than sends. Measured at 100k sends; fallback is an index on `eo_step_runs (enrollment_id, ran_at)`.
- **Two numbers for the same thing.** The list's old lead-based `stats` and the new `analytics` could disagree. The list shows only `analytics`, and a test checks the list against the campaign view.
- **UTC days versus the team's day.** This is a documented assumption from the reference. The hour chart is in the campaign's zone.

## Complexity Tracking

No Constitution Check violations.
