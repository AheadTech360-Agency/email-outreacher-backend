# Research: Sequence Variety and Follow-up Branches (Phase 3)

**Feature**: `004-sequence-variants` | **Date**: 2026-11-27 | **Spec**: [spec.md](spec.md)

Every decision below rests on reading the engine as it stands after Phase 2:

- `services/own_sending.send_due`: how it renders a step, how it records a `StepRun`, and how it completes an enrollment.
- `services/own_mail.render` / `build_message`.
- `routers/campaigns.py`: steps are kept by id and edited in place, and `_changes_beyond_name` is the edit lock.
- `services/inbox.py`: conversations, tags, `record_event`, `tag_replies`, `set_tag`.

Nothing is left as NEEDS CLARIFICATION. The one product question, which tags start a subsequence, was settled as option C (FR-019).

---

## R1. Spintax: syntax, order, and keeping today's text unchanged

- **Decision**: a new pure module, `services/spintax.py`, with three functions:
  - `parse(text) -> Node | SpintaxError`
  - `spin(text, rng) -> str`
  - `versions(text, cap=10_000) -> int`

  The grammar:
  - A group is `{option|option|…}` with **at least one top-level `|`**.
  - `{{name}}` / `{{name|fallback}}` variable tokens are skipped whole.
  - `\{ \| \}` are literal characters.
  - A lone `{` or `}` that forms no group is literal text.
  - The only error is a `{` that contains a `|` at its own level but is never closed. `{}`, a stray `|` and a lone
    brace are plain text, by the same rule that keeps existing text unchanged (settled while building; see R7).
- **Order at send time**: pick the variant (R2), then `spin` the template, then `render` the `{{variables}}`.
  - Spinning before the variables means a lead's own data (a company named "A|B") is never read as spintax.
  - What is sent and recorded is the final text (FR-004).
- **Why a group needs a `|`**: existing steps may contain braces in plain text, such as a code or a placeholder like `{name}`. With this rule, their bytes never change (FR-021, SC-006). The only text that would change is a literal `{a|b}`; none exists in the harness seed, and the risk is noted in the plan.
- **Randomness**: `send_due` already takes `rng`, so spintax uses the same one. Picks are fresh per email (Assumptions).
- **Where it's checked**:
  - Saving a campaign or subsequence: `_check_steps` gets a spintax check next to `unknown_variables`.
  - The editor preview uses a small endpoint that returns validity, a sample and the version count (contracts).

  There is one parser, on the server; the browser never re-implements it.
- **Alternatives rejected**:
  - A Jinja-style template engine: a new dependency for one grammar.
  - Client-side spintax: two parsers that would drift.

## R2. Variants: storage, the split, and stickiness

- **Decision**:
  - A new table, **`eo_step_variants`** (step, letter A–E, subject, body, weight, paused), plus **`eo_sequence_steps.split`** (`equal` | `percent`).
  - **A step without variant rows is today's single implicit variant**, and uses its own `subject`/`body`. A step with two or more variants keeps one row per variant, and variant A's text is mirrored into the step's `subject`/`body`. That way the editor list, LinkedIn code, attention checks and anything else reading a step's text keep working.
  - Removing variants down to one deletes the rows; the step is plain again.
- **The split is deterministic, by deficit**: when a lead first reaches a multi-variant step, it gets the active variant furthest below its target share. The rule is `argmax(weight_v × (n+1) − assigned_v)`, where `assigned_v` counts the leads already given variant v at that step and ties go to the earlier letter. An equal split means weight 1 each.
  - The shares then match the split exactly up to rounding, so SC-002's tolerance is met with no flaky tests.
  - Paused variants are left out, so their weight goes to the rest in proportion (FR-007).
- **Stickiness**: the variant is recorded on every `StepRun` (`variant_id`, `variant` letter), including failed and skipped attempts. A lead's variant for a step is the variant on its earliest run with one. A retry finds it and keeps it (FR-008), and no extra assignment table is needed.
- **Where it lives in `send_due`**: just before `render` (`own_sending.py` around line 474). For a reply-threaded step the subject stays `Re: <first subject>` as today, and only the body comes from the variant. The variant's subject is used only for `new`-thread steps, which matches how a single step behaves today.
- **Lock**: `_changes_beyond_name` also compares the variants (text, letters, weights, split). Pausing or resuming a variant has its own endpoint that the lock doesn't block (FR-010).
- **No deleting a used variant**: one that has a `sent` step run is refused with "Pause it instead" (FR-010).
- **`{{followUp}}` steps**: each variant's body may contain `{{followUp}}`. The AI text is still written once per lead and step, and the variant only wraps it (US2 sc.9).
- **Alternatives rejected**:
  - Weighted random: correct on average, but a 40-lead test can flake.
  - Hashing the lead id: sticky, but ignores pauses and can't keep proportions.
  - A separate assignment table: duplicates what step runs already record.

## R3. Subsequences: data and sending

- **Decision**: three tables.
  - **`eo_subsequences`** (campaign, name, trigger, tag, `ai_tags`, phrase, `continue_on_reply`, status, position). The first step's `delay_days` is the delay from the trigger (for "no reply", from the campaign's last email).
  - **`eo_subsequence_steps`** (order, delay_days, body). There is no subject: they always answer in the thread with `Re: <thread subject>`.
  - **`eo_subsequence_runs`** (subsequence, enrollment, lead, trigger event, status `active|completed|stopped`, stop_reason, next step, next_run_at, started_at), with unique (subsequence, enrollment) for FR-015.
- **Sends are `StepRun`s**: subsequence emails are recorded as `eo_step_runs` with `step_id NULL`, plus new nullable `subsequence_id` and `subsequence_step` columns. That buys four things:
  - the Master Inbox thread and Activity show them with no new reading code, only labels;
  - `_match` finds replies to them by Message-ID;
  - the mailbox's usage is counted the same way;
  - the campaign's daily limit counts them as the campaign's emails.

  Phase 1 queries keyed on `step_id` (removed-step check, attention, priority) are unaffected because `step_id` is NULL.
- **The scheduler**: a new function, `send_subsequences(session, live, now, deliver, rng)`. It runs in the same tick right after `send_due`, from `jobs.own_send` and the harness's `ticks._send`. For each due run:
  1. **Wait**: the campaign or subsequence is paused or archived, the mailbox is paused or failed, or it's outside the window.
  2. **Wait**: the mailbox is at its daily limit, or sent within its gap. This counts what `send_due` just sent, so it's still at most one email per mailbox per gap.
  3. **Stop**:
     - the enrollment's mailbox was removed;
     - the address is on the do-not-contact list or the bounce list;
     - a stop event happened: a reply, unsubscribe or bounce from the lead after `started_at` that isn't the trigger event. Replies are ignored when `continue_on_reply` is set.
  4. **Send**: build the email as an inbox answer does, with In-Reply-To set to the latest message in the thread (the lead's, else ours) and References set to the thread chain. Add the persona signature and the campaign's unsubscribe link setting. Then record the `StepRun`, count usage, and move to the next step or complete.
- **Alternatives rejected**:
  - Subsequence runs as extra `eo_enrollments`: the unique (sequence, lead) constraint, the stop trigger and every engine query would need to learn about them.
  - A separate send log: it would have to be added to the inbox, Activity and `_match`.

## R4. Triggers

- **Tag** (FR-019, option C): one function, `subsequences.on_tag(session, conversation, tag, source, event_id)`, is called wherever a conversation's tag is set:
  - `inbox.set_tag` (a person);
  - `inbox.record_event` (automatic Neutral, Out of office);
  - `inbox.tag_replies` (AI);
  - `inbox.unsubscribe` (Unsubscribe is not a trigger tag, so it does nothing).

  A source of `auto` starts only subsequences with `ai_tags = true`. A person's tag starts any whose tag matches. Runs start with `next_run_at = now + delay` (0 = the next tick in the window).
- **Phrase**: in `read_inboxes`, for each new `reply` event, match the lead's own words (`full_text().body`) against each active phrase subsequence of the enrollment's campaign. The pattern is `\b<phrase>\b`, case-insensitive, with internal whitespace flexible.
- **Finished without reply**: in `send_subsequences`, find the eligible enrollments:
  - the campaign's enrollments are `completed`;
  - the last `sent` run is older than the subsequence's delay;
  - there's no `reply`/`unsubscribe` event for the enrollment;
  - there's no run yet.

  Create the run and send in the same pass. Stopped enrollments never qualify (edge case).
- **Once per lead**: insert the run with `ON CONFLICT DO NOTHING` on (subsequence, enrollment) (FR-015). Two different subsequences can both run (US3 sc.6).
- **The trigger event**: a run records the event that started it (the reply), so that reply never stops it (FR-016).

## R5. Editing, access, and what's shown

- **Variants**: they travel inside the campaign body, as `steps[].variants` and `steps[].split`. One save writes all steps (contracts). Sales get 403 on every write, as campaign setup does today.
- **Subsequences**: their own endpoints under `/campaigns/{id}/subsequences`.
  - Content edits are locked while the campaign is active, as steps are.
  - Pause and resume work any time.
  - Deleting one that has runs is refused; pause it instead.
- **Labels**:
  - Activity rows and inbox thread messages get `variant` (letter, only when the step has more than one) and `subsequence` (name).
  - Campaign `stats` gains per-step variant counts and per-subsequence started/finished counts for US4.
- **Social campaigns**: `_check_steps` refuses variants, spintax groups and subsequences on LinkedIn and Instagram campaigns (FR-022).

## R6. Harness additions

- **40 leads** for the split test:
  - `fixtures.MANY = [f"many{n:02}@many.test" …]`: 40 mailboxes in GreenMail, which needs `down`/`up` once.
  - A seed helper adds them as approved leads only when a test asks, so the shared seed and the Phase 0–2 tests are untouched.
  - The campaign uses `minGapMinutes = maxGapMinutes = 1` and four sending mailboxes, so 40 sends take about 10 passes.
- **Spintax test**: 30 leads. All three options appear with overwhelming probability (a miss is about 2 × 10⁻⁵), and no harness rng seeding is needed.
- **Subsequence tests**: use `lead_says` (Phase 2) for tags and phrases, `set_tag` for a person's tag, and the stand-in AI for `ai_tags`. "No reply" uses the test clock: complete the campaign, then advance the delay.
- **Speed**: the backend suite is now 16–23 min. The new suites reuse `fresh`; parallel workers remain a separate improvement.

## Decisions made while building

- **R7. What counts as a spintax mistake.** Only a group that has options (a `|` at its own level) and is never
  closed. `{}`, a stray `|` and a lone brace are plain text. A stricter rule would have made existing steps with such
  characters unsaveable.
- **R8. The tag a reply ends with.** A real reply is first tagged Neutral (Phase 2), then by the AI. Subsequences on an
  automatic tag start from the tag the reply **ends** with, after the tagging pass, never from the provisional
  Neutral. An Out-of-office tag starts them as soon as it is recorded.
- **R9. When a run starts.** A run's start is "now, but never before the thread's latest answer", the same rule as
  Phase 2's answers. A person tags on our clock, and a reply is filed under the lead's Date header. Without the rule, the
  reply that led to the tag would look like a reply after the start and stop the run at once.
- **R10. A mailbox decided once per pass.** `send_subsequences` checks each mailbox once per pass (paused, full, in its
  gap, sent this pass). Runs for a mailbox that can't send wait without further queries. Stop checks (a reply, a list,
  a removed mailbox) run for the runs whose mailbox can send. This took 1,000 due runs from about one query batch per
  run to a 56 ms pass overhead.
- **R11. Subsequences are locked while the campaign runs**, like its steps (Phase 1 lock). Pausing or resuming one
  works any time. Tests add subsequences while the campaign is a draft.
- **R12. Dry run.** With `OWN_SENDING_LIVE` off, subsequence emails wait. They aren't logged as dry runs; campaign
  steps keep their dry-run log as before.
- **Editor note.** The variable chips insert into a plain step's fields, not into a variant's. Variables in variants
  are typed by hand (`{{firstName}}`). This is a known gap, left small on purpose.

## Measured

- **Subsequence pass speed** (T038, `e2e\harness\perf_subsequences.py`, 1,000 due runs, delivery stubbed, 10 passes):
  - empty pass: 22 ms median
  - busy pass: 78 ms median
  - extra: **56 ms** (budget 200 ms)
- **Unit and frontend** (T040):
  - Backend unit: 901 passed, 1 failed. The failure is the same env-only one as in Phase 2:
    `test_background.py::test_the_worker_runs_the_endpoint_as_its_starter_and_past_the_guards`, which gets 503
    "APOLLO_API_KEY is not set" from the local `.env`.
  - Frontend: 23/23, `tsc` and `eslint` clean.
- **New suites**: backend 37 (migration 3, plain guard 1, spintax 5, variants 10, subsequence triggers 5, subsequence
  sending 9, overview 2) plus 20 unit tests (spintax 14, split 6). Browser: 4.
- **Tests first**: each story's new tests were run before its code and failed (5/5, one per file). The migration test
  caught a real bug: the trigger-fields check let a NULL tag through, because a NULL check result passes in Postgres.
  It was fixed with `coalesce`.
- **Whole harness, 3 runs in a row** (T039, `e2e\harness.cmd test all`, 2026-11-29), all green:

  | Run | Backend | Browser | Total time |
  |---|---|---|---|
  | 1 | 168 passed (23m18s) | 26 passed (4m47s) | 1,693 s |
  | 2 | 168 passed (22m01s) | 26 passed (4m43s) | 1,613 s |
  | 3 | 168 passed (21m57s) | 26 passed (4m45s) | 1,611 s |

  Earlier batches weren't green. Each failure was in a test, not in the product, and each was fixed before this batch:
  - **Daily limit across UTC midnight** (`test_a_full_mailbox_waits_for_the_next_day`): daily limits count UTC days, so
    a run near midnight crossed into a day with a free mailbox. The test now starts at 10:00 UTC tomorrow.
  - **Two leads due at different times** (`test_one_mailbox_sends_one_email_per_gap_across_steps_and_subsequences`,
    and the setup of `browser/tests/inbox.spec.ts`): each send time is spread over 60% of the rest of the day's window,
    so just after UTC midnight the second lead can be due hours after the first. The backend test now makes lead2's
    follow-up due with SQL, as the other gap tests do. The inbox setup jumps to the next due send, then past the
    mailbox gap, in turn. An earlier note blamed one browser failure on the machine sleeping; it was this.
  - **Hangs of hours**: Windows put the machine to sleep mid-run (System log, Kernel-Power 42), and a mail or database
    connection stalled until it woke. The runs now keep Windows awake while they run (`SetThreadExecutionState`, nothing
    changed in the power settings).
