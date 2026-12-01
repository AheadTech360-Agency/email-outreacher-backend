# Feature Specification: Go-Live Runbook (Phase 8)

**Feature Branch**: `009-go-live`
**Created**: 2026-12-01
**Status**: Draft
**Input**: User decision (2026-11-30): "Runbook + checks, switch aap". A go-live checklist, a production config check, worker and schedule setup instructions, and a dry-run path. The user sets Railway's environment variables and turns on live sending themselves. Claude never turns on live sending or spends money.

## Context

Phases 0–7 built and tested the sending dashboard end to end on a local harness. Nothing has run against real mailboxes or the production database yet:

- The live switches (`OWN_SENDING_LIVE`, `OWN_WARMUP_LIVE`) are off by default.
- The production database hasn't had migrations 0036–0054.
- Several new settings (webhooks, sessions, API keys) need production values or grants.

A mistake at go-live costs real reputation: the wrong mailbox, sending in a burst, or emailing a do-not-contact address. So go-live needs two things:
- a checklist people follow in order;
- a check that proves the configuration is right before anything is switched on.

**Users**: the owner, or an admin with Railway access, who deploys and switches sending on.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Check production before switching on (Priority: P1)

The admin runs one command against production. It reports, line by line, **PASS**, **WARN** or **FAIL** with the reason:
- required settings are present (never printing their values);
- the database is at the latest migration;
- the sign-in session check can read what it needs;
- Vault is reachable;
- the worker's broker is reachable;
- unsafe test settings are off (http webhooks);
- the live switches' current state;
- at least one connected sending mailbox exists;
- the links in emails point at the real dashboard over https.

It changes nothing. It exits non-zero on any FAIL.

**Why this priority**: the switch is only safe once this is clean.

**Independent Test**: run it against the local harness.
- It passes the harness-appropriate checks.
- It flags the harness's http webhook allowance as a FAIL for production.
- It prints no secret value: the check's output is scanned for every secret it read.

**Acceptance Scenarios**:

1. **Given** production with a missing `API_SECRET`, **When** the check runs, **Then** it reports FAIL: "API_SECRET is not set", and exits 1. A missing `UNSUBSCRIBE_SECRET` is a WARN (it falls back to a key derived from `API_SECRET`).
2. **Given** the database is one migration behind, **When** it runs, **Then** it reports FAIL with the current and expected revision.
3. **Given** everything is right with live sending still off, **When** it runs, **Then** every line is PASS, with a WARN "OWN_SENDING_LIVE is off (dry run)", and it exits 0.
4. **Given** any run, **When** its output is searched for the configured secrets, **Then** none appears.

---

### User Story 2 - Follow the go-live checklist (Priority: P1)

The admin opens the runbook and follows it in order:

1. Back up.
2. Run migrations.
3. Set the environment variables.
4. Deploy the API and the worker (with beat), one worker.
5. Run the check.
6. Connect and test one mailbox.
7. Warm.
8. Dry-run a small campaign and read its Activity.
9. Switch live sending on (themselves).
10. Watch the first day.
11. Know how to switch off (the kill switch) and roll back.

Each step says exactly what to do, what success looks like, and what to do if it doesn't.

**Why this priority**: going live is a sequence where order matters (for example, migrations before deploy, and a dry run before live).

**Independent Test**: a person who didn't build the system can follow it on the local harness (with harness values), end to end, to a dry-run campaign, without asking anything.

**Acceptance Scenarios**:

1. **Given** the runbook, **When** a reader looks for how to stop all sending at once, **Then** it's one clearly marked step: set `OWN_SENDING_LIVE=false` and redeploy the worker, or press "Pause sending" in Settings.
2. **Given** a failing migration, **When** the reader follows the rollback step, **Then** it says which revision to downgrade to and what data that drops (none for 0051–0054 except the new tables).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The check MUST be read-only. It MUST change no data, no settings and no switch.
- **FR-002**: The check MUST NEVER print a secret's value, only whether it's set (and length for keys where useful).
- **FR-003**: The check MUST cover:
  - required settings;
  - the migration revision;
  - read access to `auth.sessions`;
  - Vault reachability;
  - the broker;
  - `WEBHOOKS_ALLOW_HTTP` off;
  - https `APP_URL` and `AUTHORIZED_URLS`;
  - the live switches' state;
  - connected sending mailboxes per workspace;
  - the response cache length versus immediate sign-out (WARN when on).
- **FR-004**: The check MUST exit 0 with no FAIL, and 1 with any FAIL. WARNs don't fail it.
- **FR-005**: The runbook MUST give the order, each step's success sign, and its recovery. It MUST include the kill switch and rollback.
- **FR-006**: Nothing in this phase turns on live sending, sends an email, or spends money.

### Key Entities

- **Check result**: name, level (PASS, WARN or FAIL), message (no secret values).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The check completes in under 30 seconds and reports at least 12 named checks.
- **SC-002**: Zero secret values appear in the check's output (verified by a test).
- **SC-003**: Following the runbook on the harness reaches a dry-run campaign with zero questions.
- **SC-004**: All existing suites still pass.

## Assumptions

- Railway hosts the API, the worker (with beat inside, one replica) and Redis, as `README.md` describes.
- The production database is Supabase Postgres, with the `outreach` schema and Vault.
- The user (or their admin) performs every production change.

## Out of Scope

- Deploying, setting variables, or switching anything in production on the user's behalf.
- Buying mailboxes or domains, and DNS (SPF, DKIM, DMARC) changes. The runbook lists them as prerequisites to verify.
