# Implementation Plan: Sending Dashboard E2E Test Harness (Phase 0)

**Branch**: `001-sending-e2e-harness` | **Date**: 2026-11-25 | **Spec**: [spec.md](./spec.md)
**Input**: Feature specification from `specs/001-sending-e2e-harness/spec.md`

## Summary

Build a local, one-command, Windows-friendly harness that runs Coldbrew's existing own-sending engine against a
real mail server, so every later sending phase is proven on real SMTP/IMAP before real leads. GreenMail provides
SMTP+IMAP mailboxes; Supabase's local stack provides the same Auth, Postgres and Vault the app uses in production;
the harness runs the API and a separately built frontend on their own ports, drives the scheduler / inbox reader /
warmer directly with a forward-only test clock and a fixed stand-in for AI follow-ups, and runs a pytest backend
suite plus a Playwright browser suite. A safety gate refuses anything that isn't local. The apps change in exactly two
opt-in places: a test-only mail-host allowlist (honoured only when `ENVIRONMENT=e2e`, startup error in production)
and a `distDir` read from an environment variable. Details: [research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.14 (harness, backend suite; same as backend), TypeScript / Node.js 22 (browser suite)
**Primary Dependencies**: GreenMail standalone (Docker), Supabase CLI local stack (Postgres + Vault, Auth, gateway), pytest 9.1.1 + httpx (already in backend), `@playwright/test` (Chromium), `cryptography` (already via `pyjwt[crypto]`); exact tool versions pinned in tasks
**Storage**: Supabase local Postgres; Coldbrew `eo_` tables in `outreach` (migrations 0001–0045), Lead Intel tables in `public` from `lead_intel_metadata`
**Testing**: pytest (backend E2E, `e2e/backend/`), Playwright Test (browser E2E, `e2e/browser/`), new unit tests for the allowlist in the backend's existing `tests/`
**Target Platform**: Windows 11 developer machine with Docker Desktop (WSL 2)
**Project Type**: web (existing backend + frontend) plus a new top-level `e2e/` harness folder
**Performance Goals**: harness `up` < 3 min with cached images (SC-001); backend suite < 5 min, browser suite < 10 min (SC-002)
**Constraints**: never reach the real Supabase project, real inboxes or paid providers (FR-004, FR-008, SC-005); certificate-checked TLS on every mail connection (FR-007); no Rust, no OAuth, tracking off, Next.js 16.4.3, nothing pushed to GitHub; developer's `.env` / `.env.local` untouched (FR-025)
**Scale/Scope**: 6 harness mailboxes + up to 10 lead inboxes, 3 test accounts, ~40 backend scenarios, ~6 browser scenarios

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

`.specify/memory/constitution.md` is still the unfilled template (no ratified principles). Gates are therefore taken
from the project's default policies in `CLAUDE.md` and the user's standing constraints.

| Gate | Pre-research | Post-design | Evidence |
|---|---|---|---|
| Smallest viable diff; no unrelated refactor | ✅ | ✅ | Two opt-in app changes only ([contracts/product-changes.md](./contracts/product-changes.md)); everything else in new `e2e/` |
| No hard-coded secrets; use env | ✅ | ✅ | `API_SECRET` generated per `up`; Supabase local keys read from the stack; test mailbox passwords are fictional, local-only fixtures (data-model §2) |
| Don't invent APIs / contracts | ✅ | ✅ | No new endpoints; harness calls existing functions (`send_due`, `read_inboxes`, `warm_send`, `warm_engage`) with their existing parameters |
| Testable, acceptance criteria inline | ✅ | ✅ | Every FR maps to a suite; allowlist has a behaviour table with unit tests |
| Explicit error paths | ✅ | ✅ | CLI exit codes and messages ([contracts/harness-cli.md](./contracts/harness-cli.md)) |
| User constraints (Python only, no OAuth, tracking off, Next 16.4.3, no GitHub push, sending dashboard only) | ✅ | ✅ | No new runtime stack; no version bumps; local branch only |
| Security: production guard not weakened | ✅ | ✅ | Allowlist ignored outside `ENVIRONMENT=e2e`, startup error in production; TLS verification kept via test CA (R4, R5) |

No violations → Complexity Tracking left empty. Recommend ratifying a constitution (`/sp.constitution`) before Phase 1.

## Project Structure

### Documentation (this feature)

```text
specs/001-sending-e2e-harness/
├── plan.md              # This file
├── research.md          # R1–R13 decisions
├── data-model.md        # Harness settings, mailboxes, accounts, seed set, clock, artifacts
├── quickstart.md        # Windows how-to
├── contracts/
│   ├── harness-cli.md       # e2e\harness.cmd commands, exit codes, output
│   └── product-changes.md   # The only two app changes
├── checklists/requirements.md
└── tasks.md             # /sp.tasks (not created here)
```

### Source Code (repository root)

```text
e2e/                                   # NEW — everything the harness adds
├── harness.cmd                        # Windows entry point → e2e\.venv python -m harness
├── requirements-e2e.txt               # -r ../email-outreacher-backend-master/requirements-dev.txt + extras
├── docker-compose.yml                 # GreenMail (pinned tag), cert volume, ports from R12
├── supabase/
│   └── config.toml                    # project_id coldbrew-e2e, ports 55421/55422, unneeded services off, signing key
├── harness/                           # Python package (the CLI)
│   ├── __main__.py                    # up | down | status | seed | reset | tick | test
│   ├── settings.py                    # builds .state/harness.env; never reads app .env files
│   ├── safety.py                      # gate (R8): local-only URLs, empty provider keys, ENVIRONMENT=e2e
│   ├── certs.py                       # test CA + localhost cert + PKCS#12 + bundle.pem (R5)
│   ├── services.py                    # Docker/GreenMail/Supabase/API/frontend start, stop, health, port checks
│   ├── db.py                          # migrations (DB_SCHEMA=outreach), Lead Intel tables, reset
│   ├── fixtures.py                    # mailboxes, accounts, seed set (data-model §2–4)
│   ├── seed.py                        # writes the seed set; Auth users via local admin API
│   ├── clock.py                       # forward-only test clock (R6)
│   ├── mail.py                        # read/append/purge mailboxes over IMAP (+ GreenMail admin API)
│   └── ticks.py                       # send/read/warm passes with stand-in follow-up writer (R7)
├── backend/                           # pytest suite (run with cwd=e2e, backend importable by path)
│   ├── conftest.py                    # safety gate, reset per test module, api client with real tokens
│   ├── test_mailboxes.py              # US2 sc.1, FR-013
│   ├── test_enroll.py                 # FR-014 skip reasons
│   ├── test_send_and_thread.py        # US2 sc.2–3, FR-015–016
│   ├── test_limits_and_window.py      # US2 sc.4–5, FR-017
│   ├── test_dry_run.py                # US2 sc.6, FR-020
│   ├── test_inbound.py                # US3 sc.1–7, FR-018
│   ├── test_warmup.py                 # US4, FR-019
│   └── test_harness_safety.py         # US1 sc.2–4, FR-004–006
├── browser/                           # Playwright suite (own package.json + lockfile)
│   ├── package.json
│   ├── playwright.config.ts           # baseURL http://localhost:3100, Chromium, trace+screenshot on failure
│   └── tests/
│       ├── sign-in.spec.ts            # US5 sc.1
│       ├── mailbox.spec.ts            # US5 sc.2, sc.5 (Sales read-only)
│       └── campaign.spec.ts           # US5 sc.3–4 (tick via harness CLI)
├── .gitignore                         # .venv/, .state/, browser/node_modules/, browser/test-results/
└── README.md                          # = quickstart

email-outreacher-backend-master/       # CHANGED (contracts/product-changes.md §1)
├── config.py                          # + mail_host_allowlist, mail_host_allow, production validator
├── services/mail_check.py             # public_host honours the allowlist
├── .env.example                       # + MAIL_HOST_ALLOWLIST= (documented, empty)
└── tests/test_mail_check_allowlist.py # NEW unit tests (behaviour table)

email-outreacher-master/               # CHANGED (contracts/product-changes.md §2)
├── next.config.ts                     # distDir from NEXT_DIST_DIR, default .next
└── .gitignore                         # + /.next-e2e/
```

**Structure Decision**: Keep both apps as they are and add a sibling `e2e/` folder that owns all harness code,
fixtures and both E2E suites. The backend's own `pytest` (which collects `tests/`) and the frontend's scripts are
unaffected. Only the two contract-listed app changes touch app folders.

## Flow of one backend E2E test (example: reply stops the lead)

```text
reset → seed
API (real token for manager@coldbrew.test, X-Coldbrew-Secret)
  POST /senders send1@coldbrew.test (localhost:3465/3993 ssl) → POST /senders/{id}/test → status ok
  POST /campaigns (3 steps, schedule all days 00:00–23:59 UTC) → PATCH status active
  POST /campaigns/{id}/enrollments [lead1, lead2]
tick send (now = T0)            → lead1@leads.test INBOX has email 1        (IMAP read)
mail.append_at(send1 INBOX, reply from lead1, In-Reply-To = email 1)
tick read (now = T0 + 1h)       → eo_inbound_events: reply; lead1 enrollment stopped
tick send (now = T0 + 3d)       → lead2 gets follow-up in thread; lead1 gets nothing
```

## Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Pinned Supabase CLI can't make local Auth sign with ES256/RS256 | Backend refuses every token; browser + API tests blocked | First task is a spike that signs in and calls `/api/v1/me`; pick a CLI version that supports signing keys (R2) |
| GreenMail's TLS keystore options differ from expected | No certificate-checked TLS | Spike task; fallback: GreenMail behind a tiny TLS-terminating proxy container with the test cert |
| Docker Desktop memory on Windows (Supabase stack + GreenMail + Next build) | Slow or failed `up` | Exclude unused Supabase services; document 4 GB minimum for Docker |
| Next.js agent-upgrade nudge stops `next build`/`next start` once when run by an AI agent | Harness `up` fails once under an agent | Harness retries the frontend build once; people running it by hand aren't affected (R9) |

## Follow-ups

- Phase 1 spec (sending rules: follow-up priority, stop rules + company stop, blacklist/bounce list, unsubscribe link,
  campaign limits/hours/tags, needs attention) will add its scenarios to `e2e/backend` and `e2e/browser`.
- Ratify a constitution (`/sp.constitution`) so later plans have real gates.

📋 Architectural decision detected: test harness = Supabase local stack + GreenMail with a test-only mail-host
allowlist (ENVIRONMENT=e2e) instead of mocks or a second cloud project. Document reasoning and tradeoffs? Run
`/sp.adr e2e-harness-architecture`

## Complexity Tracking

No constitution violations to justify.
