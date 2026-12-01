---
description: "Task list for Mailbox Panel (Phase 5)"
---

# Tasks: Mailbox Panel (Phase 5)

**Input**: Design documents from `specs/006-mailbox-panel/`

**Prerequisites**:
- [plan.md](./plan.md)
- [spec.md](./spec.md)
- [research.md](./research.md)
- [data-model.md](./data-model.md)
- [contracts/api.md](./contracts/api.md)
- [quickstart.md](./quickstart.md)

**Tests**: required by the spec (SC-001, SC-004). Each story's E2E tests come first, use a controlled setup, assert **exact** numbers, and must be seen failing before the code. The warm-up status gets backend unit tests first.

**Organization**: by user story (spec.md US1–US5). Every story depends on the Foundational phase.
- US2, US4 and US5 extend US1's `mailbox_view` and panel. Do US1 first.
- US3 (capacity summary) depends only on Foundational.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: different files, no dependency on an unfinished task
- Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`

## Ground rules for every task

- **Tests first**: run the story's new tests, see them fail, then write the code.
- **Read only**: the panel only reads what Phases 0–4 and warm-up record. No change to sending, warm-up, limits, or anything outside the sending dashboard. `routers/mailboxes.py` (CheapSequencer) stays untouched.
- **One definition per number**: per-mailbox counts reuse Phase 4's row sets in `BE/services/analytics.py` (research R1, R2). Never recount in a router or component.
- **No secrets**: the panel returns no SMTP or IMAP credentials.
- **No new packages**: Sheet, Tabs and Phase 4's `BarChart` (with its table view) already exist. Next.js stays 16.4.3.
- **Short runs** (user preference, 2026-11-30): while building, run only the affected test files. Run one full `test all` at the end (T033). A flake outside this phase's files gets diagnosed and written down, not chased with 3x reruns.
- **Restart after changes**: `e2e\harness.cmd restart api` after backend changes, `restart web` after frontend changes. Never edit backend code while a harness run is going.
- **Write files with the Write/Edit tools**, not heredocs containing escapes.
- **Test data is fictional** and uses the harness's `.test` domains only.
- **No commits or pushes** unless the user asks.

---

## Phase 1: Setup

- [X] T001 [P] Add helpers to `e2e/backend/conftest.py`:
  - `mailbox_panel(api, sender_id)` → GET `/senders/{id}/panel`.
  - `capacity(api)` → GET `/senders/capacity`.
  - `sender_id(api, address)`, which finds a mailbox's id in `GET /senders`.
  - `set_usage(address, day, sent)`, which writes `eo_sender_usage` directly for capacity setups.
  - `seed_warmup(from_addr, to_addr, *, sent_at, landed_in, rescued=False, replied=False, status="sent", error=None)`, which inserts `eo_warmup_messages` rows for the status cases (research R8).

---

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 [P] Write `e2e/backend/test_migration_0051.py`, then run it and see it fail:
  - The index `eo_step_runs_sender_ran_idx` exists.
  - `downgrade 0050` followed by `upgrade head` keeps seeded rows.
- [X] T003 Write migration `BE/migrations/versions/0051_eo_mailbox_panel_index.py`: `eo_step_runs (sender_account_id, ran_at)`, using `models.TABLE_SCHEMA`. The downgrade drops it with `if_exists`. Migrate the harness DB, and check that T002 passes.
- [X] T004 [P] Write `BE/tests/test_warmup_status.py` (unit), then run it and see it fail:
  - Fewer than 10 received → `too_early`, even at 0% inbox.
  - Inbox under 80% → `needs_review`, even while ramping.
  - Target today below the full target → `ramping`.
  - Otherwise → `ready`.
  - The 80% boundary: 8 of 10 is `ready` or `ramping`, never `needs_review`.
  - `days_left`: day 3 of a 3+2/day ramp to 20 → 7; reached → 0.
- [X] T005 Add `warmup_status(...)` and `warmup_days_left(...)` to `BE/services/analytics.py` (research R4), and check that T004 passes.
- [X] T006 Generalise `_attributed_replies(s)` in `BE/services/analytics.py` to `_attributed_replies(s, types=("reply",))`, and give `Scope` an optional `sender_id` with a `mailbox(column)` filter, like `campaign(column)`. Existing callers keep their behaviour. Re-run `e2e\harness.cmd test backend -k analytics` (Phase 4's 12): it must stay green.

**Checkpoint**: the foundation is in, and Phase 4's numbers are unchanged.

---

## Phase 3: User Story 1 - Open one mailbox and see how it's doing (Priority: P1) 🎯 MVP

**Goal**: the panel with header, capacity, activity, outcomes and campaigns.

**Independent Test**: `e2e\harness.cmd test backend -k mailbox_panel` and `test browser -k mailbox-panel` (the "overview" block) pass.

- [X] T007 [P] [US1] Write `e2e/backend/test_mailbox_panel.py`, then run it and see it fail. Use `pin_morning` and `align_days`.
  - **Scenario**:
    - Two sending mailboxes, M1 and M2, and campaign A sending from both.
    - 3 emails from M1 today, 2 yesterday and 5 between 3 and 20 days ago (use `backdate`); 2 from M2.
    - On M1's leads: one reply tagged Interested, one out-of-office, one bounce notice and one unsubscribe.
  - **Expected for M1**:
    - Activity: today 3, yesterday 2, last7 and last30 exactly as set up; `daily` has 30 rows that match.
    - Outcomes: sent, bounced, contacted, firstContacts, replied 1, interested 1, outOfOffice 1, unsubscribed 1.
    - Capacity: `used` equals usage today; `left` = limit − used.
    - `campaigns` holds A with `sent30d`, and `waiting` for leads still due.
  - **Other checks**:
    - M2's emails and replies are not in M1's panel.
    - A mailbox from another workspace gives 404.
    - A sending mailbox has `warmup: null`.
- [X] T008 [P] [US1] Write the "overview" block of `e2e/browser/tests/mailbox-panel.spec.ts`:
  - Clicking M1 opens a panel named after its address, showing the header badges, capacity "x of y", the activity numbers, the chart (and its table on "Show table") and the outcomes.
  - Tab to the row and press Enter: the panel opens. Escape closes it and focus returns to the row.
  - Signed in as Sales: the same panel, with no Edit, Pause, Move, Test or Delete.
- [X] T009 [US1] Add `mailbox_view(session, ws, sender_id, now)` to `BE/services/analytics.py`:
  - The mailbox (None if not the workspace's), and capacity (research R3).
  - Activity and outcomes over `Scope.days(today−29, today, sender_id=…)`, with the R2 rules: runs by their mailbox; replies and out-of-office via `_attributed_replies(types)`; unsubscribes by the enrollment's mailbox; firstContacts from step-1 runs that aren't subsequence emails.
  - Campaigns using it.
  - `failures` and `warmup` left empty here; US2 and US4 fill them.
- [X] T010 [US1] Add `GET /senders/{id}/panel` to `BE/routers/senders.py`, with Pydantic camelCase models per `contracts/api.md` (404 when not in the workspace). Restart the API, and check that T007 passes.
- [X] T011 [P] [US1] Add `MailboxPanel` types and `fetchMailboxPanel(id)` to `FE/lib/config-api.ts`.
- [X] T012 [US1] Build `FE/components/config/mailbox-panel.tsx`:
  - A right-side `Sheet` titled with the address.
  - Header: badges (status, pool, tags), sender name and provider.
  - Overview tab: capacity with the UTC reset note, activity tiles (Phase 4 `StatTile`) and a 30-day `BarChart`, an outcomes table with shares via `share()`, and the campaigns list linking to `/config/campaigns/{id}`.
  - Loading skeleton, and an error with retry.
  - Managers get Edit (closes the panel and opens the existing `SenderSheet`), Edit tags, Test connection, Pause/Resume, Move pool and Delete, using the same calls as the row menu.
- [X] T013 [US1] In `FE/components/config/mailbox-page.tsx`, make each row's mailbox cell a button that opens the panel for every role. The "..." menu keeps its actions. Run `restart web`, and check that T008 passes.

**Checkpoint**: the MVP panel works for both pools' Overview. Show the user.

---

## Phase 4: User Story 2 - See failed sends and why (Priority: P1)

**Goal**: failed attempts in 30 days with full errors, and the connection error in the header.

**Independent Test**: `e2e\harness.cmd test backend -k mailbox_failures` and the browser "failures" block pass.

- [X] T014 [P] [US2] Write `e2e/backend/test_mailbox_failures.py`, then run it and see it fail:
  - **Three failures**: send to the `slow` lead through the SMTP gate (a temporary refusal, as in `test_lists.py`) 3 times across ticks. `failures.count30d` is 3, and `recent` holds the 3 attempts, newest first, with the gate's error text, the campaign and the lead.
  - **Old failure**: backdate one failure to 31 days ago. It drops out of the count and the list.
  - **No failures**: a clean mailbox has count 0 and an empty list.
  - **Failed connection**: a mailbox added with a wrong password has `mailbox.status` "failed" and `lastError` with the refusal text.
- [X] T015 [P] [US2] Write the "failures" block of `e2e/browser/tests/mailbox-panel.spec.ts`:
  - The panel says "3 failed send attempts in the last 30 days" and shows the latest error in full, without hover.
  - The failing mailbox's header shows "Can't connect" with its error.
- [X] T016 [US2] Fill `failures` in `mailbox_view` (`BE/services/analytics.py`): `failed` runs of the mailbox in the 30 days, the count, and the last 5 joined to campaign and lead; "(deleted campaign)" when the campaign is gone. Restart the API, and check that T014 passes.
- [X] T017 [US2] Add the failed-sends section and the header's connection error to `FE/components/config/mailbox-panel.tsx`, with long errors wrapped. Run `restart web`, and check that T015 passes.

---

## Phase 5: User Story 3 - See room left across all sending mailboxes (Priority: P2)

**Goal**: the capacity summary and "full" rows.

**Independent Test**: `e2e\harness.cmd test backend -k mailbox_capacity` and the browser "capacity" block pass.

- [X] T018 [P] [US3] Write `e2e/backend/test_mailbox_capacity.py`, then run it and see it fail:
  - **Summary**: mailboxes with limits 30, 20 and 30 (the third paused), usage today 10, 20 and 0 → connected 2 of 3, sentToday 30, limit 50, left 20, `fullToday` true only for the second.
  - **Workspace cap 40**: left 10 and cap 40.
  - **Master Inbox answer**: one answer sent from a mailbox raises its `used` by 1, but not its activity Sent.
  - **UTC rollover**: usage dated yesterday isn't in today's capacity, and shows as yesterday in the panel's activity only if it was a campaign send.
  - **Paused workspace**: when sending is paused, left is 0.
- [X] T019 [P] [US3] Write the "capacity" block of `e2e/browser/tests/mailbox-panel.spec.ts`: the summary above the sending list shows "2 of 3 connected", "30 of 50 sent today" and "20 left", and the full mailbox's row shows "Full".
- [X] T020 [US3] Add `capacity(session, ws, now)` to `BE/services/analytics.py` (research R3, data-model), `GET /senders/capacity` (before the `/{id}` routes), and `full_today` on `SenderOut` in `BE/routers/senders.py`. Restart the API, and check that T018 passes.
- [X] T021 [US3] Build `FE/components/config/capacity-summary.tsx` and show it above the sending list in `FE/components/config/mailbox-page.tsx`, with the "Full" mark on rows. Add `fetchCapacity` and the types to `FE/lib/config-api.ts`. Run `restart web`, and check that T019 passes.

---

## Phase 6: User Story 4 - Check a warming mailbox's warm-up (Priority: P2)

**Goal**: the Warm-up tab and status badges.

**Independent Test**: `e2e\harness.cmd test backend -k mailbox_warmup` and the browser "warm-up" block pass.

- [X] T022 [P] [US4] Write `e2e/backend/test_mailbox_warmup.py`, then run it and see it fail:
  - **Live**: two connected warming mailboxes; `tick warm` until W1 sent today equals its target. The panel's `warmup.sentToday` and `targetToday` match `GET /senders`, and the status is `too_early`.
  - **Seeded** (with `seed_warmup` over 7 days):
    - 20 received, 14 inbox, 6 spam → inboxRate 70% and `needs_review`.
    - Day 3 of the ramp with good placement over 12 received → `ramping`, `daysLeft` 7.
    - Past the ramp, 25 received at 90% → `ready`.
  - **Failures**: failed warm-up rows give `failures30d` and `lastFailure`.
  - **Chart**: `daily` has 30 rows matching sent and received.
  - **List**: `GET /senders` shows the same `warmupStatus`. Sending-pool rows have null.
- [X] T023 [P] [US4] Write the "warm-up" block of `e2e/browser/tests/mailbox-panel.spec.ts`:
  - A warming mailbox's panel opens on the Warm-up tab, with today's "x of y, working up to z", "7 days left", the placement and the status badge.
  - The list row shows the same badge.
  - A sending mailbox's panel has no Warm-up tab.
- [X] T024 [US4] Fill `warmup` in `mailbox_view`, reusing `warmup.stats`, `warmup.target_today` and settings, plus a 30-day daily query and the warm-up failures. Add `warmup_status` to `SenderOut` in `BE/routers/senders.py`. Restart the API, and check that T022 passes.
- [X] T025 [US4] Add the Warm-up tab to `FE/components/config/mailbox-panel.tsx`, and the status badge to warming rows in `FE/components/config/mailbox-page.tsx`. Run `restart web`, and check that T023 passes.

---

## Phase 7: User Story 5 - The panel agrees with Analytics (Priority: P2)

**Goal**: zero mismatches between the panel and Analytics (SC-004).

**Independent Test**: `e2e\harness.cmd test backend -k mailbox_agrees` passes.

- [X] T026 [US5] Add `test_mailbox_agrees_with_analytics` to `e2e/backend/test_mailbox_panel.py`:
  - **Setup**: one campaign sends only from M, with replies (Interested and neutral), a bounce and an unsubscribe, then `align_days`.
  - **Against the campaign's Analytics tab** (30d, mailboxes row): M's panel outcomes have the same sent, bounced and replied.
  - **Against the dashboard** (30 days): the same contacted, interested and unsubscribed.
  - **Activity**: the daily sent equals the dashboard's daily sent.
- [X] T027 [US5] If T026 shows a mismatch, fix the definition in `BE/services/analytics.py` (never the test's expected numbers), and write the reason into `research.md` R2.

**Checkpoint**: all stories are green.

---

## Phase 8: Polish & Cross-Cutting

- [X] T028 Write `e2e/harness/perf_mailbox.py`:
  - **Seed**: 100k runs over 30 days across 5 mailboxes, with failures, replies and tags, plus 20k warm-up messages, in a throwaway workspace.
  - **Time** 20 times each: `mailbox_view` for the busiest sending mailbox, `mailbox_view` for a warming mailbox, and the list (`/senders` builder + `capacity`).
  - **Budget**: p95 under 1 s for the panel and under 2 s for the list (SC-002).
  - Record the numbers in `research.md` under "Measured".
- [X] T029 [P] Run these checks:
  - `BE` `pytest`: the baseline (one env-only failure) plus `test_warmup_status.py`.
  - `FE`: `node --test`, `tsc` and `eslint` on `app/config components/config lib/config-api.ts`.
- [X] T030 [P] Run the migrations both ways (`downgrade 0050` / `upgrade head`) with seeded data.
- [X] T031 [P] Review the changed files: CheapSequencer files, `routers/mailboxes.py` and pages outside `app/config` must be unchanged. List the touches in the report.
- [X] T032 [P] Update `e2e/README.md` (mailbox helpers, `perf_mailbox`) and `quickstart.md` with anything that changed while building.
- [X] T033 Run the whole harness once (`e2e\harness.cmd test all`). If a test fails, rerun only its file. A failure outside this phase's files gets diagnosed and recorded in `research.md`, not chased with repeated full runs. Ask the user to keep the laptop lid open during the run.
- [X] T034 Create the implementation PHR under `history/prompts/006-mailbox-panel/`, and report SC-001…SC-005 to the user.

---

## Dependencies & Execution Order

- **Setup**: T001.
- **Foundational**: T002 → T003. T004 → T005. T006 after T005 (same file). T002 and T004 in parallel.
- **US1**: T007 + T008 (tests) → T009 → T010, then T011 → T012 → T013.
- **US2**: after US1. T014 + T015 → T016 → T017.
- **US3**: after Foundational. T018 + T019 → T020 → T021.
- **US4**: after US1. T022 + T023 → T024 → T025.
- **US5**: after US1 (better after US2–US4). T026 → T027.
- **Shared files, edited in this order**:
  - `BE/services/analytics.py`: T005, T006, T009, T016, T020, T024, (T027).
  - `BE/routers/senders.py`: T010, T020, T024.
  - `FE/components/config/mailbox-panel.tsx`: T012, T017, T025.
  - `FE/components/config/mailbox-page.tsx`: T013, T021, T025.
  - `e2e/browser/tests/mailbox-panel.spec.ts`: T008, T015, T019, T023.
- **Polish**: after the stories wanted. T033 last before T034.

### Parallel opportunities

- T002 and T004 together, and T001 alongside them.
- Each story's backend and browser tests together (T007 + T008, T014 + T015, T018 + T019, T022 + T023).
- T011 (types) alongside T009 and T010.
- US3 alongside US1 once Foundational is in. They share `analytics.py` and `senders.py`, so edit in the order above.
- In Polish, T029–T032 together.

## Implementation Strategy

1. Setup and Foundational. Phase 4's analytics tests must stay green after T006.
2. **MVP = US1 + US2** (both P1): the panel with numbers and failed sends. Show the user.
3. Then US3 (capacity summary) and US4 (warm-up), each a stopping point, and US5 as the agreement guard.
4. If an expected number depends on an engine quirk, write the quirk into `research.md` and the definition. Never fudge the number.

## Notes

- 34 tasks. [P] = different files, no unfinished dependency.
- Per story: Setup 1, Foundational 5, US1 7 (T007–T013), US2 4 (T014–T017), US3 4 (T018–T021), US4 4 (T022–T025), US5 2 (T026–T027), Polish 7.
- No commits or pushes unless the user asks.
