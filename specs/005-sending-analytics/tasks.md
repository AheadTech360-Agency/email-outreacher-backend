---
description: "Task list for Sending Analytics (Phase 4)"
---

# Tasks: Sending Analytics (Phase 4)

**Input**: Design documents from `specs/005-sending-analytics/`

**Prerequisites**:
- [plan.md](./plan.md)
- [spec.md](./spec.md)
- [research.md](./research.md)
- [data-model.md](./data-model.md)
- [contracts/api.md](./contracts/api.md)
- [quickstart.md](./quickstart.md)

**Tests**: required by the spec (FR-014). Each story's E2E tests come first, use a controlled setup, assert **exact** numbers, and must be seen failing before the code. The range and day helpers get backend unit tests first.

**Organization**: by user story (spec.md US1–US5). Every story depends on the Foundational phase.
- US2–US5 share US1's totals helpers (T008). Do US1 first, then the others in any order.
- US3 extends US2's campaign view (same files).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: different files, no dependency on an unfinished task
- Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`

## Ground rules for every task

- **Tests first**: run the story's new tests, see them fail, then write the code.
- **Read only**: analytics only reads what Phases 1–3 record. No change to sending, the Master Inbox's data, or anything outside the sending dashboard. The one UI touch outside the analytics files is the Master Inbox reading its starting filters from the URL (T027).
- **One definition per number** (research R2), in `BE/services/analytics.py`. Views never recount in their own way.
- **No new packages**: charts are SVG, each with an `sr-only` table of its numbers. Next.js stays 16.4.3.
- **CheapSequencer stays untouched**: its files and Coldbrew's pages outside `app/config` aren't edited.
- **Write files with the Write/Edit tools**, not heredocs containing escapes.
- **Restart after changes**: `e2e\harness.cmd restart api` after backend changes, `restart web` after frontend changes. Never edit backend code while a harness run is going.
- **Test data is fictional** and uses the harness's `.test` domains only.
- **No commits or pushes** unless the user asks.

---

## Phase 1: Setup

- [X] T001 [P] Add these helpers to `e2e/backend/conftest.py`:
  - `analytics_overview(api, days=7)` → GET `/analytics/overview`.
  - `campaign_analytics(api, campaign_id, range="7d")`.
  - `analytics_tags(api, days=30)`.
  - `totals_of(view)`, which returns the `totals` dict.
  - `day_row(view, date)`, which returns that UTC day's row.

---

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 Write migration `BE/migrations/versions/0050_eo_analytics_indexes.py`:
  - `eo_step_runs (workspace_id, ran_at)`
  - `eo_inbound_events (workspace_id, received_at)`
  - `eo_exclusions (sequence_id, created_at)`

  Use `models.TABLE_SCHEMA`. The downgrade drops them with `if_exists`.
- [X] T003 Write `e2e/backend/test_migration_0050.py`: the three indexes exist at head; `downgrade 0049` then `upgrade head` keeps data. See it fail first, then apply.
- [X] T004 [P] Write `BE/tests/test_analytics_ranges.py` first, then the pure helpers in `BE/services/analytics.py`:
  - `day_range(days, now) -> (from_date, to_date)`: UTC, today included.
  - `days_between(a, b)`: every date.
  - `campaign_range(key, campaign_created_at, now)`: `7d`, `30d` or `all`.
  - `campaign_zone(schedule)`: via `normalize_schedule`, with UTC as the fallback.

  Cover these cases:
  - a 7-day range ending today;
  - month and year boundaries;
  - "all" starting at creation;
  - a zone read from both the old and the new schedule shape.
- [X] T005 Create `BE/routers/analytics.py` (an empty `APIRouter(prefix="/analytics")`), include it in `BE/main.py`, and restart the API.

**Checkpoint**: the indexes are in, the helpers are tested, and the existing suites are untouched.

---

## Phase 3: User Story 1 - See how all campaigns are doing (Priority: P1) 🎯 MVP

**Goal**: 7/14/30-day totals, replies per day, and the campaigns table.

**Independent Test**: `e2e\harness.cmd test backend -k analytics_overview` and `test browser -g "analytics dashboard"` pass.

- [X] T006 [US1] Write `e2e/backend/test_analytics_overview.py` (spec US1 sc.1–5, FR-001–005), then run it and see it fail. Set up this controlled scenario:
  - **Campaign A** (send1, 2 steps) goes to lead1–lead4 plus `nobody@bounce.test` through the SMTP gate. Send-time refusal: Sent 5, Bounced 1.
  - **Replies**: lead1 replies and a person tags it Interested; lead2 replies and the stand-in tags it not_interested; lead3 sends an out-of-office; lead4 unsubscribes by reply.
  - **Campaign B** (send2) goes to lead5 and lead6; lead5 replies twice on two days.

  Expected numbers:
  - **7 days**: contacted 7, sent 7, bounced 1, delivered 6, replied 3 (lead1, lead2, lead5), interested 1, notInterested 1, outOfOffice 1, unsubscribed 1, answeredFromInbox 0.
  - **Daily rows**: every day present; lead5's two replies on their two days.
  - **Campaign rows**: correct for both campaigns; enrolled and finished per campaign.
  - **Old activity**: advance the clock 10 days and add one more send. 7 days shows only the new send, and 30 days shows everything.
  - **Answers**: a Master Inbox answer raises `answeredFromInbox` to 1 and not `sent`.
  - **Dry run**: a dry-run campaign (`live=False` tick) adds nothing.
  - **Bounce notice**: a later bounce notice for an already-sent email counts once.
  - **Other workspace**: a second workspace (SQL) sees its own empty numbers.
  - **Bad range**: `days=8` gives 422.
- [X] T007 [P] [US1] Write the "analytics dashboard" block of `e2e/browser/tests/analytics.spec.ts`, then run it and see it fail:
  - **Analytics** is in the sidebar.
  - The 7/14/30 picker works.
  - The tiles show the numbers and shares: "–" when nothing is sent.
  - The replies chart's table has a row per day.
  - The campaigns table lists both campaigns with Complete %.
- [X] T008 [US1] In `BE/services/analytics.py`, add `totals(session, ws, start, end, sequence_id=None)` with the research R2 definitions:
  - Sent and Bounced, with the notice-match rule.
  - Delivered, Contacted, Replied, OOO, Unsubscribed (exclusions ∪ events), Interested / Not interested (current tag), and answeredFromInbox.

  Also add `daily(...)` with `generate_series` for every day, and `campaign_rows(...)` for every campaign of the workspace.
- [X] T009 [US1] Add `GET /analytics/overview?days=` to `BE/routers/analytics.py`, with response models per contracts/api.md and the read guards. Restart the API, and check that T006 passes.
- [X] T010 [P] [US1] Add the analytics types (`Totals`, `DayRow`, `Overview`, `CampaignAnalytics`, `TagsView`) and `fetchOverview`, `fetchCampaignAnalytics` and `fetchTagsAnalytics` to `FE/lib/config-api.ts`.
- [X] T011 [P] [US1] Build `FE/components/config/analytics/stat-tile.tsx` (a value, a share or "–", and a hint) and `FE/components/config/analytics/bar-chart.tsx`:
  - SVG grouped or stacked bars, with axis labels and a hover tooltip.
  - An `sr-only` `<table>` with the same numbers.
  - Colours from the dashboard's tokens, and readable at phone width.
- [X] T012 [US1] Build `FE/app/config/analytics/page.tsx`:
  - Tabs **Dashboard** and **Tags** (the Tags tab is filled in US4).
  - The range picker.
  - Tiles, the replies chart, and the campaigns table linking to each campaign's Analytics tab.

  Add `{ href: "/analytics", label: "Analytics", icon: BarChart3 }` to `FE/components/config/shell.tsx` NAV after Master Inbox. Run `restart web`, and check that T007 passes.

**Checkpoint**: the dashboard shows exact numbers.

---

## Phase 4: User Story 2 - Look inside one campaign (Priority: P1)

**Goal**: tiles, daily outcomes, reply breakdown, hours (campaign time zone), steps and mailboxes.

**Independent Test**: `e2e\harness.cmd test backend -k analytics_campaign` and `test browser -g "campaign analytics"` pass.

- [X] T013 [US2] Write `e2e/backend/test_analytics_campaign.py` (spec US2 sc.1–6, FR-004, 006, 007), then run it and see it fail. Set up this scenario:
  - A 2-step campaign with the time zone "America/Chicago" and the window all day.
  - Two mailboxes (send1, send2); six leads, three sent from each.
  - A follow-up sent to all six.
  - Replies: lead1 answers email 1 (refers to email 1), lead2 answers the follow-up, lead3 answers with no reference (counted for its last email). lead4 is out of office.
  - One unsubscribe via the one-click link (Phase 1 `mail-link`).

  Check these numbers:
  - **Tiles**: enrolled, contacted, sent, delivered, bounced, unsubscribed, replied, interested, notInterested, outOfOffice, queued and finished.
  - **Reply breakdown**: OOO separate.
  - **Hours**: each send in its America/Chicago hour, 24 rows.
  - **Steps**: Email 1 replied 1 (lead1, by reference) and Email 2 replied 2 (lead2 by reference; lead3, who has no
    reference, goes to their last email, the follow-up). Each lead's attribution is checked explicitly.
  - **Mailboxes**: sent, bounced and replied per mailbox, with the provider.
  - **Ranges**: "all" versus "7d" after moving the clock 10 days.
  - **Errors**: 404 for another workspace's campaign; 422 for an unknown range.
- [X] T014 [P] [US2] Write the "campaign analytics" block of `e2e/browser/tests/analytics.spec.ts`. The campaign page's **Analytics** tab shows:
  - the tiles;
  - the daily chart table;
  - "Out of office isn't counted as a reply";
  - the hour chart (with its zone named);
  - the steps and mailboxes tables with the scenario's numbers.
- [X] T015 [US2] In `BE/services/analytics.py`, add `campaign_view(session, ws, campaign_id, range_key, now)`:
  - totals plus enrolled, queued and finished;
  - daily outcomes;
  - the reply breakdown (by current tag, OOO apart);
  - hours in the campaign zone (24 rows);
  - steps, with the research R3 attribution `LEFT JOIN LATERAL` (exact `in_reply_to` match, else the latest sent run before the reply);
  - mailboxes with provider.
- [X] T016 [US2] Add `GET /analytics/campaigns/{id}?range=` (404 / 422 per contracts) to `BE/routers/analytics.py`. Restart the API, and check that T013 passes.
- [X] T017 [US2] Build `FE/components/config/analytics/hour-chart.tsx` and `FE/components/config/analytics/campaign-analytics.tsx` (range 7d/30d/All, tiles, daily stacked chart, reply breakdown, hours, steps table, mailboxes table). Add the **Analytics** tab to `FE/app/config/campaigns/[id]/page.tsx`. Run `restart web`, and check that T014 passes.

**Checkpoint**: US1 and US2 are green. This is the MVP: show the user.

---

## Phase 5: User Story 3 - Compare variants and subsequences (Priority: P2)

**Goal**: a variant table per step, and subsequence outcomes.

**Independent Test**: `e2e\harness.cmd test backend -k analytics_variants` and `test browser -g "variant comparison"` pass.

- [X] T018 [US3] Write `e2e/backend/test_analytics_variants.py` (spec US3 sc.1–4, FR-008, 009), then run it and see it fail:
  - **Variants**: A and B over 40 MANY leads (exactly 20/20, Phase 3). Planned replies: 3 to A and 5 to B (by referenced message). One of B's is tagged Interested by a person. The rows are A sent 20, replied 3, interested 0, and B sent 20, replied 5, interested 1.
  - **Paused variant**: B paused is shown as `paused: true`.
  - **Subsequence**: one on Interested started for 3 leads; one lead replies after it starts. Expect started 3, completed 2, stopped `{"replied": 1}`, repliedAfter 1, and sent as its emails.
  - **Plain steps**: a step without variants doesn't appear under `variants`.
- [X] T019 [P] [US3] Write the "variant comparison" block of `e2e/browser/tests/analytics.spec.ts`: the campaign's Analytics tab shows "Email 1: A vs B" with the reply rate per variant, plus the subsequences table.
- [X] T020 [US3] In `BE/services/analytics.py`, add the `variants` section (Sent and Bounced by `variant`; replied and interested via the T015 attribution; `paused` from `eo_step_variants`) and the `subsequences` section (runs by status and `stop_reason`, their sent runs, and repliedAfter after `started_at` excluding the trigger) to `campaign_view`. Subsequences also become rows in `steps`. Restart the API, and check that T018 passes.
- [X] T021 [US3] Add the variant comparison (per step: letter, paused badge, sent, delivered, replies, reply rate, interested, interested rate, with the better reply rate marked) and the subsequences table to `FE/components/config/analytics/campaign-analytics.tsx`. Run `restart web`, and check that T019 passes.

---

## Phase 6: User Story 4 - See replies by tag (Priority: P2)

**Goal**: counts by tag, overall and per campaign, split by person or AI, linking to the filtered Master Inbox.

**Independent Test**: `e2e\harness.cmd test backend -k analytics_tags` and `test browser -g "tags view"` pass.

- [X] T022 [US4] Write `e2e/backend/test_analytics_tags.py` (spec US4 sc.1–3, FR-010), then run it and see it fail:
  - **AI tags**: the stand-in AI tags lead1 interested and lead2 not_interested.
  - **Person tag**: a person tags lead3 interested.
  - **Out of office**: lead4 sends one.
  - **Other campaign**: lead5 replies there.

  Expected: overall `interested {person 1, ai 1, total 2}`, `not_interested {ai 1}`, `out_of_office {ai 1}`, `neutral` per the stand-in, and `unsubscribe 0`, with all five tags always present. The by-campaign rows are split correctly. A conversation whose latest answer is older than the range drops out of 7 days.
- [X] T023 [P] [US4] Write the "tags view" block of `e2e/browser/tests/analytics.spec.ts`: the Analytics page's Tags tab shows the counts. Clicking "Interested" in campaign A opens `/config/inbox` with the Tag and Campaign filters set and lists exactly those conversations.
- [X] T024 [US4] Add `tags(session, ws, start, end)` to `BE/services/analytics.py` (by tag and `tag_source`, where `last_inbound_at` falls in the range; overall and per campaign; all five tags).
- [X] T025 [US4] Add `GET /analytics/tags?days=` to `BE/routers/analytics.py`. Restart the API, and check that T022 passes.
- [X] T026 [US4] Build `FE/components/config/analytics/tags-view.tsx` (tables: overall and per campaign, each count a link) and wire it into the Tags tab of `FE/app/config/analytics/page.tsx`.
- [X] T027 [US4] Make `FE/app/config/inbox/page.tsx` read `view`, `tag` and `campaignId` from the URL as the inbox's starting filters, passed to `FE/components/config/inbox/inbox-list.tsx` as initial values. Run `restart web`, and check that T023 passes.

---

## Phase 7: User Story 5 - Read the campaign list at a glance (Priority: P3)

**Goal**: list columns that agree with each campaign's analytics.

**Independent Test**: `e2e\harness.cmd test backend -k analytics_list` and `test browser -g "campaign list columns"` pass.

- [X] T028 [US5] Add `test_analytics_list` to `e2e/backend/test_analytics_overview.py`, then run it and see it fail:
  - `GET /campaigns` gives each campaign `analytics {sent, replied, bounced, enrolled, finished}` equal to its campaign view (range all).
  - `createdBy` is "E2E Manager" for a hand-made campaign, and null for an ICP campaign.
- [X] T029 [P] [US5] Write the "campaign list columns" block of `e2e/browser/tests/analytics.spec.ts`: the list shows Status, Steps, Mailboxes, Daily limit, Sends, Replies, Bounce rate, Complete % and Created by for the scenario's campaign.
- [X] T030 [US5] Add `campaign_totals(session, ids)` to `BE/services/analytics.py` (all time, one batch), and `CampaignOut.analytics` + `created_by` (the creator's name) in `BE/routers/campaigns.py` `_out`. The existing `stats` stay unchanged. Restart the API, and check that T028 passes.
- [X] T031 [US5] Add the columns to the campaign list in `FE/app/config/campaigns/page.tsx`, reading `analytics`, `steps`, `mailboxCount`, `rules.dailyLimit` and `createdBy`. Run `restart web`, and check that T029 passes.

**Checkpoint**: all stories are green.

---

## Phase 8: Polish & Cross-Cutting

- [X] T032 Write `e2e/harness/perf_analytics.py`: 100k sent runs, 3k replies and tags in a throwaway workspace. It times `/analytics/overview` (30 days), `/analytics/campaigns/{id}` (all) and `/analytics/tags`, 20 times each. The p95 must be under 2 s, and tags under 1 s (SC-002). Add the index from the plan's Risks only if it misses. Record the numbers in `research.md` under "Measured".
- [X] T033 Run the whole harness 3 times in a row (`e2e\harness.cmd test all`); every run must be green. Record the numbers in `research.md`.
- [X] T034 [P] Run these checks:
  - `BE` `pytest`: the baseline (one env-only failure) plus the new unit tests.
  - `FE`: `node --test`, `tsc` and `eslint` on `app/config components/config lib/config-api.ts`.
- [X] T035 [P] Run the migrations both ways (`downgrade 0049` / `upgrade head`) with seeded data.
- [X] T036 [P] Review the changed files: CheapSequencer files and pages outside `app/config` must be unchanged. List the touches in the report.
- [X] T037 [P] Update `e2e/README.md` (analytics helpers, the speed script) and `quickstart.md` with anything that changed while building.
- [X] T038 Create the implementation PHR under `history/prompts/005-sending-analytics/`, and report SC-001…SC-004 to the user.

---

## Dependencies & Execution Order

- **Setup**: T001.
- **Foundational**: T002 → T003. T004 and T005 can run in parallel.
- **US1**: T006 + T007 (tests) → T008 → T009, then T010, T011 and T012 (T010 and T011 in parallel).
- **US2**: after T008. T013 + T014 → T015 → T016 → T017.
- **US3**: after US2 (same service function and component). T018 + T019 → T020 → T021.
- **US4**: after T008. T022 + T023 → T024 → T025, then T026 and T027.
- **US5**: after T008. T028 + T029 → T030 → T031.
- **Shared files, edited in this order**:
  - `BE/services/analytics.py`: T004, T008, T015, T020, T024, T030.
  - `BE/routers/analytics.py`: T005, T009, T016, T025.
  - `e2e/browser/tests/analytics.spec.ts`: T007, T014, T019, T023, T029.
  - `FE/components/config/analytics/campaign-analytics.tsx`: T017, T021.
- **Polish**: after the stories wanted.

### Parallel opportunities

- T004 with T002 and T003.
- T010 and T011 alongside T008 and T009.
- Each story's browser block alongside its backend test.
- US4 and US5 alongside US2 and US3 once T008 is in. They share `analytics.py`, so edit in the order above.
- In Polish, T034–T037 together.

## Implementation Strategy

1. Setup and Foundational.
2. **MVP = US1 + US2** (both P1): the dashboard and campaign analytics. Show the user.
3. Then US3 (variants, subsequences), US4 (tags), and US5 (list), each a stopping point.
4. If a scenario's expected number turns out to depend on an engine quirk, write the quirk into research.md and the definition. Never fudge the number.

## Notes

- 38 tasks. [P] = different files, no unfinished dependency.
- Per story: Setup 1, Foundational 4, US1 7 (T006–T012), US2 5 (T013–T017), US3 4 (T018–T021), US4 6 (T022–T027), US5 4 (T028–T031), Polish 7.
- No commits or pushes unless the user asks.
