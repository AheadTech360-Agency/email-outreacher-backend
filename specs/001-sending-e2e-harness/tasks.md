---
description: "Task list for the Sending Dashboard E2E Test Harness (Phase 0)"
---

# Tasks: Sending Dashboard E2E Test Harness (Phase 0)

**Input**: Design documents from `specs/001-sending-e2e-harness/`
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Tests**: This feature's deliverable *is* test infrastructure and test suites, so suite files are implementation
tasks. The backend app change gets its unit tests written first (T008 before T009).

**Organization**: Grouped by user story (spec.md). US1 is the environment itself, so US2–US5 depend on US1 being
runnable, but not on each other.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: US1–US6 from spec.md
- Paths are relative to the repo root `C:\Users\RT\Desktop\Coldbrew\`

## Ground rules for every task

- Never read or write `email-outreacher-backend-master/.env` or `email-outreacher-master/.env.local`.
- Every harness Python process runs with its working directory `e2e/` and imports the backend from
  `email-outreacher-backend-master/` by path (research R8).
- Pin every external version exactly (Docker image tag, npm package, CLI). Pick the latest release that is at least
  two weeks old and record it in `research.md`.
- Nothing is committed or pushed unless the user asks.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: The `e2e/` folder skeleton and its dependency files

- [X] T001 Create the `e2e/` skeleton from plan.md (`harness/`, `backend/`, `browser/tests/`, `supabase/`) with empty `harness/__init__.py`, and `e2e/.gitignore` listing `.venv/`, `.state/`, `browser/node_modules/`, `browser/test-results/`, `browser/playwright-report/`
- [X] T002 [P] Create `e2e/requirements-e2e.txt` with `-r ../email-outreacher-backend-master/requirements-dev.txt` plus pinned `cryptography` (same major as pulled in by `pyjwt[crypto]`) and `pytest-timeout`
- [X] T003 [P] Create `e2e/harness.cmd`: create `e2e\.venv` with `py -3.14 -m venv` if it is missing and install `requirements-e2e.txt`; then `cd /d %~dp0` and run `.venv\Scripts\python -m harness %*`, passing the exit code through
- [X] T004 [P] Create `e2e/browser/package.json` (private, `"type": "module"`, scripts `test`, `install-browsers`) with an exact `@playwright/test` version; run `npm install` there to make `e2e/browser/package-lock.json`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The two risky external behaviours proven first, the two app changes, and the shared harness modules every story uses

**⚠️ CRITICAL**: No user story work starts until this phase is complete

### Spikes (do first: they can change the design)

- [X] T005 Spike Supabase local Auth signing: write `e2e/supabase/config.toml` (project_id `coldbrew-e2e`, API port 55421, DB port 55422, Studio/Realtime/Storage/imgproxy/edge runtime/analytics/email catcher off), generate an ES256 signing key with the pinned Supabase CLI (`npx supabase@<ver> gen signing-key`) into `e2e/.state/supabase/signing_keys.json`, and point Auth at it. Start it with `npx supabase@<ver> start --workdir e2e`, create a user, sign in, and check the access token passes `services.auth.verify()` against `http://127.0.0.1:55421/auth/v1/.well-known/jwks.json`. Record the CLI version, the exact config keys and the outcome in `specs/001-sending-e2e-harness/research.md` R2 (if it can't be made to work, stop and report to the user)
- [X] T006 Spike GreenMail TLS: write `e2e/docker-compose.yml` with a pinned `greenmail/standalone` tag, ports 3025/3143/3465/3993 and admin API on host 8180, users from data-model §2, and the server keystore mounted from `e2e/.state/certs/`. Make a throw-away CA and `localhost`/`127.0.0.1` cert by hand, start it, and confirm Python's `ssl.create_default_context()` with `SSL_CERT_FILE` set can log in over SMTPS 3465 and IMAPS 3993, that mail to an unknown `@leads.test` address is accepted and stored locally, that IMAP `APPEND` with a date works, and whether the admin API can purge mail. Record the image tag, keystore property names and findings in `research.md` R1/R5 (fallback if keystore options fail: TLS proxy container, per plan risks)

### App changes (contracts/product-changes.md)

- [X] T007 [P] Add `/.next-e2e/` to `email-outreacher-master/.gitignore` and set `distDir: process.env.NEXT_DIST_DIR || ".next"` with a one-line comment in `email-outreacher-master/next.config.ts`; confirm `npx tsc --noEmit` shows no new errors
- [X] T008 Write failing unit tests for the allowlist behaviour table in `email-outreacher-backend-master/tests/test_mail_check_allowlist.py` (development+empty refused, development+localhost refused, e2e+localhost allowed, e2e+localhost still refuses `10.0.0.5`, production+allowlist raises when settings load); clear the `get_settings` cache between cases
- [X] T009 Add `mail_host_allowlist: str = ""`, the `mail_host_allow` property (empty unless `environment == "e2e"`) and a validator that raises when `environment == "production"` and the allowlist is non-empty, in `email-outreacher-backend-master/config.py`; make `public_host()` return `None` for allowlisted hosts in `email-outreacher-backend-master/services/mail_check.py`; document `MAIL_HOST_ALLOWLIST=` (empty, with a "test harness only" comment) in `email-outreacher-backend-master/.env.example`. T008 passes, and the full backend `pytest` still passes as before (no new failures)

### Shared harness modules

- [X] T010 [P] Implement `e2e/harness/certs.py`: `ensure_certs(state_dir)` creates (once) a test CA, a server cert with SANs `DNS:localhost` and `IP:127.0.0.1`, a PKCS#12 keystore for GreenMail (password from settings), and `bundle.pem` = certifi bundle + test CA; `remove_certs()`; uses `cryptography`, keys never leave `e2e/.state/certs/`
- [X] T011 [P] Implement `e2e/harness/settings.py`: `build(state_dir, supabase_status) -> dict` producing every field in data-model §1 (random `API_SECRET` via `secrets.token_urlsafe(48)`, provider keys explicitly empty), `write_env(path)`, `load()`, and `process_env()` that returns a clean environment (inherits only `PATH`, `SYSTEMROOT`, `TEMP`, `TMP`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA` + the harness settings) for child processes
- [X] T012 [P] Implement `e2e/harness/safety.py`: `check(settings) -> list[str]` and `require(settings)` (exit code 3) enforcing research R8: `ENVIRONMENT == "e2e"`, `DB_SCHEMA == "outreach"`, DB/Supabase/JWKS URLs host `127.0.0.1`/`localhost` on the harness ports, `MAIL_HOST_ALLOWLIST ⊆ {localhost, 127.0.0.1}`, `OWN_SOCIAL_LIVE` false, every provider key in data-model §1 empty, `SSL_CERT_FILE` exists; messages in the format from contracts/harness-cli.md
- [X] T013 [P] Implement `e2e/harness/clock.py`: `TestClock` starting at real UTC now, `now`, `advance(days=0, hours=0, minutes=0)`, `set(dt)` refusing to go backwards (raises `ClockWentBackwards`), and persistence of the last time used in `e2e/.state/clock.json` so the `tick` command can enforce exit code 6
- [X] T014 [P] Implement `e2e/harness/mail.py`: `connect(address, password)` over IMAPS 3993 with the default SSL context; `messages(address, folder="INBOX") -> list[EmailMessage]`; `wait_for(address, predicate, timeout=20)` that fails naming the inbox and what was expected (edge case: slow server); `append_at(address, folder, message, when)` with the IMAP internal date = `when`; `ensure_folder(address, "Junk")`; `purge_all()` via GreenMail admin API, falling back to IMAP delete+expunge (per T006 findings)
- [X] T015 [P] Implement `e2e/harness/fixtures.py`: constants for every mailbox, account and seed row in data-model §2–4 (addresses, fictional passwords, roles, lead names, first-email subjects/bodies, persona signature, do-not-contact domain) and builders `reply_from(lead, to_sender, in_reply_to)`, `bounce_for(lead_address, to_sender, original_message_id)` (a realistic `multipart/report` DSN from `mailer-daemon@`), `unsubscribe_from(...)`, `out_of_office_from(...)` and `warmup_like(...)`
- [X] T016 Implement `e2e/harness/ticks.py` (depends on T013): `run_send(now)`, `run_read(now)`, `run_warm(now)` mirroring `jobs.own_send/own_read/own_warm` for email only (research R7): `ensure_icp_campaigns` for each workspace, then `send_due(session, live=True, now=now, write_follow_up=stand_in_writer)`, `read_inboxes(session, now=now, warmup_markers=…)`, and `warm_send`/`warm_engage` with `live=True`; `stand_in_writer` returns `f"E2E follow-up {step} for {lead.first_name}"` and records nothing with outside providers; each returns the summary as a dict

**Checkpoint**: Spikes recorded, app changes in with tests passing, shared modules importable

---

## Phase 3: User Story 1 - One-command isolated environment (Priority: P1) 🎯 MVP

**Goal**: `e2e\harness.cmd up` brings up mail server, database, Vault, Auth, API and frontend, seeded; `down` removes it; the safety gate refuses anything not local

**Independent Test**: On this machine with Docker running: `up` finishes with every service ready and the seed in place; `up` again says it's already running; a non-local `DATABASE_URL` makes it stop with `UNSAFE SETTING`; `down` leaves no harness containers and no `e2e/.state/`

- [X] T017 [US1] Implement `e2e/harness/services.py`: `docker_ready()` (exit 2 with how to fix), `ports_free([3025,3143,3465,3993,8180,55421,55422,8100,3100])` naming any port in use and its process (exit 4); start/stop GreenMail (`docker compose -f e2e/docker-compose.yml -p coldbrew-e2e`), Supabase (`npx supabase@<ver> start|stop --no-backup --workdir e2e`, parse `status -o env` for keys); start/stop the API (`uvicorn main:app --app-dir ..\email-outreacher-backend-master --port 8100`, cwd `e2e`, env from `settings.process_env()`) and the frontend (`next build` with `NEXT_DIST_DIR=.next-e2e` then `next start -p 3100`, retry the build once if Next's upgrade notice stops it); PIDs in `e2e/.state/pids.json`; `wait_ready(name, check, timeout)` (exit 5 naming the service)
- [X] T018 [US1] Implement `e2e/harness/db.py`: `migrate()` runs `alembic upgrade head` from `email-outreacher-backend-master` with the harness env (`DB_SCHEMA=outreach`); `create_lead_intel_tables()` creates `lead_intel.lead_intel_metadata` in `public`; `reset()` truncates every `outreach.eo_%` table except `eo_alembic_version` (`TRUNCATE … CASCADE`) and deletes `vault.secrets` rows named `coldbrew/sender/%`; refuses to run unless `safety.require()` passes
- [X] T019 [US1] Implement `e2e/harness/seed.py`: creates the three Auth users through the local admin API (`/auth/v1/admin/users`, service role key, `email_confirm: true`), then the seed set from data-model §4 with the backend's own models/session; idempotent (upsert by email/name)
- [X] T020 [US1] Implement `e2e/harness/__main__.py` with `argparse` sub-commands `up`, `down`, `status`, `seed`, `reset`, `tick send|read|warm [--now] [--advance]` exactly as contracts/harness-cli.md (exit codes 0–7, `tick` prints its summary JSON as the last line); `up` order: docker check → ports → certs → Supabase → settings file → safety → GreenMail → migrate + Lead Intel tables → seed → API → frontend → print addresses and the `manager@coldbrew.test` password; `up` when already running prints that and changes nothing
- [X] T021 [US1] Write `e2e/backend/test_harness_safety.py`: unit-level tests of `safety.check()` for each unsafe setting (real-looking Supabase pooler URL, public mail host in allowlist, non-empty `ANTHROPIC_API_KEY`, `OWN_SOCIAL_LIVE=true`, wrong `ENVIRONMENT`) and one test that `python -m harness seed` with a non-local `DATABASE_URL` exits 3 and prints `UNSAFE SETTING`
- [X] T022 [US1] Run `e2e\harness.cmd up`, `status`, `up` (again), `down` on this machine; time `up` with images cached (SC-001 < 3 min) and note the result in `specs/001-sending-e2e-harness/research.md` (new "Measured" section)

**Checkpoint**: The environment is usable by hand (dashboard at http://localhost:3100/config) — MVP

---

## Phase 4: User Story 2 - Real send, order and threading (Priority: P1)

**Goal**: Prove mailbox test, enrollment, real delivery, follow-up threading, limits, window and dry run against real mail

**Independent Test**: `e2e\harness.cmd test backend -k "mailboxes or enroll or send or limits or dry_run"` passes with the harness up

- [X] T023 [US2] Write `e2e/backend/conftest.py`: session fixture that loads harness settings and calls `safety.require()`; module fixture that runs `db.reset()` + `seed` + `mail.purge_all()`; `api` fixture = `httpx.Client(base_url="http://127.0.0.1:8100/api/v1")` with `X-Coldbrew-Secret`, `X-Workspace-Id` and a real Bearer token from signing in `manager@coldbrew.test` against local Auth; `clock` fixture (`TestClock`); helpers `add_sender(address, password, pool)`, `make_campaign(steps, schedule=ALL_DAY)`, `activate(campaign_id)`, `enroll(campaign_id, lead_ids)`; `ALL_DAY` = all 7 days 00:00–23:59 UTC
- [X] T024 [P] [US2] Write `e2e/backend/test_mailboxes.py` (FR-013, US2 sc.1): add `send1@coldbrew.test` with `localhost:3465 ssl` / `localhost:3993 ssl`, `POST /senders/{id}/test` → status `ok`; add `spare1` with a wrong password → status `failed` with a "refused the username or password" reason and nothing in any inbox; confirm the saved password is never in any response body
- [X] T025 [P] [US2] Write `e2e/backend/test_enroll.py` (FR-014): enroll seed leads into an active campaign whose step 1 uses `{{email1Subject}}`/`{{email1Body}}`; assert `added` and each `skipped` reason: "No email address", "On the do-not-contact list", "No approved Coldbrew email for them yet", "Already in this campaign" (enroll twice), "In another running campaign" (second campaign), and after a recorded reply "Already replied, bounced or unsubscribed"
- [X] T026 [P] [US2] Write `e2e/backend/test_send_and_thread.py` (FR-015, FR-016, US2 sc.2–3): 3-step campaign (step 1 new thread with `{{email1Subject}}/{{email1Body}}`, steps 2–3 `thread_mode=reply`, body `{{followUp}}`, delays 2 and 3 days), two leads; `run_send(clock.now)` → each lead inbox has exactly one email with persona sender name, the lead's approved subject/body, signature and a `List-Unsubscribe` header; advance 2 days, `run_send` → follow-up 1 arrives with `In-Reply-To`/`References` = email 1's Message-ID and subject `Re: <email 1 subject>` and the stand-in text; advance 3 days → follow-up 2; enrollments `completed`; a second `run_send` at the same time sends nothing new (edge case: never twice)
- [X] T027 [P] [US2] Write `e2e/backend/test_limits_and_window.py` (FR-017, US2 sc.4–5): mailbox `daily_limit=1` with 3 leads → one send per simulated day; workspace daily cap 2 across two mailboxes; two `run_send` passes one minute apart from one mailbox → second skipped by the min gap; campaign window that excludes `clock.now` → nothing sent and `next_run_at` moved into the next window; workspace `sending_paused=true` → nothing sent
- [X] T028 [P] [US2] Write `e2e/backend/test_dry_run.py` (FR-020, US2 sc.6): call `send_due(..., live=False, now=clock.now)` directly → no message in any lead inbox, one `dry_run` step run per lead and step, enrollment not advanced

**Checkpoint**: Sending path proven on real SMTP/IMAP

---

## Phase 5: User Story 3 - Answers stop the lead (Priority: P1)

**Goal**: Prove reply / bounce / unsubscribe / out-of-office classification and stopping, including spam folder and duplicates

**Independent Test**: `e2e\harness.cmd test backend -k inbound` passes with the harness up

- [X] T029 [US3] Write `e2e/backend/test_inbound.py` (FR-018, US3 sc.1–7), each case starting from "email 1 sent to lead1 and lead2 by `run_send`": (1) `append_at(send1 INBOX, reply_from(lead1, In-Reply-To email 1))` + `run_read` → `eo_inbound_events` type `reply`, every lead1 enrollment `stopped`; (2) `bounce_for(lead1)` → `bounce`, stopped; (3) `unsubscribe_from(lead1)` → `unsubscribe`, stopped; (4) `out_of_office_from(lead1)` → `auto_reply`, enrollment still `active`; (5) after each stopping case advance past step 2's wait, `run_send` → lead1 inbox unchanged while lead2 gets follow-up 1; (6) run `run_read` twice → one event; (7) reply appended to `Junk` (created with `ensure_folder`) → still recorded
- [X] T030 [US3] Add a case to `e2e/backend/test_inbound.py`: a warm-up-style message (`warmup_like`, with the `X-Coldbrew-Warmup` header) in a sending mailbox's INBOX is not recorded as any event (US4 sc.3 overlap, kept here because it's an inbound-reader rule)

**Checkpoint**: Stopping rules proven; Phase 1 (stop rules, bounce list) can build on these tests

---

## Phase 6: User Story 4 - Warmer (Priority: P2)

**Goal**: Prove warm-up exchange within targets and rescue from spam

**Independent Test**: `e2e\harness.cmd test backend -k warmup` passes with the harness up

- [X] T031 [US4] Write `e2e/backend/test_warmup.py` (FR-019, US4 sc.1–2): add `warm1`/`warm2` as `pool=warming` with daily target 3; run `run_warm` every 5 simulated minutes across one simulated day inside the warm-up window → each sends ≤ 3 and receives warm-up mail from the other (checked over IMAP and in `eo_warmup_messages`); move one received warm-up message into `Junk`, run the engage pass → it's back in INBOX and recorded as found in spam; replies sent ≈ the reply percent (assert within the possible range, not an exact count)

**Checkpoint**: Warmer proven

---

## Phase 7: User Story 5 - Dashboard flow in a real browser (Priority: P2)

**Goal**: Prove the sending dashboard screens are wired to the engine

**Independent Test**: `e2e\harness.cmd test browser` passes with the harness up; on a forced failure a screenshot and trace are kept

- [X] T032 [US5] Write `e2e/browser/playwright.config.ts`: `baseURL` `http://localhost:3100`, Chromium only, `workers: 1`, `retries: 0`, `trace: "retain-on-failure"`, `screenshot: "only-on-failure"`, output to `e2e/.state/runs/<ts>/browser/` (from env `E2E_RUN_DIR`), and a `globalSetup` that fails fast if `http://localhost:3100` or `http://127.0.0.1:8100/health` doesn't answer
- [X] T033 [P] [US5] Write `e2e/browser/tests/helpers.ts`: `signIn(page, email)` on `/config/login` using the `Email`/`Password` labels; `harnessTick(kind, advance?)` running `..\harness.cmd tick <kind> [--advance]` via `child_process.execFileSync` and parsing the last-line JSON; test account emails/passwords read from `e2e/.state/harness.env`
- [X] T034 [P] [US5] Write `e2e/browser/tests/sign-in.spec.ts` (US5 sc.1): `manager@coldbrew.test` signs in → Overview heading visible
- [X] T035 [P] [US5] Write `e2e/browser/tests/mailbox.spec.ts` (US5 sc.2, sc.5): manager opens `/config/senders?add=1`, fills `Email address`, `Display name`, SMTP server `localhost` / port 3465 / SSL, `Username`, `Password`, IMAP details, saves and tests → the row shows connected; Sales account opens `/config/senders` → sees the row and no add/edit/delete controls
- [X] T036 [P] [US5] Write `e2e/browser/tests/campaign.spec.ts` (US5 sc.3–4): with a connected mailbox (added through the API in `beforeAll`), manager creates a campaign at `/config/campaigns/new` with a first step and a follow-up, adds the seed leads, starts it → enrolled count shown; `harnessTick("send")` → `/config/activity` lists the sends

**Checkpoint**: Screens proven against the real engine

---

## Phase 8: User Story 6 - One command for the whole suite (Priority: P3)

**Goal**: `e2e\harness.cmd test` resets, runs both suites and prints a clear summary

**Independent Test**: Run `e2e\harness.cmd test` twice in a row → same result both times; with the harness down → exit 7 and "start the harness first"

- [X] T037 [US6] Add the `test [backend|browser|all] [-k EXPR]` command to `e2e/harness/__main__.py`: exit 7 if `status` isn't all running; `reset`; run `pytest e2e/backend --junitxml <run>/backend-report.xml -q [-k]` (cwd `e2e`, harness env) and `npm test` in `e2e/browser` with `E2E_RUN_DIR`; parse both results; print the 3-line summary from contracts/harness-cli.md and write `<run>/summary.txt`; exit 1 if any test failed

**Checkpoint**: All stories runnable with one command

---

## Phase 9: Polish & Cross-Cutting Concerns

- [X] T038 [P] Write `e2e/README.md` from `specs/001-sending-e2e-harness/quickstart.md`, updated with the real pinned versions, ports and any spike findings
- [X] T039 Run `e2e\harness.cmd test` 10 times in a row and record pass/fail and durations in `research.md` "Measured" (SC-002 backend < 5 min, browser < 10 min; SC-004 identical results); fix any flaky test by waiting on conditions, never by sleeping
- [X] T040 Verify SC-005: with the developer's real `email-outreacher-backend-master/.env` present, run `up` and `test` and confirm the backend process environment contains no real values (log `settings.process_env()` keys with values masked), GreenMail accepted only local deliveries (no relay configured), and nothing outside `127.0.0.1` was contacted by harness processes (check `netstat -ano` for the harness PIDs during a run); record in `research.md`
- [X] T041 Re-run the existing suites unchanged: `email-outreacher-backend-master` `pytest` (same results as before plus T008's tests) and `email-outreacher-master` `node --test "tests/*.test.mjs"` (23 pass), confirming FR-025
- [X] T042 Create the implementation PHR under `history/prompts/001-sending-e2e-harness/` and report SC-001…SC-006 results to the user

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none
- **Foundational (Phase 2)**: after Setup; **T005 and T006 first** (they may change T010/T014/T017); blocks all stories
- **US1 (Phase 3)**: after Foundational; it *is* the environment, so every later story needs it running
- **US2 (Phase 4), US3 (Phase 5), US4 (Phase 6), US5 (Phase 7)**: after US1; independent of each other (US3's case setup reuses US2's conftest helpers from T023, so T023 comes first)
- **US6 (Phase 8)**: after US1; most useful once US2–US5 exist
- **Polish (Phase 9)**: after the stories you want to ship

### Task-level

- T008 → T009 (tests first)
- T013 → T016; T010, T011 → T017; T012 → T018, T019, T020
- T017, T018, T019 → T020 → T021, T022
- T023 → T024–T031
- T032 → T033 → T034–T036
- T020 → T037

### Parallel Opportunities

- Setup: T002, T003, T004 together after T001
- Foundational: T007 alongside the spikes; T010–T015 together once the spikes are recorded
- US2: T024–T028 together (separate files) after T023
- US5: T033–T036 together after T032
- US2, US3, US4, US5 can proceed in parallel once US1 runs

---

## Parallel Example: User Story 2

```text
After T023 (conftest):
  T024 e2e/backend/test_mailboxes.py
  T025 e2e/backend/test_enroll.py
  T026 e2e/backend/test_send_and_thread.py
  T027 e2e/backend/test_limits_and_window.py
  T028 e2e/backend/test_dry_run.py
```

## Parallel Example: User Story 5

```text
After T032 (config) and T033 (helpers):
  T034 e2e/browser/tests/sign-in.spec.ts
  T035 e2e/browser/tests/mailbox.spec.ts
  T036 e2e/browser/tests/campaign.spec.ts
```

---

## Implementation Strategy

### MVP first (US1)

1. Phase 1 Setup → Phase 2 Foundational (spikes first; stop and tell the user if a spike fails)
2. Phase 3 US1 → **stop and validate**: harness up/down/safety work by hand (T022)
3. Show the user; continue

### Incremental delivery

1. + US2 → sending proven → demo
2. + US3 → stopping proven (unblocks Phase 1 "sending rules" work)
3. + US4, US5 → warmer and screens proven
4. + US6 → one-command runs; Polish → measured SCs

### Existing bugs

If a suite exposes a bug in the current sending engine, the test stays failing and the bug is reported to the user
(SC-003); it is not fixed inside this feature without the user's OK.

---

## Notes

- 42 tasks; [P] = different files, no unfinished dependency
- Each story's checkpoint is a stopping point to validate on its own
- Prefer waiting on a condition (`mail.wait_for`, Playwright `expect`) over fixed sleeps
- No commits unless the user asks
