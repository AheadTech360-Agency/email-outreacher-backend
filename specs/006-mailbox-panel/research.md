# Research: Mailbox Panel (Phase 5)

Each decision lists what was chosen, why, and what else was considered. Code references are to the state at the start of Phase 5.

## R1. Compute on read, extending Phase 4's service

- **Decision**: add `mailbox_view` and `capacity` to `services/analytics.py`. They reuse the same row sets (`_runs`, `_attributed_replies`, `_events`, `_unsubs`) narrowed to one mailbox. Nothing new is stored.
- **Why**: FR-010 and SC-004 need the panel to equal Analytics. Sharing the row sets makes that true by construction rather than by a second copy of the rules. Phase 4 already measured these row sets at 100k sends.
- **Considered**: a per-mailbox daily summary table filled by the sender. It is faster at huge volume, but it is a second source of truth that changes the sending engine, which FR-016 rules out.

## R2. Which mailbox owns each number

- **Sent, Bounced, failed sends, activity by day**: the send attempt's own mailbox (`eo_step_runs.sender_account_id`). This is what the campaign view's mailboxes table uses.
- **Replied, Interested, Out of office**: the mailbox of the email the reply belongs to. A reply belongs to the email its `In-Reply-To` names, else the last email sent to the lead before it (Phase 4's `_attributed_replies`). That helper is generalised to take the event types (`("reply",)` stays the default, so Phase 4's callers are unchanged), so out-of-office replies attach the same way.
- **Unsubscribed**: there is no email to attach to, so it goes to the enrollment's mailbox. A lead's campaign emails all go from that mailbox (same thread, same mailbox), so this is the mailbox the lead heard from.
- **Contacted**: distinct leads with a Sent email from this mailbox in the range (Phase 4's Contacted, narrowed).
- **First contacts**: distinct leads whose first campaign email (step 1, not a subsequence email) went from this mailbox in the range.
- **Considered**: attributing everything by the enrollment's mailbox. It is simpler, but it breaks agreement with the campaign view's mailboxes table when a mailbox was replaced mid-campaign.

## R3. Capacity is what the engine counts

- **Sending**: today's `eo_sender_usage.sent` for the UTC day against `daily_limit`. That table is what `send_due`, `send_subsequences` and Master Inbox answers increase and check, so the panel shows exactly what the limit sees (FR-005). Room left is 0 when the mailbox is paused, failing, or sending is paused for the workspace.
- **Summary**: the sum of usage today over the workspace's sending-pool mailboxes. The total is the sum of `daily_limit` of connected, unpaused ones. When `workspace_daily_cap` is set, room left is the smaller of (limits minus their sends) and (cap minus all sends), as in `own_sending.py:432-438`.
- **Warming**: `warmup.stats(...).sent_today` against `warmup.target_today(...)`. These are the same functions the warmer uses.
- **Considered**: counting step runs for today. It misses Master Inbox answers, which the limit counts, so the panel would disagree with the engine.

## R4. Warm-up status

- **Decision**: a pure function `warmup_status(received_7d, inbox_7d, spam_7d, target_today, daily_target)`. It returns `too_early` (fewer than 10 received in 7 days), else `needs_review` (inbox / (inbox + spam) below 0.8), else `ramping` (target today below the full target), else `ready`. Unit tested, and used by both the list and the panel.
- **Why**: there is no score in the data. 80% is the warn level the warming list already shows (`mailbox-page.tsx`). Placement is judged before ramp, because spam landing matters even while ramping.
- **Days left at the ramp**: `ceil((daily_target - target_today) / warmup_ramp_per_day)`, or 0 when reached.

## R5. One endpoint per panel, plus list fields

- **Decision**:
  - `GET /senders/{id}/panel` returns everything the panel shows in one call.
  - `GET /senders` gains `warmup_status` and `full_today`.
  - New `GET /senders/capacity` returns the sending summary.
  - Writes stay on the existing endpoints.
- **Why**: one round trip per open meets SC-002. The list already loads `/senders`.
- **Considered**: reusing `/analytics/...` with a mailbox filter. That mixes the per-mailbox shape (capacity, failures, warm-up) into the analytics contracts.

## R6. Panel UI

- **Decision**:
  - The panel is a right-side `Sheet` (already used by the edit form) with tabs **Overview** and **Warm-up**. A warming mailbox opens on Warm-up; a sending mailbox has no Warm-up tab.
  - Charts reuse Phase 4's `BarChart`, with its table view and palette.
  - Each row's mailbox cell becomes a button, so the row works by keyboard (FR-001).
  - Managers get the existing actions in the panel header. "Edit" closes the panel and opens the existing edit sheet.
- **Why**: shadcn `Sheet` traps and restores focus, and closes with Escape. No new component library is needed.

## R7. Speed

- **Decision**: migration `0051` adds one index, `eo_step_runs (sender_account_id, ran_at)`, for the per-mailbox range scans and the failed-sends list. The warm-up indexes `(from_account_id, sent_at)` and `(to_account_id, sent_at)` already exist (0037).
- **Measure**: `e2e/harness/perf_mailbox.py` seeds a throwaway workspace with 100k runs over 30 days across 5 mailboxes and 20k warm-up messages. It times `mailbox_view` and the list with capacity, 20 times each.
- **Budget**: p95 under 1 s for the panel and under 2 s for the list (SC-002).

## R8. Tests first, short runs

- **Backend harness** (new): `test_mailbox_panel.py` (activity, outcomes, campaigns, other mailbox excluded, agreement with Analytics), `test_mailbox_capacity.py` (usage incl. answers, UTC rollover, paused and failing, workspace cap), `test_mailbox_failures.py` (wrong password at GreenMail, then fixed), `test_mailbox_warmup.py` (ramp, counts, each status) and `test_migration_0051.py`.
- **Browser** (new): `mailbox-panel.spec.ts` covers opening by click and keyboard, the numbers shown, the Warm-up tab, the manager actions, and Sales read-only.
- **Unit**: `tests/test_warmup_status.py`.
- **Runs**: per the user's standing preference, iterate on the affected files only, then one full `test all` at the end. A flake outside this phase's files is diagnosed and noted, not chased with 3x reruns.
- Days are pinned with `pin_morning` and `align_days` (Phase 4 helpers) so test days line up with the API's real "today".

## Changed while building

- **Harness day shifting** (T001): `align_days` and `backdate` now also move warm-up messages (`sent_at`, `opened_at`,
  `replied_at`) and daily usage. Usage is one row per mailbox per day, so moved days are taken out and added onto
  what's already there. A send pass stamps the test clock's day; a Master Inbox answer stamps the real one.
- **Sender field names on the wire**: pydantic's `to_camel` turns `received_7d` into `received7D`, while the dashboard
  has always read `warmupReceived7d`, `warmupInboxRate7d`, `warmupRescued7d` and `warmupReplied7d`. The warming list's
  placement, received and rescued columns were reading undefined. The sender responses now use a camelCase that keeps
  a unit after a number lower case (`OutModel` in `routers/senders.py`). This fixes that list and gives the panel
  `sent30d`, `received7d` and so on. The global `ApiModel` is unchanged.
- **Failed sends stopped after two attempts, not three** (engine bug, fixed 2026-11-30 at the user's request after
  Phase 5). `MAX_FAILURES = 3`, but the count
  it checks already includes the attempt just added (autoflush), plus one (`own_sending.py`). So a lead whose email
  keeps failing temporarily is stopped after its second failed attempt. The fix counts the earlier failed
  attempts before adding the new one. It's the same in `own_sending.py` (campaign emails), `subsequences.py`
  (subsequence emails, also 3) and `own_social.py` (LinkedIn and Instagram, 4, which stopped at 3). The harness tests
  now expect three attempts: two leave the lead active, and the third stops it. Social sending has no harness test (it
  goes through Unipile, a paid service), so its one-line change is covered by the same pattern only.
- **Fewer passes in the panel** (T028): the first speed runs gave panel p95 0.63 s and 1.45 s. Now each pass covers
  several numbers:
  - emails by day and campaign together;
  - contacted and first contacts together;
  - replies, interested and out-of-office together.

  With a mailbox scope, reply events are first limited to leads the mailbox emailed. An event's email can only be one
  of theirs, so this changes no count. The Phase 4 analytics tests confirm their numbers are unchanged.
- **Out of scope, seen while checking**: `tests/test_apify_api.py::test_every_ticked_source_is_read_even_after_one_gave_enough`
  (lead intel, not the sending dashboard) now fails because its fixture posts are dated 2026-10-01 and the post age
  limit is 60 days, which 2026-11-30 crosses. This is a date-bound test, untouched here.

## Measured

- **Speed** (T028, `e2e\harness\perf_mailbox.py`):
  - Data: 100,000 sent emails over 30 days from 5 mailboxes, 3,000 replies with tagged conversations, 300 bounce
    notices, 500 unsubscribes, 500 failed sends, and 20,000 warm-up messages between 2 warming mailboxes.
  - Each view was timed 20 times, without HTTP. p95 in ms:

    | View | Before fewer passes | After (four runs) | Budget |
    |---|---|---|---|
    | Panel, busiest sending mailbox | 634, 1449 | 1252, 562, 502, 559 | 1000 |
    | Panel, warming mailbox | 354, 626 | 298, 235, 585, 358 | 1000 |
    | List with capacity summary | 82, 324 | 198, 76, 98, 111 | 2000 |

  - A profile of one panel load: about 370 ms of queries in all, the longest 104 ms (contacted and first contacts over
    20k emails). The one 1.25 s p95 came with the API, the dashboard and a harness run busy on the same machine. Three
    of the four runs after the change were within budget by about half.
- **Whole harness** (T033, 2026-11-30, one run per the short-runs rule): backend 204/204 (Phases 0–5) and browser
  40/40 (8 new). Report: `e2e\.state\runs\2026-11-30T18-11-12`.
- **Unit and frontend** (T029):
  - Backend unit: 920 passed, 3 failed. The failures:
    - The env-only `test_background.py` one, as in earlier phases.
    - `test_apify_api` (date-bound, see above).
    - `test_spintax.py::test_20_kb_is_fast`, which failed under harness load and on a cold start, then passed twice when
      idle. It's a timing test, and spintax is untouched here.
  - `test_warmup_status.py`: 7/7.
  - Frontend: 23/23, `tsc` and `eslint` clean.
- **Migrations** (T030): `test_migration_0051.py` takes the database to 0050 with seeded rows and back to head. 2/2.
