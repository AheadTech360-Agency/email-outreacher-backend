# Research: Sending Dashboard E2E Test Harness

**Feature**: `001-sending-e2e-harness` · **Date**: 2026-11-25 · **Spec**: [spec.md](./spec.md)

Facts below were checked in this repo on 2026-11-25 (file:line cited). Items marked **verify in T-tasks** are
external tool behaviours to confirm at implementation time; each has a fallback.

---

## R1. Real mail server: GreenMail standalone (Docker)

- **Decision**: GreenMail standalone container, all protocols on, with SMTPS (465-style SSL) and IMAPS (993-style
  SSL) used by the engine. At least 6 fixed users (sending ×2, warming ×2, spare ×2); lead addresses are created on
  first delivery. Image pinned to an exact tag at implementation (latest 2.x release at least two weeks old).
- **Rationale**: One small container gives SMTP **and** IMAP with real folders (INBOX, created spam folders), IMAP
  `APPEND` with an explicit date (needed for R6), and it never relays mail outward: every recipient is a local
  mailbox (SC-005). Its REST admin API can purge mail between runs (**verify in T-tasks**; fallback: delete messages
  over IMAP).
- **Alternatives considered**:
  - Mailpit / MailHog: SMTP + web API only, **no IMAP**, so the inbox reader and warmer could not be tested. Rejected.
  - Postfix + Dovecot containers: real, but several containers and config files for no extra coverage. Rejected.
  - Python `aiosmtpd` + a fake IMAP: not a real IMAP server; spam-folder and APPEND behaviour would be simulated. Rejected.

## R2. Sign-in, database and password store: Supabase local stack (CLI)

- **Decision**: Run Supabase's local stack with the Supabase CLI (pinned exact version, run through `npx`), in its own
  project folder `e2e/supabase/` with project id `coldbrew-e2e` and ports moved off the defaults. Only the services the
  harness needs are started: Postgres (with the Vault extension), Auth, and the API gateway. Studio, Realtime,
  Storage, image proxy, edge functions, analytics and the email catcher are excluded.
- **Rationale**:
  - The frontend signs in with Supabase's client library (`email-outreacher-master/lib/supabase.ts:13`), so a real
    Supabase Auth is the only stand-in that needs no frontend change.
  - Production passwords go through `vault.create_secret` / `vault.decrypted_secrets`
    (`email-outreacher-backend-master/services/vault.py:30-41`); the local Postgres image ships the same Vault
    extension, so the exact production code path runs (FR-001).
  - The backend verifies tokens against the project's JWKS with **ES256/RS256 only**
    (`services/auth.py`, `verify()`), so local Auth must sign with an asymmetric key. The CLI can generate one
    (`supabase gen signing-key`) and the project config can point Auth at it (**verify in T-tasks**: option name in
    the pinned CLI version). Fallback: none acceptable that keeps the backend unchanged; if unsupported, pick the
    oldest CLI version that supports it.
- **Alternatives considered**:
  - Plain Postgres container + SQL stub for `vault.*` + a self-made token issuer: the backend would work, but the
    frontend's Supabase sign-in would need a fake Auth server. More code to maintain, less faithful. Rejected.
  - Using a second, real Supabase cloud project for tests: violates "never touch the real project" in spirit, costs
    money and needs network. Rejected.
- **Cost**: first `up` pulls several images (a few GB); SC-001's 3 minutes applies after images are cached.

## R3. Schema: `DB_SCHEMA=outreach` inside the harness

- **Decision**: The harness runs migrations with `DB_SCHEMA=outreach` (the default); Lead Intel's four tables are
  created in `public` from `lead_intel.lead_intel_metadata` (`lead_intel.py:33-91`).
- **Rationale**: 11 migrations hard-code `S = "outreach"` (e.g. `migrations/versions/0036_eo_own_sending.py:20`), so
  running them with `public` would put tables where models don't look. The unit tests already pin `outreach`
  (`tests/conftest.py:4`). Production's own database uses `public` only because it was copied there by
  `scripts/migrate_to_own_db.py`; the models read the schema from settings (`models.py:40`), so every code path
  under test is identical apart from the schema name.
- **Alternatives considered**: Running `scripts/migrate_to_own_db.py build` against the harness: it needs the old
  production database as its source. Rejected.

## R4. Letting the engine reach a local mail server without weakening production

- **Facts**: `services/mail_check.py:39-49` refuses any host resolving to a private/loopback address (an SSRF guard),
  used by the connection test (`check_smtp`, `check_imap`). The scheduler's `smtp_send`
  (`services/own_sending.py:242-253`) and the warmer don't call it.
- **Decision**: Add one setting, `MAIL_HOST_ALLOWLIST` (comma-separated host names), read only by `public_host()`.
  It takes effect **only** when `ENVIRONMENT=e2e`, and settings loading **raises at startup** if it is non-empty while
  `ENVIRONMENT=production`. Default empty. This is the only change to the engine's behaviour, and it is opt-in.
- **Rationale**: Smallest change that meets FR-006: the guard stays on everywhere, the exception is named, scoped to
  exact hosts, and cannot be turned on in production even by mistake.
- **Alternatives considered**:
  - Giving GreenMail a public-looking hostname via the hosts file: needs admin rights on Windows and the guard checks
    resolved IPs anyway (127.0.0.1 is still loopback). Rejected.
  - Patching `public_host` in tests: works in-process only; the browser suite talks to a real API process. Rejected.

## R5. Certificate-checked mail connections in the harness

- **Facts**: Every mail connection uses `ssl.create_default_context()` (e.g. `mail_check.py:73,89`,
  `own_sending.py:244`), which verifies the certificate and host name.
- **Decision**: On first `up`, the harness generates a throw-away test CA and a server certificate for `localhost` /
  `127.0.0.1` (Python `cryptography`, already installed via `pyjwt[crypto]`), gives GreenMail the server key as a
  PKCS#12 keystore (**verify in T-tasks**: GreenMail's keystore system-property names), and starts every harness
  Python process with `SSL_CERT_FILE` pointing at a bundle that adds the test CA. Python's default context honours
  `SSL_CERT_FILE` through `set_default_verify_paths()`, so no product code changes (FR-007).
- **Alternatives considered**: Turning verification off in tests (violates FR-007); installing the CA in the Windows
  store (admin rights, leaks outside the harness). Rejected.
- Keys and certs live in `e2e/.state/` (git-ignored) and are deleted by `down`.

## R6. Test clock

- **Facts**: `send_due`, `read_inboxes`, `warm_send`, `warm_engage` all take `now`
  (`own_sending.py:287-294,518-524`, `warmup.py:152-159,289-296`). But some timestamps are set by the database:
  `StepRun.ran_at` and `created_at` columns default to `now()` (`models.py:1145`), and the reader searches IMAP from
  `now - READ_DAYS` (3 days, `own_sending.py:47`).
- **Decision**: The harness's tick runner calls those four functions directly with an explicit `now`. Rules the
  tests follow, enforced by a helper:
  1. The clock only moves forward from real time (so database-stamped times are never "in the future").
  2. Mail a test drops into a mailbox is `APPEND`ed with an internal date equal to the test clock, so the reader's
     3-day search window always sees it.
  3. Campaign schedules in tests use the clock's own weekday and hours, so tests pass at any real time of day.
- **Rationale**: Reaches every timing rule (waits of days, windows, daily limits, gaps) in seconds without touching
  engine code (FR-010).
- **Alternatives considered**: Freezing time in the process (`freezegun`-style): doesn't affect the database clock or
  the separate API process. Rejected.

## R7. Running ticks without Celery, Redis or AI

- **Facts**: Production ticks are Celery tasks (`tasks.py:105-119`) that call `jobs.own_send/own_read/own_warm`
  (`jobs.py:135-200`); `own_send` builds a Claude writer when `ANTHROPIC_API_KEY` is set and also runs social sends.
- **Decision**: No Celery, beat or Redis in the harness (beat would fire ticks on real time and race the tests).
  The tick runner (`e2e/harness/ticks.py`) mirrors `jobs.own_send` for email only: `ensure_icp_campaigns`, then
  `send_due(live=True, now=…, write_follow_up=<fixed stand-in writer>)`; the same for read and warm. The stand-in
  writer returns a deterministic follow-up text and records nothing with outside providers (FR-008).
- **Alternatives considered**: Calling `jobs.own_send` as is: real time only, and it would try Claude if a key leaked
  in. Rejected.

## R8. Keeping the developer's real settings out

- **Facts**: Backend settings read `.env` from the **current directory** (`config.py:15`); process environment wins
  over the file. Next.js likewise lets process environment win over `.env.local`.
- **Decision**:
  - Every harness Python process (API, tick runner, tests) runs with its working directory in `e2e/` (no `.env`
    there) and imports the backend by path. All settings come from a generated `e2e/.state/harness.env`, which sets
    every provider key to empty explicitly.
  - A safety gate (`e2e/harness/safety.py`) runs before anything connects: database, Supabase and JWKS URLs must be
    `localhost`/`127.0.0.1` on the harness's ports; `MAIL_HOST_ALLOWLIST` may only contain `localhost`/`127.0.0.1`;
    `ENVIRONMENT` must be `e2e`; every provider key must be empty. Any failure stops with the offending setting's
    name (FR-004, User Story 1 scenario 3).
- **Alternatives considered**: Asking the developer to rename their `.env` during tests. Error-prone; rejected (FR-025).

## R9. Frontend for the browser suite

- **Facts**: Next.js 16 allows one `next dev` per project (`node_modules/next/dist/docs/01-app/02-guides/ai-agents.md:132`,
  `.next/dev/lock`), and recommends a separate `distDir` for an isolated production build
  (`.../02-guides/building.md:30`).
- **Decision**: The harness builds the frontend once per `up` into a separate output folder (`.next-e2e`) and serves it
  with `next start` on port 3100. This needs one line in `next.config.ts`: `distDir` read from `NEXT_DIST_DIR`,
  defaulting to `.next` (no behaviour change when unset). Build-time public values (Supabase URL and key) are the
  harness's. Next.js stays 16.4.3.
- **Rationale**: Doesn't disturb the developer's running dev server on 3000 or its `.next` folder.
- **Alternatives considered**: Reusing the developer's dev server (wired to the real backend and Supabase; unsafe);
  copying the frontend to a temp folder (slow, doubles `node_modules`). Rejected.

## R10. Browser tests: Playwright in its own package

- **Decision**: `@playwright/test` (exact pinned version) with Chromium only, in `e2e/browser/` with its own
  `package.json` and lockfile, so the frontend's `package.json` is untouched. Traces and screenshots kept on failure
  (FR-023). Scheduler runs are triggered by calling the harness's tick command as a child process.
- **Alternatives considered**: Cypress (heavier, weaker multi-origin and trace story); adding Playwright to the
  frontend's own dependencies (changes the app's lockfile). Rejected.

## R11. Where the harness lives and how it is started on Windows

- **Decision**: A new top-level `e2e/` folder at the repo root (sibling of the two apps). Entry point
  `e2e\harness.cmd <command>` (a `.cmd` file, so PowerShell's script-execution policy doesn't block it), which runs
  the Python CLI `harness` in a dedicated virtual environment `e2e\.venv` (backend requirements + e2e extras),
  created on first use. Commands: `up`, `down`, `status`, `seed`, `reset`, `tick`, `test`.
- **Rationale**: Keeps both apps' own test runs unchanged (`pytest` in the backend still collects only `tests/`), and
  one command per job (FR-001, FR-002, FR-024, FR-026).
- **Alternatives considered**: Docker Compose for everything including the API and frontend (slower rebuilds on
  Windows, and the Supabase CLI manages its own containers anyway); PowerShell `.ps1` (blocked by default policy).

## R12. Ports

| Service | Port | Why not default |
|---|---|---|
| GreenMail SMTPS / IMAPS | 3465 / 3993 | GreenMail test defaults; no clash with real mail clients |
| GreenMail SMTP / IMAP (plain, used only by test helpers to drop mail) | 3025 / 3143 | |
| GreenMail admin API | 8180 | 8080 is commonly taken |
| Supabase API gateway / DB | 55421 / 55422 | Defaults 54321/54322 could clash with another local Supabase |
| Harness API (uvicorn) | 8100 | Developer's API uses 8000 |
| Harness frontend (`next start`) | 3100 | Developer's dev server uses 3000 |

`up` checks each port first and names the one in use (edge case).

## R13. What the suites cannot cover (documented, not hidden)

- LinkedIn/Instagram campaigns (Unipile can't run locally): unchanged, covered by existing unit tests.
- Real ISP behaviour (spam scoring, greylisting, real bounces): out of scope; bounces are realistic DSN messages
  dropped into the sending mailbox.

---

## Spike results (2026-11-25, this machine: Windows 11, Docker 29.9.2, 8 GB)

### T005 — Supabase local Auth signing (R2): ✅ works

- **Supabase CLI 2.122.1** (last 2.x; 3.x is a new major released 2026-11-02, avoided), run as `npx -y supabase@2.122.1 … --workdir e2e`.
- Config key: `[auth] signing_keys_path = "../.state/supabase/signing_keys.json"` (relative to `e2e/supabase/`).
  `supabase gen signing-key --algorithm ES256` **needs the file to exist first** (write `[]`), then appends one EC P-256 key.
- Started with `-x realtime,storage-api,imgproxy,mailpit,postgrest,postgres-meta,studio,edge-runtime,logflare,vector,supavisor`:
  only `supabase_db`, `supabase_auth`, `supabase_kong` run (all healthy).
- Admin-created user → password sign-in → access token `alg=ES256`, `iss=http://127.0.0.1:55421/auth/v1`,
  `aud=authenticated`; JWKS publishes one `EC/ES256` key; **the backend's own `services.auth.verify()` accepts it.**
  So `SUPABASE_URL` in the harness must be exactly `http://127.0.0.1:55421` (issuer match).
- Vault: `vault.create_secret`, `vault.update_secret`, `vault.decrypted_secrets` all work (Postgres 17.11, `supabase_vault` 0.3.1).
- `supabase status -o json` gives `DB_URL`, `API_URL`, `PUBLISHABLE_KEY`, `SECRET_KEY`, `SERVICE_ROLE_KEY`, `ANON_KEY`
  (well-known local-stack values; never real project keys).

### T006 — GreenMail TLS (R1, R5): ✅ works

- **Image `greenmail/standalone:2.1.15`** (2026-10-25). Keystore options that work:
  `-Dgreenmail.tls.keystore.file=/certs/greenmail.p12 -Dgreenmail.tls.keystore.password=… -Dgreenmail.tls.key.password=…`
  with a PBES2/AES-256 PKCS#12 from `cryptography` (GreenMail logs "Loading keystore from file /certs/greenmail.p12").
- `-Dgreenmail.users=<email>:<pw>,…` with `-Dgreenmail.users.login=email`: mailboxes log in with the full address.
- With `SSL_CERT_FILE=e2e/.state/certs/bundle.pem`, Python's **default** context (strict flag on) logs in over SMTPS 3465 and
  IMAPS 3993; **without** it the connection is refused ("self-signed certificate in certificate chain") — verification is
  really on. No fallback proxy needed.
- Mail to an unknown `@leads.test` address is accepted and its mailbox auto-created inside the container (visible in
  `GET /api/user`); nothing is relayed.
- IMAP `APPEND` with an internal date 5 days ahead is found by `SEARCH SINCE (+4 days)`; `CREATE Junk` works.
- Admin API `POST /api/mail/purge` → `200 {"message":"Purged mails"}` (so `mail.purge_all()` uses it).
- Note: GreenMail echoes its options (incl. the fictional test passwords) in `docker logs`; acceptable for local-only
  fixtures, never put real passwords there.

---

## Measured (2026-11-25, this machine)

| Criterion | Target | Result |
|---|---|---|
| SC-001 `up` with images cached | < 3 min | **149 s** ✅ (first ever `up`, images cached from the spikes: 197 s; the frontend build is most of it) |
| SC-002 backend suite | < 5 min | **3m00s–3m17s** over 10 runs ✅ (42 tests) |
| SC-002 browser suite | < 10 min | **0m42s–0m46s** over 10 runs ✅ (4 tests) |
| SC-003 every acceptance scenario in US1–US5 automated, all pass | all | 42 backend + 4 browser tests, all pass on the current engine; **no engine bug found** |
| SC-004 10 consecutive full runs identical | 10/10 | **10/10**: 42 passed + 4 passed every time, 0 failed, 0 skipped |
| SC-005 nothing leaves the machine | 0 | **0** connections from harness processes to any address other than 127.0.0.1/::1 in 146 samples (every 15 s across all 10 runs, up to 7 processes / 23 connections at once); 0 of 39 real values from the apps' `.env`/`.env.local` present in a harness process environment; GreenMail has no relay configured |
| SC-006 failure readable from the summary | < 1 min | `test` prints one line per suite + the report folder; a forced browser failure kept `test-failed-1.png` and `trace.zip` (FR-023) |
| US1 sc.2 `up` when running | no change | "already running. Nothing changed." ✅ |
| US1 sc.4 `down` | nothing left | 0 containers, `e2e\.state` and `.next-e2e` deleted ✅ |
| US6 sc.2 `test` when down | exit 7 | exit 7, "Start the harness first" ✅ |
| FR-025 existing suites | unchanged | backend 804 passed (798 before + 6 new allowlist tests), same 3 live-DB-only failures; frontend 23/23 ✅ |

### Found while building (harness-side, fixed; not product bugs)

- **API sign-in cache**: the API caches a signed-in person with their workspace ids; resetting data with new random ids
  made later tests 403. The seed now gives the workspace and users the same ids on every reset.
- **Windows `localhost`**: tries IPv6 `::1` first; with Docker bound to 127.0.0.1 every mail connection waited ~2.5 s.
  Harness mailboxes connect to `127.0.0.1` (in the certificate), cutting the backend suite from ~10 to ~3 minutes.
- **Mailbox gap uses database time** (`StepRun.ran_at`), not the passed `now`: tests about the gap keep the clock at real
  time (R6). In production both are the same clock, so this is not a product bug.
- **Campaign can't start without a connected mailbox** (409): a real product rule; the test was corrected to expect it.
- **`next_send_time` spreads sends** over up to 60 % of the window, so tests jump the clock to the next due send
  (`send_rounds`, `tick --due`) instead of assuming "now".
- **Next.js reads `.env.local`** for anything the process doesn't set, so the harness sets every frontend variable,
  empty where it has no value.
