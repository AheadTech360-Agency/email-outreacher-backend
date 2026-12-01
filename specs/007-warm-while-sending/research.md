# Research: Warm While Sending (Phase 6)

Code references are to the state at the start of Phase 6.

## R1. One participation rule

- **Decision**: a mailbox takes part in warm-up when it is connected and either in the warming pool or in the sending
  pool with `warm_while_sending` on.
  - The rule is written once in `services/warmup.py`: `takes_part(account)` for Python and `TAKES_PART` (an SQLAlchemy
    clause) for queries.
  - It is used by `warm_send` (`:165`), `warm_engage` (`:305`), the sender list fields (`routers/senders.py:232-236`)
    and the panel (`services/analytics.py` `mailbox_view`).
- **Why**: today the rule `pool == "warming"` is repeated in four places. One definition keeps sender, partner, engage
  and display in step (FR-003).
- **Considered**: a third pool, "both". That breaks every `pool == "sending"` check in campaign sending
  (`own_sending.py:108, 414`, `subsequences.py:234`, `campaigns.py:756`, `attention.py:54`), which must keep treating
  the mailbox as a sender.

## R2. Two counts that never mix

- Campaign capacity stays `eo_sender_usage` (campaign steps, subsequence emails, Master Inbox answers). Warm-up never
  writes there.
- Warm-up capacity stays `eo_warmup_messages` (sent and dry runs today), against `target_today`. Campaign mail never
  writes there.
- So FR-005 holds by construction, and the harness proves it with both counts on the same day.

## R3. The ramp

- Turning the switch on sets `warmup_started_at` to now only if it is empty. A mailbox that warmed before keeps its
  ramp (FR-004, US4).
- Moving to the warming pool today always restarts the ramp (`senders.py:528`). It now restarts only when the mailbox
  wasn't warming already (switch off, or never started). A switched-on mailbox moving to warming keeps its ramp.
- Moving to sending never touches the ramp or the switch (FR-010).

## R4. Changing the switch

- **Decision**:
  - `PATCH /senders/{id}/warm-while-sending {"on": bool}`, managers only (`require_manager`).
  - `SenderIn.warm_while_sending: bool | None`: on create, None means off. On edit, None means keep, so an older client
    that omits it never turns it off.
- **Why**: the panel needs a one-click toggle without resubmitting the whole form. The form saves it along with the
  rest.

## R5. Reading inboxes

- The campaign reader (`read_inboxes`) already skips any mail carrying the warm-up markers. A switched-on sending
  mailbox gets warm-up mail in the same INBOX the reader reads, so the harness checks that zero warm-up emails become
  inbound events or conversations (SC-003).
- `warm_engage` now also opens, rescues and replies in switched-on sending mailboxes. Its replies are warm-up messages
  (marked), recorded in `eo_warmup_messages` only.

## R6. Showing it

- Panel capacity for a switched-on sending mailbox: the Phase 5 sending capacity plus `warmup: {sent, target}`. The UI
  shows Warm-up, Campaigns and Total. Switched off, `warmup` is null and the panel looks as in Phase 5 (FR-009).
- The panel's Warm-up tab and status use the same `_warmup(...)` as warming mailboxes.
- `/senders` gains `warmWhileSending`. `warmupTargetToday` and `warmupStatus` are filled for any mailbox that takes
  part.
- `/senders/capacity` gains `warmupSentToday` and `warmupTarget`, summed over connected switched-on sending mailboxes.
- "Set every warming mailbox's target" (`own_settings.py:96`) stays warming-pool only, as its label says. A
  switched-on sending mailbox's target is set on the mailbox.

## R7. Migration

- `0052_eo_warm_while_sending`: `eo_sender_accounts.warm_while_sending boolean not null default false`. Every
  existing row is off (FR-001, SC-001). The downgrade drops the column.

## R8. Tests first, short runs

- **Harness backend**:
  - `test_migration_0052.py`.
  - `test_warm_while_sending.py`: off by default; the switch's roles; a live day with both counts; warm-up mail never
    becomes a reply; switching off; capacity; pool moves and the ramp.
- **Browser**: `warm-while-sending.spec.ts` (the toggle for a manager, read-only for Sales, the badge, three capacity
  lines).
- **Unit**: `takes_part`.
- **Live day determinism**: the two warming partners get targets of 6 (ramp start moved back). The switched-on mailbox
  is then chosen as a partner with probability above 99.9%. Warm ticks run hourly 18:00–23:00, where the warmer reaches
  its target exactly (as `test_warmup.py` relies on).
- **Runs**: affected files while building, one full run at the end.

## Changed while building

- **Phase 5 tests updated for the added fields**: the panel's sending `capacity` now always has `warmup` (null when the
  switch is off), and `/senders/capacity` has `warmupSentToday` and `warmupTarget` (0 when none). The Phase 5
  exact-dict asserts in `test_mailbox_panel.py` and `test_mailbox_capacity.py` now include them. The values are
  unchanged.
- **The browser test came after the UI**: `warm-while-sending.spec.ts` was written after the panel and form changes,
  not before them. The backend tests (T005, T008, T012) were all seen failing first.
- **The row locator**: a toast also names the mailbox, so the browser test finds the row by its "Open" button.

## Measured

- **Whole harness** (T020, 2026-11-30, one run): backend 210/210 and browser 42/42 (Phases 0–6). Report:
  `e2e\.state\runs\2026-11-30T22-42-12`.
- **Affected files while building** (T019): `-k warm` 17/17, `-k mailbox` 54/54, migrations 5/5, browser
  warm-while-sending 2/2. In browser `-k mailbox`, one analytics block failed because the filter skipped the blocks it
  builds on (as noted in Phase 4). It passed in the full run.
- **Unit**: 927 passed, 2 known failures (env-only `test_background`, date-bound `test_apify_api`), plus
  `test_warm_participation.py` 5/5. **Frontend**: 23/23, `tsc` and `eslint` clean.
