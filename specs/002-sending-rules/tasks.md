---
description: "Task list for Sending Rules (Phase 1)"
---

# Tasks: Sending Rules (Phase 1)

**Input**: Design documents from `specs/002-sending-rules/`
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Tests**: Required by the spec (FR-033): every story's E2E tests are written first and must fail before its code.
Pure helpers get backend unit tests first.

**Organization**: By user story (spec.md US1–US8). Every story depends on the Foundational phase; stories are
independent of each other, except that US3's unsubscribe writes to the list built in US2 (its tests then only check
that the lead stops and the link works; the list entry is checked once US2 is in).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: different files, no dependency on an unfinished task
- Paths relative to `C:\Users\RT\Desktop\Coldbrew\`; `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`

## Ground rules for every task

- Tests first: run the story's new E2E tests and see them fail before writing its code; then make them pass.
- Never touch the CheapSequencer code (`services/outreach.py`, `services/sending.py`, `routers/sending.py`,
  `routers/webhooks.py`, `routers/mailboxes.py`) or Coldbrew pages outside `app/config`, except the three small
  changes named in T020 (`REASON_LABEL`), T026 (Settings label) and T031 (`AuthGate` public path).
- Migrations use `models.TABLE_SCHEMA` / `OUTREACH_SCHEMA` (research R1), never a hard-coded schema.
- After changing backend code that the harness API serves, restart it (`e2e\harness.cmd restart api`, T006).
- No commits or pushes unless the user asks. Next.js stays 16.4.3.

---

## Phase 1: Setup

- [X] T001 Add `aiosmtpd==1.4.6` to `e2e/requirements-e2e.txt` with a comment (harness-only SMTP gate, research R14) and install it into `e2e/.venv`
- [X] T002 [P] Add the Phase 1 lead fixtures to `e2e/harness/fixtures.py` (quickstart table): `ana/ben/cy@acme.test` (one company, with `domain="acme.test"`), `freelancer1/2@gmail.com`, `nobody@bounce.test`, `slow@later.test`, each with an approved first email; add them to `MAILBOXES` as `lead` boxes except the `@bounce.test` one; give `bounce_for()` a `status` argument (default `"5.1.1"`) used in both the human text and the `Status:` line

---

## Phase 2: Foundational (Blocking Prerequisites)

**⚠️ CRITICAL**: No user story work starts until this phase is complete

### Spike first

- [X] T003 Spike the SMTP gate in `e2e/harness/smtp_gate.py`: an `aiosmtpd` SMTPS server on `127.0.0.1:3466` using `e2e/.state/certs/server.pem` + `server-key.pem`, AUTH LOGIN/PLAIN accepting any harness mailbox with `HARNESS_MAILBOX_PASSWORD`, `RCPT` answering `550 5.1.1 The email account that you tried to reach does not exist` for `@bounce.test` and `451 4.2.0 Try again later` for `@later.test`, and relaying every accepted message unchanged to `127.0.0.1:3025` (GreenMail SMTP) and nowhere else. Check from the harness venv with Python's default SSL context (strict, `SSL_CERT_FILE` set) that `smtplib.SMTP_SSL("127.0.0.1", 3466)` logs in, that `send_message` to `@bounce.test` raises `SMTPRecipientsRefused` with code 550, to `@later.test` with 451, and that a normal recipient's message lands in GreenMail. Record the outcome in `specs/002-sending-rules/research.md` R14 (fallback if implicit TLS or Python 3.14 fails: STARTTLS on the gate, or a minimal asyncio SMTP server in the same file)

### Harness

- [X] T004 Wire the gate into the harness: port `smtp_gate: 3466` in `PORTS` (`e2e/harness/settings.py`), the safety gate's local-port checks (`e2e/harness/safety.py`), start it as a harness process after GreenMail in `up` and stop it in `down`, and add it to `status` (`e2e/harness/services.py`, `e2e/harness/__main__.py`)
- [X] T005 [P] Extend `e2e/backend/conftest.py`: `add_sender(..., smtp_port=3465)` so bounce tests can use 3466; `make_campaign(..., rules=None, mailboxes=None)` passing the contract's `rules` / `mailboxes`; helpers `set_tags(api, sender_id, tags)`, `bounces(api)`, `blacklist(api)`, `attention(api, campaign_id)`; `ACME = ["ana", "ben", "cy"]`
- [X] T006 [P] Add `e2e\harness.cmd restart api|web|all` to `e2e/harness/__main__.py` (stop the PID from `pids.json`, start again with the saved settings; `web` rebuilds `.next-e2e`) and document it in `e2e/README.md`

### Schema and models

- [X] T007 Write migration `BE/migrations/versions/0046_eo_sending_rules.py` (data-model §1–6): campaign rule columns with the **server defaults for existing rows** (stop_* true, stop_company false, unsubscribe_link off, …), `eo_sender_accounts.tags`, new `eo_bounces`, `eo_exclusions` reason `unsubscribed` + `source`/`lead_id`/`sequence_id`, `eo_step_runs` status `bounced`, `eo_inbound_events` type `deferred`; downgrade reverses each. (The trigger change is its own migration in US1's T014, so US1's tests can fail first;
  data-model §8 therefore lands as `0047`.)
- [X] T008 Update `BE/models.py` to match T007: new columns on `Sequence`, `SenderAccount`, `Exclusion`, the `Bounce` model, widened check-constraint value lists (`EXCLUSION_REASONS`, step-run statuses, inbound types)
- [X] T009 Write `e2e/backend/test_migration_defaults.py`: after `up` (which runs migrations), a campaign row inserted the way 0045-era code did (no new columns given) reads stop_on_reply/bounce/unsubscribe true, stop_company false, send_priority followups, unsubscribe_link off, include_recipient_name false, empty mailbox selection; and the Phase 0 suite still passes unchanged (`e2e\harness.cmd test backend -k "not rules"`)

### Shared rules module (unit tests first)

- [X] T010 Write failing unit tests `BE/tests/test_own_rules.py` for: `company_domain()` (website domain wins; email domain otherwise; free-mail → None; `co.uk`-style suffixes), `address_keys()` (email, its domain and every parent domain; company domain), unsubscribe `make_token()`/`read_token()` (round trip, any changed character → None, constant-time compare, different keys don't verify), `normalize_schedule()` (old shape → per-day hours, new shape validated, start < end, ≥ 1 day), `capacity()` (per mailbox per day from hours and delay, capped by the mailbox's limit)
- [X] T011 Implement `BE/services/own_rules.py` (research R5, R8, R9, data-model §10) so T010 passes; add optional `unsubscribe_secret` to `BE/config.py` (empty → derived from `API_SECRET`) and document `UNSUBSCRIBE_SECRET=` in `BE/.env.example`

### API shape (storage only)

- [X] T012 In `BE/routers/campaigns.py`, accept and return `rules`, `mailboxes`, the per-day `schedule.hours` shape (old shape still accepted), plus `mailboxCount`, `capacity` and `attentionCount` (0 until US7) in `CampaignOut`, per contracts/api.md; `POST` uses the create defaults, `PUT` without `rules` keeps stored ones; mirror the types in `FE/lib/config-api.ts`. No sending behaviour changes yet.

**Checkpoint**: Gate works, migration applied in the harness, defaults proven, helpers tested, API stores the rules

---

## Phase 3: User Story 1 - Stop rules per campaign and company stop (Priority: P1) 🎯 MVP

**Goal**: Each campaign decides what stops a lead; a reply can stop the whole company in that campaign

**Independent Test**: `e2e\harness.cmd test backend -k stop_rules` passes; existing campaigns still stop on everything

- [X] T013 [US1] Write `e2e/backend/test_stop_rules.py` (US1 sc.1–8): acme ×3 with company stop on → replier `replied`, colleagues `company_replied`, no more email to any; company stop off → only replier stops; stop-on-reply off → reply recorded, follow-ups still go; stop-on-bounce off → bounce recorded, lead not stopped by the rule but never emailed (assert after US2; mark `xfail(strict=False)` until T024 with a reason); stop-on-unsubscribe off → still never emailed (same note, until T027); free-mail leads → nobody else stopped; two campaigns with different company settings; a campaign created without `rules` → all three stops on, company off — run and see them fail
- [X] T014 [US1] Write migration `BE/migrations/versions/0047_eo_stop_rules_trigger.py` replacing `eo_stop_enrollments_on_inbound` with the per-campaign version (data-model §8), schema from `OUTREACH_SCHEMA`; downgrade restores the 0036 body
- [X] T015 [US1] Implement company stop in `BE/services/own_sending.py` `read_inboxes` (after a `reply` event is stored: for each of the replier's campaigns with `stop_company`, stop other active/paused enrollments whose `company_domain` matches, `stop_reason='company_replied'`) and call the same function from `BE/services/own_social.py` `record_reply`
- [X] T016 [P] [US1] Add the "Stop rules" section (three switches + company switch, with the CheapSequencer wording) to new `FE/components/config/campaign-rules.tsx` and render it in `FE/components/config/campaign-editor.tsx` for email campaigns
- [X] T017 [US1] Write `e2e/browser/tests/campaign-rules.spec.ts` (first test): a manager turns company stop off and stop-on-reply off on a new campaign, saves, reloads, and sees both saved

**Checkpoint**: T013 passes (except the two notes waiting on US2), Phase 0 suite unchanged

---

## Phase 4: User Story 2 - Bounce list and blacklist (Priority: P1)

**Goal**: Hard bounces and unsubscribes are blocked across every campaign; both lists on the dashboard

**Independent Test**: `e2e\harness.cmd test backend -k lists` and `test browser --grep lists` pass

- [X] T018 [US2] Write `e2e/backend/test_lists.py` (US2 sc.1–8, FR-006–011): mailbox on gate port 3466 sends to `nobody@bounce.test` → step run `bounced`, bounce-list entry source `send_refused` with the 550 detail and the campaign, lead stopped `bounced`; `slow@later.test` → step run `failed`, retried, not listed; DSN `5.1.1` appended → listed `delivery_notice`; DSN `4.2.0` → event `deferred`, nothing stopped or listed; enrolling a bounced address → "On the bounce list"; an already-enrolled lead whose address is added to the bounce list by hand → never emailed (stopped `bounce_list`); unsubscribe reply → do-not-contact entry reason `unsubscribed` source `reply_classification`; manual domain entry `acme.test` blocks `ana@acme.test` and `x@eu.acme.test`; removing an entry lets the address enroll again; Sales can `GET` both lists but gets 403 on add/remove — run and see them fail
- [X] T019 [US2] DSN status in `BE/services/own_mail.py` `classify`: read `Status:` from the `message/delivery-status` part; `5.*` → `bounce`, `4.*` → `deferred`; no status → `bounce` (today's behaviour)
- [X] T020 [US2] Add `BounceRepo` (list with q/limit/offset, add, remove, `matcher()` over `address_keys`) and `ExclusionRepo.add_unsubscribe(address, source, lead_id, sequence_id)` (insert-if-absent, never downgrade an existing entry) to `BE/crud.py`; add `"unsubscribed": "unsubscribed"` to `REASON_LABEL`
- [X] T021 [US2] In `BE/services/own_sending.py` `send_due`: classify send exceptions (5xx recipient refusal / 5xx after RCPT → permanent; 4xx → today's retry; auth/connection → today's failure): permanent → step run `bounced` with the server's answer, an inbound `bounce` event with synthetic Message-ID and folder `send` (trigger applies the rule), and a bounce-list entry `send_refused`
- [X] T022 [US2] In `BE/services/own_sending.py`: check the bounce list (and do-not-contact) with `address_keys` before each send (stop `bounce_list` / `do_not_contact`), and in `enroll` (skip "On the bounce list")
- [X] T023 [US2] In `BE/services/own_sending.py` `read_inboxes`: a recorded `bounce` with a 5.x.x (or no) status adds a bounce-list entry `delivery_notice`; a recorded `unsubscribe` calls `add_unsubscribe(..., source="reply_classification")`
- [X] T024 [US2] New `BE/routers/bounces.py` (GET list, POST, DELETE; managers write) per contracts/api.md; include it in the protected router in `BE/main.py`; in `BE/routers/exclusions.py` return `source`, `campaign`, `lead` and accept reason `unsubscribed`; remove the `xfail` marks from T013 that waited on this
- [X] T025 [P] [US2] New dashboard page `FE/app/config/lists/page.tsx` with `FE/components/config/lists.tsx`: tabs "Bounce list" and "Blacklist" (columns from the reference §4, search, add email/domain, remove with named confirmation; read-only for Sales); "Lists" in the nav in `FE/components/config/shell.tsx`; API calls in `FE/lib/config-api.ts`
- [X] T026 [P] [US2] Show the "Unsubscribed" reason and the entry's source on Coldbrew's Settings do-not-contact list in `FE/components/settings/exclusions-settings.tsx` (label map only; FR-034)
- [X] T027 [US2] Write `e2e/browser/tests/lists.spec.ts`: a manager adds `blocked.example` as a domain on the Blacklist tab and sees it; removes it with confirmation; a Sales user sees both tabs and no add/remove controls

**Checkpoint**: T018 and T013 fully pass

---

## Phase 5: User Story 3 - One-click unsubscribe link (Priority: P1)

**Goal**: A per-lead link and one-click headers that unsubscribe without sign-in, safely

**Independent Test**: `e2e\harness.cmd test backend -k unsubscribe` and `test browser --grep unsubscribe` pass

- [X] T028 [US3] Write `e2e/backend/test_unsubscribe.py` (US3 sc.1–7): link on/all → body ends with `Unsubscribe: http://localhost:3100/unsubscribe/<token>`, headers `List-Unsubscribe` (https/http one-click URL + mailto) and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`; `first` → only email 1 has it; `off` → no link, mailto-only header; `POST` the one-click URL on the harness dashboard with body `List-Unsubscribe=One-Click` (as a mail provider would) → 200, lead stopped `unsubscribed`, do-not-contact entry source `unsubscribe_link`; `GET` the page → nothing recorded; second POST → 200, still one event and one entry; a token with one changed character → 404 "This link isn't valid." and nothing recorded; changing the link text after email 1 → email 2 has the new text and email 1's link still works — run and see them fail
- [X] T029 [US3] Link and headers in `BE/services/own_mail.py` `build_message` (new `Outgoing.unsubscribe_url`, `unsubscribe_text`): body suffix and both headers per contracts/email-and-unsubscribe.md; `BE/services/own_sending.py` `send_due` decides per email from the campaign's `unsubscribe_link` and builds the URL from `APP_URL` (else first `AUTHORIZED_URLS`) with `own_rules.make_token`
- [X] T030 [US3] New `BE/routers/unsubscribe.py`: `POST /unsubscribe/{token}` behind `require_api_secret` only (no sign-in), idempotent: inbound `unsubscribe` event (synthetic Message-ID, folder `link`) and `add_unsubscribe(..., source="unsubscribe_link")`; same 404 for every invalid case; include it in `BE/main.py` outside the signed-in router
- [X] T031 [P] [US3] Public pages: `FE/app/unsubscribe/[token]/page.tsx` (confirmation with an "Unsubscribe" button; no lead data) and `FE/app/unsubscribe/[token]/one-click/route.ts` (POST: forward server-side to `/api/v1/unsubscribe/{token}` with `X-Coldbrew-Secret`, as `app/api/v1/[...path]/route.ts` does; return 200/404 for mail providers, redirect the page to a "You're unsubscribed" state); add `"/unsubscribe"` to `PUBLIC` in `FE/components/auth-gate.tsx`
- [X] T032 [P] [US3] "Unsubscribe link" section in `FE/components/config/campaign-rules.tsx` (switch, which emails, link text, "Applies to emails not yet sent.")
- [X] T033 [US3] Write `e2e/browser/tests/unsubscribe.spec.ts`: after a send, open the link from the delivered email (read via the harness), see the confirmation, click Unsubscribe, see "You're unsubscribed"; an altered link shows "This link isn't valid."

**Checkpoint**: T028 passes; unsubscribes land on the shared do-not-contact list

---

## Phase 6: User Story 4 - Follow-ups first when capacity is short (Priority: P2)

**Goal**: The campaign's priority decides what goes first when not everything due can be sent

**Independent Test**: `e2e\harness.cmd test backend -k priority` passes

- [X] T034 [US4] Write `e2e/backend/test_priority.py` (US4 sc.1–4): one mailbox with 2 sends left today; 2 follow-ups and 3 first emails due (make due with `execute`, research R6 of Phase 0); `followups` → the 2 follow-ups go; `new_first` → 2 first emails go; enough capacity → all go; next day the waiting ones go in the same order and nothing is sent twice — run and see them fail
- [X] T035 [US4] Ranking in `BE/services/own_sending.py` `send_due` (research R3): per mailbox, due candidates ordered by `(rank, next_run_at)` from the campaign's `send_priority`, still one per pass with `FOR UPDATE SKIP LOCKED`
- [X] T036 [P] [US4] "Send priority" select in `FE/components/config/campaign-rules.tsx` with the reference's explanation text

**Checkpoint**: T034 passes; Phase 0 send tests unchanged

---

## Phase 7: User Story 5 - Campaign limits, per-day hours and send delay (Priority: P2)

**Goal**: Per-campaign daily limit, weekday hours and delay, with capacity shown

**Independent Test**: `e2e\harness.cmd test backend -k campaign_limits` passes; browser shows capacity

- [X] T037 [US5] Write `e2e/backend/test_campaign_limits.py` (US5 sc.1–6): daily limit 2 with room for 30 → 2 a day, follow-ups counted, mailbox limit still applies; Mon 08–12 / Tue 13–17 → sends only then, an outside send moves to the next open window; a day off → nothing; delay 30–40 → two sends from one mailbox ≥ 30 min apart (clock at real time, rows made due with `execute`); `capacity` in the campaign response matches the formula for 2 mailboxes; an old-shape campaign sends exactly as before — run and see them fail
- [X] T038 [US5] Per-day hours in `BE/services/own_mail.py` (`clean_schedule`, `in_window`, `next_send_time`) via `own_rules.normalize_schedule`
- [X] T039 [US5] In `BE/services/own_sending.py` `send_due`: drop candidates whose campaign has reached `daily_limit` today (UTC day, all steps); apply the chosen candidate's campaign `min/max_gap_minutes` (else the workspace's) for the gap check
- [X] T040 [US5] Compute `capacity` and `mailboxCount` in `BE/routers/campaigns.py` with `own_rules.capacity`
- [X] T041 [P] [US5] "Schedule" and "Limits" sections in `FE/components/config/campaign-rules.tsx` (per-weekday on/off + start/end, timezone, daily limit, min/max delay) with the capacity sentence ("Your send delay allows about N per inbox per day over …"), replacing the single window in `FE/components/config/campaign-editor.tsx`
- [X] T042 [US5] Add to `e2e/browser/tests/campaign-rules.spec.ts`: set Saturday off, delay 30–40 and a daily limit, save, reload, see them and the capacity sentence

**Checkpoint**: T037 passes; Phase 0 window tests unchanged

---

## Phase 8: User Story 6 - Mailbox tags and campaign mailboxes (Priority: P2)

**Goal**: Campaigns send only from their chosen mailboxes

**Independent Test**: `e2e\harness.cmd test backend -k mailbox_tags` and `test browser --grep tags` pass

- [X] T043 [US6] Write `e2e/backend/test_mailbox_tags.py` (US6 sc.1–6): A tagged x, B tagged y, campaign tag x → every lead on A, every email from A; tag B with x → new leads spread over A and B; tag x + C picked → A and C; selection matching nothing → enroll skips "No connected mailbox in this campaign" and start is 409; removing B's tag → B's leads keep threading from B, new leads only A; campaign with no selection → all mailboxes; Sales can't change tags (403) — run and see them fail
- [X] T044 [US6] Tags API in `BE/routers/senders.py`: `PATCH /senders/{id}/tags` (validation per data-model §2, managers), `tags` in `SenderOut`, `GET /senders?tag=`, `GET /sender-tags`
- [X] T045 [US6] Campaign mailboxes in `BE/services/own_sending.py`: `campaign_mailboxes(session, sequence)` (tags ∪ ids, connected, sending pool; empty selection = all) used by `pick_sender`/`enroll` (new skip reason when the campaign has a selection) and by the start check in `BE/routers/campaigns.py` (409 per contract)
- [X] T046 [P] [US6] Tags on mailboxes in `FE/components/config/sender-sheet.tsx` and `FE/components/config/mailbox-page.tsx` (tag input using `FE/components/tag-input.tsx`, tag chips, filter by tag)
- [X] T047 [P] [US6] "Email accounts" section in `FE/components/config/campaign-rules.tsx`: add by tag (any selected tag; "mailboxes tagged later join automatically") plus individually picked mailboxes; table Email / Tags / Status / Outbound per day
- [X] T048 [US6] Write `e2e/browser/tests/tags.spec.ts`: tag a mailbox on Sending accounts, choose that tag in a campaign's Email accounts, see the mailbox listed there

**Checkpoint**: T043 passes

---

## Phase 9: User Story 7 - Needs attention and the editing lock (Priority: P3)

**Goal**: What's blocking a campaign is listed; active campaigns can't be half-edited

**Independent Test**: `e2e\harness.cmd test backend -k attention` and `test browser --grep attention` pass

- [X] T049 [US7] Write `e2e/backend/test_attention_and_lock.py` (US7 sc.1–5): the campaign mailbox's saved SMTP password changed to a wrong one with `PUT /senders/{id}` → after a send attempt the item `mailbox_disconnected` and the lead's `failed_send` with the reason, and `attentionCount` on the list; a step using `{{title}}` for a lead with no title (and no fallback) → `missing_variable` with step and variable; an active enrollment due 25 h ago with its campaign at its daily limit → `overdue` reason `daily_limit`; fixing each (correct password + test, add fallback + resume, next day) → item gone after one pass; `PUT` with changed steps while active → 409 "Pause it to edit steps, settings or mailboxes."; `PUT` changing only the name while active → 200; enrolling while active → works — run and see them fail
- [X] T050 [US7] New `BE/services/attention.py` (research R11) and `GET /campaigns/{id}/attention` + `attentionCount` in `BE/routers/campaigns.py`
- [X] T051 [US7] Editing lock in `BE/routers/campaigns.py` `edit_campaign` (409 unless only `name` differs while active), keeping the existing "already-sent step" guard
- [X] T052 [P] [US7] `FE/components/config/attention-list.tsx` and a "Needs attention" tab on `FE/app/config/campaigns/[id]/page.tsx`; the count badge on `FE/app/config/campaigns/page.tsx`; the lock banner ("Pause it to edit steps, settings, inboxes, or variables. You can still enrol leads and rename it while it runs.") and disabled fields in `FE/components/config/campaign-editor.tsx`
- [X] T053 [US7] Write `e2e/browser/tests/attention.spec.ts`: a campaign with a disconnected mailbox shows a count on the list and the item in "Needs attention"; an active campaign's editor shows the lock banner and disabled step fields, and the name can still be changed

**Checkpoint**: T049 passes

---

## Phase 10: User Story 8 - Recipient name in To (Priority: P3)

**Goal**: Optional "First Last <address>" in the To field

**Independent Test**: `e2e\harness.cmd test backend -k recipient_name` passes

- [X] T054 [US8] Write `e2e/backend/test_recipient_name.py` (US8 sc.1–3): on → delivered `To` is `Mia Lopez <lead1@leads.test>`; a lead with no name → bare address; off (default) → bare address — run and see it fail
- [X] T055 [US8] `Outgoing.to_name` in `BE/services/own_mail.py` `build_message` (`formataddr`) and set it in `BE/services/own_sending.py` from `include_recipient_name`
- [X] T056 [P] [US8] "Include recipient name" switch in `FE/components/config/campaign-rules.tsx`

**Checkpoint**: all stories pass

---

## Phase 11: Polish & Cross-Cutting

- [X] T057 Run the whole harness suite 3 times in a row (`e2e\harness.cmd test`), all green both suites; record counts and times in `specs/002-sending-rules/research.md` ("Measured")
- [X] T058 Run `BE` `pytest` (same results as before + new unit tests) and `FE` `node --test "tests/*.test.mjs"`, `npx tsc --noEmit`, `npx eslint app/config components/config app/unsubscribe` (no new errors) (FR-034, SC-007)
- [X] T059 [P] Verify migrations both ways in the harness: `alembic downgrade 0045` then `upgrade head` with seeded data, rows intact and defaults as T009
- [X] T060 [P] Check the CheapSequencer files and Coldbrew pages outside `app/config` are unchanged except `components/settings/exclusions-settings.tsx` (T026), `components/auth-gate.tsx` (T031) and `crud.py` `REASON_LABEL` (T020): `git diff --stat` reviewed and listed in the final report
- [X] T061 [P] Update `e2e/README.md` (gate port 3466, new fixtures, restart command) and `specs/002-sending-rules/quickstart.md` with anything that changed while building
- [X] T062 Create the implementation PHR under `history/prompts/002-sending-rules/` and report SC-001…SC-007 to the user

---

## Dependencies & Execution Order

- **Setup (1)** → **Foundational (2)**: T003 spike first; T007 → T008 → T009; T010 → T011; T012 after T008, T011
- **Stories (3–10)** after Foundational, in priority order (P1: US1, US2, US3 → P2: US4, US5, US6 → P3: US7, US8)
  - US1 T013's two "never emailed" cases complete when US2 (T024) lands
  - US3's do-not-contact assertion needs US2's T020 (`add_unsubscribe`)
  - US4 and US5 both edit `send_due`: do US4 (T035) before US5 (T039)
  - US6's T045 edits `pick_sender`/`enroll`: after US2's T022 (same function)
  - `campaign-rules.tsx` is created in T016 and extended by T032, T036, T041, T047, T056 (same file: in that order)
- **Polish (11)** after the stories wanted

### Parallel opportunities

- T002 with T001; T005 and T006 with T004; T016 alongside T014–T015; T025 and T026 alongside T019–T024;
  T031 and T032 alongside T029–T030; T046 and T047 alongside T044–T045; T052 alongside T050–T051
- Within Polish: T059, T060, T061 together

## Parallel Example: User Story 2

```text
After T018 (tests, failing):
  backend: T019 → T020 → T021 → T022 → T023 → T024   (same modules: in order)
  frontend, in parallel: T025 (Lists page), T026 (Settings label)
then T027 (browser test)
```

## Implementation Strategy

1. Setup + Foundational (stop and report if the gate spike T003 fails both ways).
2. **MVP = US1 + US2 + US3** (all P1: the protective rules). Validate with the harness; show the user.
3. Then US4–US6 (P2), then US7–US8 (P3), each a stopping point.
4. If a new test exposes a bug in existing engine behaviour, keep it failing and report it; don't fix it silently.

## Notes

- 62 tasks; [P] = different files, no unfinished dependency
- No commits or pushes unless the user asks
