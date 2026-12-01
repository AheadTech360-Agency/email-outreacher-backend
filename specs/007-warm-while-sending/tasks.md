---
description: "Task list for Warm While Sending (Phase 6)"
---

# Tasks: Warm While Sending (Phase 6)

**Input**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/api.md](./contracts/api.md), [quickstart.md](./quickstart.md)

**Tests**: required (SC-001–SC-004). Each story's tests come first, assert exact counts, and must be seen failing before the code.

## Format: `[ID] [P?] [Story] Description`

Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`.

## Ground rules

- **Off by default**: no existing behaviour changes for switched-off mailboxes.
- **No new packages**: Next.js stays 16.4.3. CheapSequencer stays untouched.
- **Short runs**: affected files while building, one full `test all` at the end (T020). Never edit backend code while
  a harness run is going.
- **Restart after changes**: `restart api` after backend changes, `restart web` after frontend changes.
- **No commits or pushes** unless the user asks.

---

## Phase 1: Foundational

- [X] T001 [P] Write `e2e/backend/test_migration_0052.py` (column exists, default false for existing rows; downgrade 0051 / upgrade keeps data), then see it fail.
- [X] T002 Write `BE/migrations/versions/0052_eo_warm_while_sending.py` and add `SenderAccount.warm_while_sending` in `BE/models.py`. Migrate, and check that T001 passes.
- [X] T003 [P] Write `BE/tests/test_warm_participation.py` (unit), then see it fail:
  - warming and ok → takes part;
  - sending with the switch on and ok → takes part;
  - sending with the switch off → doesn't;
  - not connected (`failed`, `paused`, `untested`) → doesn't.
- [X] T004 Add `takes_part(account)` and `TAKES_PART` to `BE/services/warmup.py` (research R1), and check that T003 passes.

## Phase 2: US1 + US2 - Warm while sending, off by default (P1) 🎯 MVP

- [X] T005 [US1] [US2] Write `e2e/backend/test_warm_while_sending.py`, then run it and see it fail:
  - **Defaults**: a new sending mailbox has `warmWhileSending` false.
  - **Roles**: Sales PATCH → 403. Manager PATCH on → on. PATCH on a warming mailbox → 409.
  - **Live day**: S1 is sending, switched on, warm-up target 3, campaign limit 5. W1 and W2 are warming, with target 6
    and their ramp start moved 10 days back. Campaign A (5 leads) sends from S1. Warm ticks run hourly 18:00–23:00
    tomorrow, alongside the campaign's send passes. Then:
    - S1's sent warm-up mail = 3 and its campaign sends = 5;
    - S1's usage today = 5;
    - S1 received at least 1 warm-up email;
    - `warm_engage` opened S1's received mail;
    - after `run_read`, zero `eo_inbound_events` and zero conversations come from warm-up mail.
  - **Switched off**: turn the switch off. More warm ticks give S1 no new warm-up mail sent or received.
  - **Untouched**: with only switched-off sending mailboxes, W1 and W2 trade only with each other.
- [X] T006 [US1] Use `TAKES_PART` in `warm_send` and `warm_engage` (`BE/services/warmup.py`).
- [X] T007 [US1] [US2] In `BE/routers/senders.py`:
  - `SenderIn.warm_while_sending: bool | None` (create: None means off; edit: None means keep);
  - `SenderOut.warm_while_sending`;
  - `PATCH /senders/{id}/warm-while-sending` (managers; 409 for the warming pool; sets the ramp start if empty);
  - `warmup_target_today` and `warmup_status` for every mailbox where `takes_part` holds.

  Restart the API, and check that T005 passes.

## Phase 3: US3 - Capacity and display (P2)

- [X] T008 [US3] Add `test_capacity_lines` to `e2e/backend/test_warm_while_sending.py`, then see it fail:
  - a switched-on mailbox with `set_usage` 7 of limit 20, and seeded warm-up sent today 2 of target 5 (ramp past);
  - panel `capacity.warmup == {sent: 2, target: 5}`, the campaign part as in Phase 5, `warmup` (tab) filled;
  - `/senders/capacity` has `warmupSentToday` 2 and `warmupTarget` 5;
  - switched off: `capacity.warmup` null and the tab null.
- [X] T009 [US3] Update `mailbox_view` and `capacity` in `BE/services/analytics.py`: a sending mailbox's warm-up when `takes_part`, and the summary's warm-up part. Add `Capacity.warmup_sent_today` and `warmup_target` in `BE/routers/senders.py`. Restart the API, and check that T008 passes.
- [X] T010 [P] [US3] Write `e2e/browser/tests/warm-while-sending.spec.ts`:
  - **Manager**: opens a sending mailbox's panel, turns on "Keep warming while sending" and sees the Warm-up tab and "Warming too" on the row. After seeded warm-up and campaign counts (harness), capacity shows "Warm-up", "Campaigns" and "Total" lines.
  - **Sales**: sees the switch read-only (disabled) and no toggle effect.
- [X] T011 [US3] FE changes:
  - `lib/config-api.ts`: fields and `setWarmWhileSending`.
  - `mailbox-panel.tsx`: the Switch (managers) or read-only state (others), the three capacity lines, and the Warm-up tab for switched-on sending mailboxes.
  - `mailbox-page.tsx`: the "Warming too" badge and status on sending rows.
  - `capacity-summary.tsx`: the warm-up part when its target is above 0.
  - `sender-sheet.tsx`: the switch in the sending form.

  Run `restart web`, and check that T010 passes.

## Phase 4: US4 - Pool moves (P3)

- [X] T012 [US4] Add `test_pool_moves_keep_the_ramp` to `e2e/backend/test_warm_while_sending.py`, then see it fail:
  - W is warming with daily target 30 and its ramp started 9 days ago (target 21).
  - Move it to sending (switch off): the next warm tick gives no warm-up from W.
  - Turn the switch on: `warmupTargetToday` is 21.
  - Move it back to warming: `warmupTargetToday` is still 21, and the switch is still on.
- [X] T013 [US4] In the pool move in `BE/routers/senders.py`, restart the ramp only when the mailbox wasn't warming (research R3). Check that T012 passes.

## Phase 5: US5 - Roles (P3)

- [X] T014 [US5] Covered by T005 (Sales 403) and T010 (read-only UI). Add `warmWhileSending` to Sales' read of `/senders` in T005.

## Phase 6: Polish

- [X] T015 [P] Backend unit `pytest` (baseline plus T003), and FE `node --test`, `tsc` and `eslint`.
- [X] T016 [P] Migrations both ways with seeded data (T001).
- [X] T017 [P] Review the changed files: CheapSequencer and pages outside `app/config` must be unchanged.
- [X] T018 [P] Update `e2e/README.md` and `quickstart.md` with anything that changed.
- [X] T019 Run the affected harness files: `-k warm`, `-k mailbox`, `-k subsequence`, and browser `-k warm-while-sending` and `-k mailbox-panel`.
- [X] T020 One full `e2e\harness.cmd test all`; record it in `research.md`. Ask the user to keep the laptop lid open.
- [X] T021 Write the implementation PHR under `history/prompts/007-warm-while-sending/`, and report SC-001…SC-005.

## Dependencies

- T001 → T002. T003 → T004. Then US1/US2 (T005 → T006 → T007).
- US3 after T007. US4 after T007.
- `BE/routers/senders.py` is edited in this order: T007, T009, T013.
- `BE/services/warmup.py`: T004, then T006.
- Polish last, and T020 before T021.

## Notes

- 21 tasks. MVP = Phases 1–2.
