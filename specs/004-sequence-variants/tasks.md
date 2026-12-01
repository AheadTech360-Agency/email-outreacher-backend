---
description: "Task list for Sequence Variety and Follow-up Branches (Phase 3)"
---

# Tasks: Sequence Variety and Follow-up Branches (Phase 3)

**Input**: Design documents from `specs/004-sequence-variants/`

**Prerequisites**:
- [plan.md](./plan.md)
- [spec.md](./spec.md)
- [research.md](./research.md)
- [data-model.md](./data-model.md)
- [contracts/api.md](./contracts/api.md)
- [quickstart.md](./quickstart.md)

**Tests**: required by the spec (FR-023). Each story's E2E tests are written first and must be seen failing before its code is written. Pure helpers (spintax, the variant pick) get backend unit tests first.

**Organization**: by user story (spec.md US1–US4). Every story depends on the Foundational phase.
- US2 (variants) uses US1's spintax in each variant's text. Its tests use plain text, so US2 can run first if needed.
- US3 (subsequences) uses US1's spin for its bodies.
- US4 shows what US2 and US3 store.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: different files, no dependency on an unfinished task
- Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`

## Ground rules for every task

- **Tests first**: run the story's new E2E tests and see them fail before writing its code. Note any exception honestly in the PHR.
- **CheapSequencer stays untouched**: never edit `services/outreach.py`, `services/sending.py`, `routers/sending.py`, `routers/webhooks.py` or `routers/mailboxes.py`, nor Coldbrew's pages outside `app/config`.
- **Existing campaigns** (plain steps, no spintax groups, no subsequences) MUST keep sending byte-identical emails. T006 guards this from the start.
- **Migrations** use `models.TABLE_SCHEMA` / `OUTREACH_SCHEMA`.
- **Write files with the Write/Edit tools**, not heredocs, whenever they contain `\n` escapes or quotes. Heredoc escaping broke edits in Phases 1–2.
- **Restart after changes**: `e2e\harness.cmd restart api` after backend changes, `restart web` after frontend changes. Never edit backend code while a harness run is going: pytest imports it fresh.
- **No paid calls in the harness**: the stand-in tagger only.
- **No commits or pushes** unless the user asks. Next.js stays 16.4.3, and no new packages are added.

---

## Phase 1: Setup

- [X] T001 [P] Add the 40 bulk-test mailboxes:
  - `MANY_DOMAIN = "many.test"` and `MANY = [f"many{n:02}@many.test" for n in 1..40]` in `e2e/harness/fixtures.py`, added to `MAILBOXES` as `lead`.
  - `add_many_leads(n) -> list[str]` in `e2e/harness/seed.py`: approved leads, each with an email 1 (subject and body like `_first`) and its own company domain, with stable keys `many01…`. Call it only from tests that ask, so the shared seed is unchanged.
  - Then run `e2e\harness.cmd down` and `up`, because GreenMail learns new mailboxes only at start.
- [X] T002 [P] Add these helpers to `e2e/backend/conftest.py`:
  - `many_leads(n)`, which calls `seed.add_many_leads` and returns the keys. `lead_id`, `lead_says` and `start_campaign` must accept `many…` keys: extend the `fixtures.LEADS` lookup with the MANY specs.
  - `variants_step(texts, split="equal", weights=None, thread="new")`, which builds a `StepIn` with variants per contracts/api.md.
  - `add_subsequence(api, campaign_id, **fields)`, `subsequence_runs(campaign_id)` (SQL) and `sends_by_variant(campaign_id, step_order)` (SQL on `eo_step_runs`).
  - `fast_rules()`, which returns `{"minGapMinutes": 1, "maxGapMinutes": 1}` merged into the rules.
  - `four_mailboxes(api)`, which adds `send1`, `send2`, `spare1` and `spare2` as sending mailboxes.

---

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T003 Write migration `BE/migrations/versions/0049_eo_sequence_variants.py` per data-model.md:
  - `eo_sequence_steps.split` with its check.
  - The `eo_step_variants`, `eo_subsequences`, `eo_subsequence_steps` and `eo_subsequence_runs` tables, with checks, uniques and indexes.
  - New `eo_step_runs` columns: `variant_id`, `variant`, `subsequence_id`, `subsequence_step`, plus the `(step_id, variant_id)` index.
  - An upgrade note: count the existing steps whose subject or body already holds a `{…|…}` group, and log the number. Change nothing.
  - The downgrade drops all of the above. Drops of indexes use `if_exists`.
- [X] T004 Update `BE/models.py` to match T003:
  - `SequenceStep.split`.
  - New models `StepVariant`, `Subsequence`, `SubsequenceStep` and `SubsequenceRun`.
  - The new `StepRun` columns.
  - Constants `VARIANT_LETTERS`, `SUBSEQUENCE_TRIGGERS`, `TRIGGER_TAGS` and `RUN_STOP_REASONS`.
- [X] T005 Write `e2e/backend/test_migration_0049.py`:
  - At head, the new tables, columns and checks exist.
  - Two subsequence runs for the same subsequence and enrollment are refused.
  - `downgrade 0048` then `upgrade head` with seeded rows keeps step runs.

  See it fail first.
- [X] T006 [P] Write `e2e/backend/test_plain_campaign_unchanged.py`. It's a regression guard, so it must **pass before and after** this phase.
  - Set up a plain campaign. Include a body containing a lone `{`, a `{name}` placeholder and an `a|b` outside braces.
  - Send it to lead1 and lead2, with a follow-up.
  - Each delivered subject and body equals today's render, built in the test with `own_mail.render`. `eo_step_runs.variant` and `subsequence_id` are NULL.
- [X] T007 Create the skeletons:
  - `BE/services/subsequences.py` with a no-op `send_subsequences(session, live, now, deliver=smtp_send, rng=None) -> SubSummary(sent, stopped, waited)`.
  - `BE/routers/subsequences.py`: an empty `APIRouter`, included in `BE/main.py`.
  - Call `send_subsequences` right after `send_due` in `BE/jobs.py` `own_send` and in `e2e/harness/ticks.py` `_send`. Add `subsequences_sent` to the tick summary.

  Restart the API, and check that the Phase 0–2 suites still pass: `e2e\harness.cmd test backend`.

**Checkpoint**: the schema is in, the plain-campaign guard passes, and the existing suites are green.

---

## Phase 3: User Story 1 - Vary the wording with spintax (Priority: P1) 🎯 MVP

**Goal**: `{a|b}` picks one option per email; it's checked on save and previewed with a version count.

**Independent Test**: `e2e\harness.cmd test backend -k spintax` and `test browser -g spintax` pass.

- [X] T008 [P] [US1] Write `BE/tests/test_spintax.py` first. It covers:
  - a flat group
  - nested groups
  - `{{var}}` and `{{var|fallback}}` left whole next to a group
  - escapes `\{ \| \}`
  - a lone `{`, a `{name}` and a `}` left literal
  - an empty option `{a|}`
  - errors: an unclosed group with a `|`, an empty group, a stray `|` closing nothing, each with a position in the message
  - `versions()`: product and sum rules, cap 10,000
  - `spin()` with a seeded rng: deterministic, and every option reachable
  - 20 kB in under 50 ms
- [X] T009 [US1] Write `BE/services/spintax.py`: `SpintaxError`, `check(text) -> str | None`, `versions(text, cap=10_000)` and `spin(text, rng)`, per research R1. Check that T008 passes.
- [X] T010 [US1] Write `e2e/backend/test_spintax.py`, covering spec US1 sc.1–6 and FR-001–005, then run it and see it fail:
  - **30 MANY leads**: subject `{Hi|Hello|Hey} {{firstName}}`, body with a nested group. All three greetings appear across the received emails; none has a `{`, `|` or `}` left; each run's `subject`/`body` equals the received email.
  - **Saving is refused (422)** for an unclosed group, naming "Email 1".
  - **The preview** (`POST /enrollments/{id}/preview`) returns spun text. `POST /campaigns/spintax` returns `versions` and a `sample` for a valid text, and `valid:false` with an error for an invalid one.
  - **Escapes**: a body with `\{literal\}` arrives as `{literal}`.
- [X] T011 [P] [US1] Write the "spintax" block of `e2e/browser/tests/sequence-variety.spec.ts` (manager), then run it and see it fail:
  - Typing spintax in email 1's body shows "6 versions" and a sample.
  - Breaking a brace shows the error, and Save campaign is refused with the step named.
- [X] T012 [US1] Wire spintax into sending:
  - In `BE/services/own_sending.py` `send_due`, spin the step's (or the variant's) subject and body with `rng`, then `render`. Spin only when `spintax.versions(text) > 1`, so plain text takes exactly today's path.
  - In `BE/routers/campaigns.py`, the enrollment preview also spins.
- [X] T013 [US1] Update `BE/routers/campaigns.py`:
  - `_check_steps` refuses malformed spintax in a step's subject or body: "Email N: <error>".
  - Add `POST /campaigns/spintax` (`SpintaxIn{text, seed?}` → `{valid, error, versions, sample}`), with the read guard.

  Restart the API, and check that T010 passes.
- [X] T014 [US1] Build `FE/components/config/spintax-check.tsx`: a debounced call under a text field that shows "N versions" (or "10,000+") with one sample, or the error, plus a short "Use {Hi|Hello} to vary wording" hint. Add `checkSpintax` to `FE/lib/config-api.ts`, and use the component under each email step's subject and body in `FE/components/config/campaign-editor.tsx`. Run `restart web`, and check that T011 passes.

**Checkpoint**: US1 is green, and T006 still passes.

---

## Phase 4: User Story 2 - Test versions of a step (Priority: P1)

**Goal**: variants A–E per step with an equal or percent split. A lead keeps its variant, a variant can be paused while running, and the variant is recorded and shown.

**Independent Test**: `e2e\harness.cmd test backend -k variant` and `test browser -g variants` pass.

- [X] T015 [P] [US2] Write `BE/tests/test_variant_split.py` first, for `pick_variant(weights: dict[str,int], assigned: dict[str,int], paused: set[str]) -> str`. Cases:
  - Equal 2-way over 40 leads gives exactly 20/20.
  - 70/30 over 40 gives 28/12.
  - Ties go to the earlier letter.
  - Paused letters are skipped, and their weight goes to the others in proportion.
  - All paused raises `ValueError`.
  - A variant added later catches up to its share.
- [X] T016 [US2] Add `pick_variant` (research R2, deficit rule) to `BE/services/own_rules.py`. Check that T015 passes.
- [X] T017 [US2] Write `e2e/backend/test_variants.py`, covering spec US2 sc.1–9, FR-006–011 and SC-002, then run it and see it fail:
  - **Splits**: using `four_mailboxes` and `fast_rules`, equal A/B over 40 MANY leads gives 20/20 by `sends_by_variant`, and 70/30 gives 28/12.
  - **Received text**: each received email is exactly its variant's text.
  - **Retry**: a send made to fail (mailbox password broken via the senders API), then fixed and retried, keeps its variant.
  - **Pausing B**: while running (PATCH), the next 10 leads all get A.
  - **Validation**: pausing every variant gives 422; a 90% total gives 422; editing a variant's text while active gives 409; deleting a variant that was sent gives 409.
  - **Single variant**: behaves as a plain step (variant NULL on runs).
  - **`{{followUp}}` step**: with two variants wrapping it, each gets the stand-in follow-up inside its own wrapper.
  - **Labels**: Activity rows and inbox thread messages carry `variant` "A"/"B".
  - **Social campaigns**: refused with 422.
- [X] T018 [P] [US2] Write the "variants" block of `e2e/browser/tests/sequence-variety.spec.ts`, then run it and see it fail:
  - Add variant B to email 1 and save. The step header shows "2 variants · A 50% · B 50%".
  - Switch to percent with 70/30 and save.
  - On the running campaign, pause B from the step; the editor stays locked otherwise.
- [X] T019 [US2] Variants in `BE/routers/campaigns.py`:
  - `VariantIn`/`VariantOut` and `StepIn.split` / `StepIn.variants`, with validation per contracts (letters, count, weights, an active one, variables and spintax per variant, social refusal).
  - Save: upsert the rows by letter, mirror A into the step, delete the rows when one is left, and refuse to delete a used variant.
  - `CampaignOut.steps[].variants` with `sent` counts.
  - `_changes_beyond_name` compares the split and variants (letter, subject, body, weight), but **not** `paused`.
- [X] T020 [US2] Add `PATCH /campaigns/{id}/steps/{order}/variants/{letter}` (`require_manager`, allowed while active; 422 if it would leave none active) to `BE/routers/campaigns.py`.
- [X] T021 [US2] Variants in `BE/services/own_sending.py` `send_due`:
  - Before rendering, load the step's variants. If there are any, the variant is this enrollment's earliest run of the step with a `variant_id`, else `pick_variant` over the assigned counts per letter for this step.
  - The template is the variant's subject and body. A reply-threaded step keeps the `Re:` subject.
  - Set `variant_id` and `variant` on **every** `StepRun` written for that attempt: sent, failed, skipped (missing value), dry_run, and bounced (`_bounced_at_send` gains a `variant` argument).

  Restart the API, and check that T017's engine cases pass.
- [X] T022 [US2] Labels:
  - `ActivityOut.variant` (only when the step has more than one variant) in `BE/routers/campaigns.py` `/own-sending/activity`.
  - `variant` on thread messages in `BE/services/inbox.py` `get_conversation` and the router `Message` model in `BE/routers/inbox.py`.
- [X] T023 [US2] Build `FE/components/config/step-variants.tsx`:
  - Variant tabs A–E, each with a subject and body (with `SpintaxCheck`).
  - Add variant, remove (disabled once sent, with a tooltip), split Equal/Percent with number fields that must total 100, and pause/resume.
  - While active: read-only text, but pause/resume works.

  Use it in `FE/components/config/campaign-editor.tsx` for email steps, and add the types and `setVariantPaused` to `FE/lib/config-api.ts`. Run `restart web`, and check that T018 passes.
- [X] T024 [P] [US2] Show the variant letter as a small badge in `FE/components/config/activity-feed.tsx` and on sent messages in `FE/components/config/inbox/inbox-thread.tsx` ("Email 1 · B").

**Checkpoint**: US1 and US2 are green, and T006 still passes. This is the MVP: show the user.

---

## Phase 5: User Story 3 - Follow up automatically (Priority: P2)

**Goal**: subsequences started by a tag (person, or AI when opted in), finishing without a reply, or a phrase. They send threaded from the same mailbox, once per lead, and stop on reply, unsubscribe, bounce or a list.

**Independent Test**: `e2e\harness.cmd test backend -k subsequence` and `test browser -g subsequences` pass.

- [X] T025 [US3] Write `e2e/backend/test_subsequence_triggers.py`, covering spec US3 sc.1–3, 5, 6, 11, 12 and FR-013, 015 and 019, then run it and see it fail. Cases:
  - **Person tag**: a subsequence on Interested. `lead_says` reply, then a person `set_tag` interested, then `tick send`: one email.
  - **AI tags off**: with `aiTags` off, an `interested_reply` (stand-in AI tags it) starts nothing. When a person then sets Interested, it starts.
  - **AI tags on**: with `aiTags` on, the AI tag starts it.
  - **No reply**: the campaign completes, then the clock advances 7 days, then one email. A lead who replied during the 7 days gets nothing.
  - **Phrase** "next quarter": a reply containing "Next Quarter" starts it; one without it doesn't; "nextquarterly" doesn't (whole words).
  - **Once per lead**: the same trigger again starts no second run.
  - **Two subsequences, one lead**: both run once.
- [X] T026 [US3] Write `e2e/backend/test_subsequence_sending.py`, covering spec US3 sc.4 and 7–10, FR-014 and 016–018, and SC-003–004, then run it and see it fail. Cases:
  - **Threading** (3 emails with delays 0/2/3 days): in order and delays. Each arrives from `send1` (the lead's mailbox) with `Re: <thread subject>`, In-Reply-To = the thread's latest message, References including the first email, the persona signature, and spintax spun.
  - **Stops**: a reply after the start stops it (`replied`). `continueOnReply` keeps it. The phrase reply that started it doesn't stop it. Unsubscribe and bounce stop it.
  - **Lists**: on the do-not-contact or bounce list → stopped, nothing sent.
  - **Mailbox**: paused → it waits and sends after resume plus a test. Removed → `mailbox_removed`. At its daily limit → waits. Never from another mailbox (SC-004).
  - **Shared gap**: a mailbox that just sent a campaign step this tick doesn't also send a subsequence email.
  - **Campaign paused** → waits; resumed → continues.
  - **Labels**: the email shows in the Master Inbox thread (`subsequence` name) and in Activity.
  - **Usage**: `eo_sender_usage` +1.
- [X] T027 [P] [US3] Write the "subsequences" block of `e2e/browser/tests/sequence-variety.spec.ts`, then run it and see it fail:
  - The manager opens the campaign's Subsequences tab and adds "Booking link" (tag Interested, "AI tags too" ticked, one email). The list shows its trigger.
  - Then `lead-says lead1 interested` and `tick send --due`. The Master Inbox thread shows the email labelled "Booking link".
- [X] T028 [US3] Build `BE/routers/subsequences.py` per contracts:
  - Models `SubsequenceIn`/`SubsequenceOut`, with validation: trigger fields, 1–5 steps, delays 0–90, variables and spintax in bodies, at most 10, a name unique per campaign, email campaigns only.
  - GET/POST/PUT/DELETE and PATCH status.
  - The Phase 1 lock (content edits only while not active).
  - Delete refused once started.
  - `stats` counts from runs.
- [X] T029 [US3] Triggers in `BE/services/subsequences.py`:
  - `on_tag(session, conversation_id, tag, source, event_id=None)`: `source` is `auto` or `person`; `auto` only matches `ai_tags`.
  - `on_reply(session, enrollment, event_id, text)`: whole-word, case-insensitive phrase match.
  - `start(...)`: `ON CONFLICT DO NOTHING`, `next_run_at = now + step 1 delay`. Only active subsequences of active or paused campaigns qualify.

  Hook them into `BE/services/inbox.py`: `record_event` (auto), `tag_replies` (auto, after the guarded update succeeds), and `set_tag` (person). Hook `on_reply` into `BE/services/own_sending.py` `read_inboxes` for new `reply` events.
- [X] T030 [US3] Sending in `BE/services/subsequences.py` `send_subsequences` (research R3):
  1. Create the no-reply runs that are due.
  2. Take the due active runs in `next_run_at` order.
  3. Apply the wait and stop checks in order. They share the mailbox gap, daily limit and window helpers with `send_due`; factor them out in `BE/services/own_sending.py` without changing behaviour.
  4. Build the email: spin, render with the lead's values, persona signature, the campaign's unsubscribe link setting, `Re:` the thread subject, In-Reply-To and References.
  5. Send via `deliver`. Record a `StepRun` (`step_id` NULL, subsequence columns set), count usage, and advance or complete.
  6. Failures retry after an hour, and stop as `failed` after 3.

  Restart the API, and check that T025 and T026 pass.
- [X] T031 [US3] Labels: `subsequence` (name) on Activity rows (`BE/routers/campaigns.py`) and on thread messages (`BE/services/inbox.py`, `BE/routers/inbox.py`), with `step` as the subsequence email's order.
- [X] T032 [US3] Build `FE/components/config/subsequences.tsx`:
  - A list showing name, trigger, emails, status and stats, with pause/resume and delete (disabled once started).
  - An editor dialog: name, a trigger select (Tag / Finished without reply / Reply contains), a tag select with an "Also when the AI sets this tag" checkbox, a phrase field, "Keep going if they reply", and 1–5 emails with a delay and body (with `SpintaxCheck`), each field with a visible label.
  - While active: content read-only, pause/resume allowed.

  Add the Subsequences tab (email campaigns only) to `FE/app/config/campaigns/[id]/page.tsx`, and the calls to `FE/lib/config-api.ts`. Run `restart web`, and check that T027 passes.
- [X] T033 [P] [US3] Show the subsequence name label on Activity rows (`FE/components/config/activity-feed.tsx`) and on thread messages (`FE/components/config/inbox/inbox-thread.tsx`).

**Checkpoint**: US1–US3 are green, and T006 still passes.

---

## Phase 6: User Story 4 - See and manage variety and branches (Priority: P3)

**Goal**: the overview of variants and subsequences, read-only for Sales.

**Independent Test**: `e2e\harness.cmd test backend -k overview` and `test browser -g overview` pass.

- [X] T034 [US4] Write `e2e/backend/test_variety_overview.py`, then run it and see it fail:
  - `GET /campaigns/{id}` returns `stats.variants` per step with sent counts per letter.
  - Subsequences return `stats` (started, active, completed, stopped).
  - Sales get 403 on every variant and subsequence write (POST/PUT/PATCH/DELETE) and 200 on reads.
- [X] T035 [P] [US4] Write the "overview" block of `e2e/browser/tests/sequence-variety.spec.ts`: Sales see "2 variants · A 50% · B 50%" and the sent counts, and the Subsequences tab with stats, with no Add, Edit, Pause or Delete controls.
- [X] T036 [US4] Add `stats.variants` to the campaign output in `BE/routers/campaigns.py`, and run statistics for subsequences in `BE/routers/subsequences.py`. Restart the API, and check that T034 passes.
- [X] T037 [US4] Show the overview: the step header summary and sent counts per variant in `FE/components/config/step-variants.tsx`, and stats in `FE/components/config/subsequences.tsx`. Controls are hidden unless `canManage(me.role)`. Run `restart web`, and check that T035 passes.

**Checkpoint**: all stories are green.

---

## Phase 7: Polish & Cross-Cutting

- [X] T038 Speed check (plan Performance Goals). Write `e2e/harness/perf_subsequences.py`: 1,000 active runs in a throwaway workspace (the time is computed, but `live=False`-style delivery uses a no-op `deliver`), and time `send_subsequences` against a pass with none. The extra time must be under 200 ms. Record it in `specs/004-sequence-variants/research.md` under "Measured".
- [X] T039 Run the whole harness 3 times in a row (`e2e\harness.cmd test all`); every run must be green. Record the counts and times in research.md under "Measured".
- [X] T040 [P] Run these checks:
  - `BE` `pytest`: the Phase 2 baseline (874 passed, 1 env-only failure) plus the new unit tests.
  - `FE`: `node --test "tests/*.test.mjs"`, `npx tsc --noEmit` and `npx eslint app/config components/config lib/config-api.ts`.

  There must be no new errors.
- [X] T041 [P] Migrations both ways in the harness with seeded variants and subsequences: `alembic downgrade 0048`, then `upgrade head`. Step runs must be kept.
- [X] T042 [P] Review the changed files. CheapSequencer files and pages outside `app/config` must be unchanged. List the shared-file touches in the report.
- [X] T043 [P] Update `e2e/README.md` (MANY mailboxes, the new helpers, `subsequences_sent` in the tick output) and `specs/004-sequence-variants/quickstart.md` with anything that changed while building.
- [X] T044 Create the implementation PHR under `history/prompts/004-sequence-variants/`, and report SC-001…SC-006 to the user.

---

## Dependencies & Execution Order

- **Setup**: T001 (then harness down and up) and T002 can run in parallel.
- **Foundational**: T003 → T004 → T005. T006 can run in parallel. T007 comes after T004.
- **US1**: T008 → T009, and T010 + T011 (tests) → T012 → T013, then T014.
- **US2**: T015 → T016, and T017 + T018 (tests) → T019 → T020 → T021 → T022, then T023 and T024.
- **US3**: T025, T026 and T027 (tests) → T028 → T029 → T030 → T031, then T032 and T033.
- **US4**: after US2 and US3.
- **Shared files, edited in this order**:
  - `BE/services/own_sending.py`: T007 (via jobs/ticks only), T012, T021, T029 (read_inboxes hook), T030 (factoring).
  - `BE/routers/campaigns.py`: T012, T013, T019, T020, T022, T031, T036.
  - `BE/services/inbox.py`: T022, T029, T031.
  - `FE/components/config/campaign-editor.tsx`: T014, T023.
  - `e2e/browser/tests/sequence-variety.spec.ts`: T011, T018, T027, T035.
- **Polish**: after the stories wanted.

### Parallel opportunities

- T001 with T002.
- T006 with T003–T005.
- T008 with T010 and T011.
- T015 with T017 and T018.
- T024 with T023.
- T027 with T025 and T026.
- T033 with T032.
- In Polish, T040–T043 together.

## Parallel Example: User Story 2

```text
T015 (unit, fails) → T016
T017 + T018 (E2E, fail) → T019 → T020 → T021 → T022   (same backend files: in order)
frontend: T023, with T024 alongside
```

## Implementation Strategy

1. Setup and Foundational, with T006 (plain campaigns unchanged) green from the start.
2. **MVP = US1 + US2** (both P1): spintax and variants. Validate with the harness, then show the user.
3. Then US3 (subsequences), then US4 (overview), each a stopping point.
4. If a new test exposes a bug in existing engine behaviour, keep it failing and report it; don't fix it silently.

## Notes

- 44 tasks. [P] = different files, no unfinished dependency.
- Per story: Setup 2, Foundational 5, US1 7 (T008–T014), US2 10 (T015–T024), US3 9 (T025–T033), US4 4 (T034–T037), Polish 7.
- No commits or pushes unless the user asks.
