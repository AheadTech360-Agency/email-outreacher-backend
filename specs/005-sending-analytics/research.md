# Research: Sending Analytics (Phase 4)

**Feature**: `005-sending-analytics` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)

Every decision below rests on what Phases 1–3 record:

- `eo_step_runs`: `status` sent / bounced / failed / dry_run / skipped, plus `ran_at`, `sender_account_id`, `step_id`, `variant`, `subsequence_id` and `message_id`.
- `eo_inbound_events`: `type`, `received_at`, `enrollment_id`, `lead_id`, and `in_reply_to` (the first referenced Message-ID).
- `eo_conversations`: current `tag`, `tag_source`.
- `eo_exclusions`: reason `unsubscribed`, `source`, `lead_id`, `sequence_id`, `created_at`.
- `eo_enrollments`, `eo_subsequence_runs` and `eo_inbox_messages`.
- `eo_sender_accounts.provider`.
- `eo_sequences`: `schedule.timezone` and `created_by`.

Nothing is left as NEEDS CLARIFICATION.

---

## R1. Compute on read, no stored aggregates

- **Decision**: every view is a handful of SQL aggregates run when the page opens, in a new pure-ish `services/analytics.py` (one function per view). There is no nightly job, summary table or cache beyond the API's existing response cache.
- **Rationale**: the spec says numbers are as of page load (Assumptions). The volumes are well inside what Postgres aggregates in milliseconds: 100k sends per workspace (SC-002) is a few index range scans. Stored aggregates would need backfills and invalidation whenever a tag changes.
- **Indexes**: migration **0050** adds three indexes and nothing else:
  - `eo_step_runs (workspace_id, ran_at)`
  - `eo_inbound_events (workspace_id, received_at)`
  - `eo_exclusions (sequence_id, created_at)`

  The tasks measure SC-002 at 100k sends; more indexes are added only if it misses.
- **Alternatives rejected**:
  - A materialized view refreshed periodically: stale numbers, and a refresh job.
  - Counting in Python: needs too many rows moved.

## R2. The definitions (FR-004) as SQL

| Count | From |
|---|---|
| Sent | step runs with `status in ('sent','bounced')` (Phase 1 records a send refused for good as `bounced`, never `sent`), `ran_at` in range |
| Bounced | runs with `status = 'bounced'`, **plus** `sent` runs whose `message_id` equals a bounce event's `in_reply_to` (a later notice). An email counts once because a run is one email |
| Delivered | Sent − Bounced |
| Contacted | distinct enrollments' leads with a Sent run in range |
| Replied | distinct leads with an event `type = 'reply'` in range |
| Out of office | distinct leads with `type = 'auto_reply'` in range |
| Unsubscribed | distinct leads from `eo_exclusions` (reason `unsubscribed`, `lead_id`, `sequence_id`, `created_at` in range) ∪ events `type = 'unsubscribe'`. A lead already listed (no new row) still counts by their event |
| Interested / Not interested | replied leads (as above) whose conversation for that enrollment has `tag` = interested / not_interested |
| Enrolled | enrollments of the campaign |
| Queued | enrollments `status = 'active'` and `next_run_at is not null` |
| Complete % | enrollments `status in ('completed','stopped')` / Enrolled |
| Answered from the inbox | `eo_inbox_messages` kind `answer` in range (shown apart, never in Sent) |

- **Dry runs, retryable failures and skips** are never counted.
- **Shares**: the server returns counts only. The browser divides and shows "–" when the denominator is 0 (FR-005). That keeps one source of truth for the numbers.

## R3. Which email a reply belongs to (FR-007)

- **Decision**: a reply's email is the sent run whose `message_id` equals the event's `in_reply_to`. Phase 2's reader stores the first referenced Message-ID, which mail apps set to the message being answered. If there is none, it's the latest sent run of the same enrollment before `received_at`.
  - That run's `step_id` / `variant` / `subsequence_id` gets the reply.
  - A reply to an inbox answer goes to the run before that answer: the campaign email that started the thread.
- **SQL**: one `LEFT JOIN LATERAL`, with the exact match first and then the fallback by time, used by the step, variant and subsequence tables.

## R4. Days and hours

- **Days**: the dashboard and the campaign's daily charts use UTC days: `date_trunc('day', ts at time zone 'UTC')`. The day list comes from `generate_series`, so empty days show 0 (FR-002). "Last 7 days" means today and the 6 days before (Assumptions).
- **Hours**: sends by hour use the campaign's own zone: `extract(hour from ran_at at time zone <schedule.timezone>)`. The zone is read from `normalize_schedule`, the same place the sending window reads it. There are 24 buckets, always returned.
- **All time**: for a campaign, the range starts at its `created_at`.

## R5. Variants and subsequences (FR-008, FR-009)

- **Variants**: group Sent and Bounced runs of a step by `variant`. Replies and interested come by R3's attribution. Paused variants come from `eo_step_variants.paused`. Only steps that have variant rows are compared.
- **Subsequences**: counts from `eo_subsequence_runs` by status and `stop_reason`, plus their Sent runs (`subsequence_id`).
  - "Replies after start" counts distinct leads with a reply event after the run's `started_at`, the trigger excluded.
  - In the step table, each subsequence is its own row, named after it.

## R6. Tags view (FR-010)

- **Decision**: count conversations by `tag` and `tag_source`, where the conversation's `last_inbound_at` falls in the range, overall and per campaign.
- **Links**: each count links to `/config/inbox?view=all&tag=<tag>&campaignId=<id>`. The Master Inbox page reads those query parameters as its initial filters. This is a small Phase 2 page change, the only change outside the analytics files.

## R7. Campaign list (FR-011)

- **Decision**: `GET /campaigns` gains an `analytics` block per campaign with all-time Sent, Replies, Bounced, Complete % and `createdBy` (name). It's computed in one batch by `analytics.campaign_totals(session, ids)` with the R2 definitions.
- **Existing `stats` fields are left as they are.** Other parts of the dashboard read them, and they're lead-based. The list shows the new block, so the list and the campaign analytics agree (US5 sc.1).
- The steps, mailbox count and daily limit already exist on `CampaignOut`.

## R8. Charts without a new package

- **Decision**: three small components in `components/config/analytics/`:
  - `bar-chart.tsx`: grouped or stacked bars in SVG, with axis ticks and a hover tooltip.
  - `hour-chart.tsx`
  - `stat-tile.tsx`

  They use the dashboard's colour tokens. Each chart has an accessible table fallback (`<table>` with `sr-only`) so numbers are readable and testable.
- **Rationale**: Next.js stays 16.4.3 with no new packages (standing rule). The charts are simple: bars per day, bars per hour.

## R9. Access, API, harness

- **Access**: read guards only (`get_current_user`, `require_workspace_id`). Prospectors stay refused by `limit_prospectors`. Workspace isolation comes from filtering every query by `workspace_id` (FR-012).
- **API**: three endpoints under `/analytics` (contracts), plus the campaign-list block.
- **Harness**:
  - Tests build controlled scenarios: sends, a reply set, tags via `set_tag`, bounces via the SMTP gate and `bounce_for`, unsubscribes, variants, and a subsequence.
  - They assert exact numbers.
  - **Changed while building**: the API counts days by its own real clock, while send passes and the leads' answers
    carry the test clock's time. So moving the clock forward doesn't make old activity. Instead:
    - Each scenario starts at 10:00 UTC tomorrow (`pin_morning`), so its activity falls on one day at known hours.
    - `align_days` (also `e2e\harness.cmd align-days` for the browser suite) moves what was stamped after the real
      today back by whole days, so hours of day are kept.
    - Old activity is made by `backdate(days)`, which moves every time analytics reads, campaign creation included.
    - A scenario spanning several test-clock days is read with "30d" rather than "all": once moved back, its first
      day falls before the campaign's real creation date.
- **Speed**: `e2e/harness/perf_analytics.py` seeds 100k runs in a throwaway workspace and times the three endpoints (SC-002: under 2 s).

## R10. Decided while building

- **A bounce belongs to the day the email was sent**, in totals, campaign rows and the daily chart. A bounce notice
  can come days later; counting it on the send's day keeps Delivered (Sent − Bounced) from going negative in a range.
- **Several counts per pass**: each view counts Sent and Bounced (and replies with their tags) in one query with
  `count(*) filter (...)`, rather than one query per number. This took the campaign view at 100k sends from a p95 of
  1.0–1.8 s to about 0.5 s.
- **The Tags view counts archived conversations too.** The Master Inbox hides archived ones until "Archived" is
  ticked, and its list isn't limited to the range. So a link from the Tags view can show fewer (archived) or more
  (older) conversations than the count. The inbox's API is unchanged (FR-013); noted as a known gap.

## Measured

- **Speed** (T032, `e2e\harness\perf_analytics.py`):
  - Data: 100,000 sent emails over 30 days, 3,000 replies with tagged conversations, 300 bounce notices and 500
    unsubscribes, across 5 campaigns and 4 mailboxes. Each view's service function was timed 20 times, without HTTP.
  - Results, before and after the one-pass counting:

    | View | p95 before | p95 after (two runs) | Budget |
    |---|---|---|---|
    | Dashboard, 30 days | 0.89–1.05 s | 0.66 s, 0.74 s | 2 s |
    | Campaign, all time | 0.99–1.85 s | 0.56 s, 0.52 s | 2 s |
    | Tags, 30 days | 16–20 ms | 21 ms, 19 ms | 1 s |

  - The fallback index from the plan's Risks wasn't needed.
- **Unit and frontend** (T034):
  - Backend unit: 913 passed, 1 failed. The failure is the env-only one from earlier phases
    (`test_background.py::test_the_worker_runs_the_endpoint_as_its_starter_and_past_the_guards`, 503
    "APOLLO_API_KEY is not set" from the local `.env`). The 9 new range tests pass.
  - Frontend: 23/23, `tsc` and `eslint` clean.
- **Whole harness** (T033), 182 backend and 32 browser tests per run:

  | Series | Run | Backend | Browser |
  |---|---|---|---|
  | 1 | 1 | 182/182 | 32/32 |
  | 1 | 2 | 182/182 | 29 passed, 1 failed, 2 skipped |
  | 1 | 3 | 182/182 | 32/32 |
  | 2 (after the browser fix) | 1 | 182/182 | 32/32 |
  | 2 | 2 | 181 passed, 1 failed | 32/32 |
  | 2 | 3 | 181 passed, 1 failed | 32/32 |

  - Series 1, run 2: the "variant comparison" browser test checked for the follow-up after one 16-minute step. The
    follow-up waits for its mailbox's gap after the last send, so it hadn't gone yet. The test now steps up to 8 times
    until it goes. It then passed 4 suites in a row.
  - Series 2, runs 2 and 3: one Phase 3 subsequence test failed in each, a different one each time
    (`test_subsequence_sending.py::test_a_reply_after_it_started_stops_it_unless_it_keeps_going` and
    `test_subsequence_triggers.py::test_finishing_without_a_reply_starts_it_after_its_delay`). In both, the
    subsequence run existed but its email wasn't in the lead's mailbox when checked.
  - **Ruled out**: the hour of day (both tests passed 18/18, started at 9 UTC times from 21:00 to 23:58), the daily
    limit, mail server errors (none at the failure times), and a second sender (the harness has none). Alone, the
    two tests passed 6/6, and their files 3/3 in suite order.
  - **Not found**: the cause. Both asserts now print the clock, the last send pass, the run (status, next send, step)
    and the lead's step runs with any send error (`subsequence_story` in `conftest.py`), so a repeat shows why.
  - **Final run** (2026-11-30): backend 182/182. The browser suite was cut by the laptop going to sleep ("Button or
    Lid" in the Windows power log, 10:30 to 15:21 local), which the harness's keep-awake can't block: 2 tests failed
    at that moment (`ERR_NETWORK_IO_SUSPENDED`, and a timeout over the sleep). Rerun right after: browser 32/32.
  - Every analytics test passed in all 6 runs. With the user's agreement (2026-11-30), T033 closes on these 6 runs
    plus one final run, instead of a fresh 3-in-a-row. The two flakes are a known Phase 3 issue.
- **Charts**: series colours were checked with the dataviz palette validator. Light mode uses the dashboard's
  `--chart-1/2/3/5`, which pass. Their contrast against the sheet is under 3:1, so every chart has a table, on screen
  on request. Dark mode uses `#8b5cf6, #0891b2, #d97706, #e11d48`: the dashboard's dark chart tokens failed the
  lightness band and colour-blind separation, so these are set inside the chart component only, and the global
  tokens are unchanged.
