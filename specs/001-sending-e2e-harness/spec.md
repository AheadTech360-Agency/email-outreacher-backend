# Feature Specification: Sending Dashboard E2E Test Harness (Phase 0)

**Feature Branch**: `001-sending-e2e-harness`
**Created**: 2026-11-25
**Status**: Draft
**Input**: User description: "Sending dashboard E2E test harness (Phase 0). Coldbrew's own sending (email-outreacher-backend-master: services/own_sending.py, own_mail.py, warmup.py, mail_check.py, routers/senders.py, campaigns.py, own_settings.py; frontend email-outreacher-master/app/config) must be testable end to end against a real mail server instead of mocks. Provide a local, Docker-based harness with a real SMTP + IMAP test server (e.g. GreenMail) that has several test mailboxes, a test database for Coldbrew's eo_ tables (and the Lead Intel tables it reads) plus a stand-in for Supabase Vault, and a way to run the scheduler (send_due), inbox reader (read_inboxes) and warmer ticks on demand. On top of it: backend E2E tests (mailbox add + test, enroll leads into a campaign, live send lands in the recipient inbox, follow-up threads as a reply, a reply / bounce / unsubscribe / out-of-office sent back is classified and stops the lead, warm-up mail exchanged and filtered) and browser E2E tests with Playwright on the sending dashboard (sign in, add a mailbox, create a campaign, enroll leads, see activity). It must never touch the real Supabase project or send real email; OWN_SENDING_LIVE only on inside the harness. One command starts the harness and one runs the suite, on Windows. Scope: only the sending dashboard; the rest of Coldbrew is not changed. Constraints: Python stack (no Rust), no OAuth mailboxes, open/click tracking off, nothing pushed to GitHub, Next.js stays 16.4.3. Reference: specs/sending-dashboard/cheapsequencer-reference.md."

## Context

Coldbrew's sending dashboard already has its own sending engine: mailboxes (send + read), campaigns with steps,
a scheduler that sends due steps, an inbox reader that recognises replies, bounces, unsubscribes and auto-replies,
and an email warmer. Today it is only checked with simulated mail, and real sending is switched off ("dry run").
Every later phase (follow-up priority, stop rules, bounce list, master inbox, analytics) changes this engine, and
each change must be proven against real mail before it is trusted with real leads.

This phase builds that proving ground. It adds no new product behaviour for end users. Its users are the people
building and reviewing Coldbrew (the team), who need confidence that "a change to sending works and breaks nothing".

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Start an isolated, safe test environment with one command (Priority: P1)

A developer on Windows starts the whole test environment with a single command: a real mail server with several
test mailboxes, an empty test database with Coldbrew's sending tables and the Lead Intel tables it reads, a secure
password store equivalent to the one production uses, and a sign-in service with test accounts. Nothing in it can
reach the real database, the real sign-in project, or any real inbox on the internet.

**Why this priority**: Every other story runs inside this environment. Without a guaranteed-isolated environment,
switching real sending on in tests would risk emailing real people or changing production data.

**Independent Test**: Run the start command on a clean Windows machine with the container runtime installed; confirm
all services report ready, the test mailboxes accept sign-in, and the database holds the sending tables at the latest
migration. Then point the environment at a non-local database address and confirm it refuses to start.

**Acceptance Scenarios**:

1. **Given** a machine with the container runtime running and no harness started, **When** the developer runs the
   start command, **Then** within 3 minutes the mail server, test database, password store and sign-in service are
   ready and the command prints how to reach each.
2. **Given** the harness is running, **When** the developer runs the start command again, **Then** it reports the
   harness is already running and changes nothing.
3. **Given** the harness configuration names a database, sign-in project or mail host that is not part of the local
   harness, **When** the start command or the suite runs, **Then** it stops before connecting and says which setting
   is unsafe.
4. **Given** the harness is running, **When** the developer runs the stop command, **Then** every harness service
   stops and its test data is removed.

---

### User Story 2 - Prove an email campaign sends for real, in order, in one thread (Priority: P1)

The suite creates a sending mailbox and tests its connection, creates a campaign with a first email and follow-ups,
enrolls test leads that have approved first emails, and runs the scheduler with real sending switched on. It then
checks each recipient's test inbox: the first email arrived with the right sender name, subject, body and signature,
and each follow-up arrived later as a reply in the same conversation.

**Why this priority**: Sending is the core of the product. This is the first time the engine's real sending path is
exercised end to end.

**Independent Test**: Run only the sending tests; they pass when every expected email is found in the recipient test
inboxes with the expected content and threading, and the campaign shows each lead as completed.

**Acceptance Scenarios**:

1. **Given** a sending mailbox added with correct details, **When** its connection is tested, **Then** it is marked
   connected; **and given** a wrong password, **Then** it is marked failed with a clear reason and nothing is sent.
2. **Given** an active campaign with three steps and two enrolled leads, **When** the scheduler runs at a time inside
   the campaign window, **Then** each lead's first email lands in that lead's test inbox exactly once.
3. **Given** the first emails were sent, **When** the test clock moves past each step's wait and the scheduler runs,
   **Then** each follow-up lands in the same conversation as the first email (it references the first email and its
   subject is the reply form of it).
4. **Given** a mailbox has reached its daily limit, **When** the scheduler runs, **Then** no further email is sent
   from it that day.
5. **Given** the scheduler runs outside the campaign window, **Then** nothing is sent and the next send is moved into
   the next window.
6. **Given** real sending is switched off, **When** the scheduler runs, **Then** nothing reaches any test inbox and a
   dry-run record is kept instead.

---

### User Story 3 - Prove replies, bounces, unsubscribes and auto-replies stop the lead (Priority: P1)

After a lead is emailed, the suite drops a message into the sending mailbox's test inbox as if the lead (or their
mail server) answered: a normal reply, a delivery-failure notice, an unsubscribe request, and an out-of-office
auto-reply. It runs the inbox reader and checks each is recognised correctly and that the lead's campaigns stop when
they should, so no further follow-up goes out.

**Why this priority**: Emailing someone after they replied, bounced or asked to stop is the most damaging mistake a
sending tool can make. Later phases (stop rules, bounce list, blacklist) build directly on this.

**Independent Test**: Run only the inbound tests; each answer type produces the expected classification and campaign
state, and running the scheduler afterwards sends nothing more to stopped leads.

**Acceptance Scenarios**:

1. **Given** a lead was sent the first email, **When** a reply from that lead arrives and the reader runs, **Then** it
   is recorded as a reply and every campaign of that lead stops.
2. **Given** a lead was sent the first email, **When** a delivery-failure notice for that address arrives, **Then** it
   is recorded as a bounce and the lead's campaigns stop.
3. **Given** a reply saying the lead wants no more email, **Then** it is recorded as an unsubscribe and the lead's
   campaigns stop.
4. **Given** an out-of-office auto-reply, **Then** it is recorded as an auto-reply and the lead's campaign keeps going.
5. **Given** any of the stopping answers was recorded, **When** the test clock moves past the next step's wait and the
   scheduler runs, **Then** no further email reaches that lead.
6. **Given** the same answer is read twice, **Then** it is recorded once.
7. **Given** the answer lands in the mailbox's spam folder, **Then** it is still found and recorded.

---

### User Story 4 - Prove the warmer exchanges and filters warm-up mail (Priority: P2)

With two or more warming mailboxes, the suite runs the warmer: warm-up emails are exchanged between the test
mailboxes within each mailbox's daily target, some get replies, warm-up mail found in spam is moved to the inbox, and
the inbox reader never mistakes warm-up mail for a lead's reply.

**Why this priority**: Warm-up protects mailbox reputation, but a bug here hurts reputation slowly rather than
emailing real leads wrongly, so it follows the sending and stopping stories.

**Independent Test**: Run only the warm-up tests; warm-up messages appear between test mailboxes within targets, and
no warm-up message is recorded as a lead reply.

**Acceptance Scenarios**:

1. **Given** two warming mailboxes and warm-up switched on in the harness, **When** the warmer runs over a simulated
   day, **Then** each mailbox sends no more than its daily target and receives warm-up mail from the other.
2. **Given** a warm-up message sits in a mailbox's spam folder, **When** the warmer's engage step runs, **Then** the
   message is moved out of spam and recorded as found in spam.
3. **Given** warm-up mail is in a sending mailbox, **When** the inbox reader runs, **Then** none of it is recorded as a
   reply, bounce or unsubscribe.

---

### User Story 5 - Prove the dashboard flow works in a real browser (Priority: P2)

A browser test signs in to the sending dashboard with a test account, adds a mailbox through the form and tests it,
creates a campaign with steps, enrolls seeded leads, triggers a scheduler run, and sees the sends appear on the
activity page.

**Why this priority**: The backend stories prove the engine; this proves the screens people actually use are wired
to it. It is P2 because most risk in the coming phases is in the engine.

**Independent Test**: Run only the browser suite against the running harness; it passes when each screen shows the
expected result, and on failure it keeps a screenshot and a recording of the steps.

**Acceptance Scenarios**:

1. **Given** a test account with the Management role, **When** it signs in to the sending dashboard, **Then** the
   overview page loads.
2. **Given** the signed-in account, **When** it adds a mailbox with the harness's test details and tests it, **Then**
   the mailbox shows as connected.
3. **Given** a connected mailbox and seeded leads with approved first emails, **When** the account creates a campaign,
   enrolls the leads and starts it, **Then** the campaign shows those leads as enrolled.
4. **Given** the campaign is running, **When** a scheduler run is triggered, **Then** the activity page shows the sends.
5. **Given** a test account with the Sales role, **When** it opens the mailbox page, **Then** it can see mailboxes but
   cannot add, change or delete them.

---

### User Story 6 - Run the whole suite with one command and read the result (Priority: P3)

A developer runs one command that checks the harness is up, resets the test data, runs the backend and browser suites,
and prints a clear pass/fail summary with links to failure evidence.

**Why this priority**: Convenience on top of the stories above; each suite can already be run on its own.

**Independent Test**: Run the command twice in a row; both runs start from the same clean data and give the same result.

**Acceptance Scenarios**:

1. **Given** the harness is running, **When** the developer runs the suite command, **Then** it prints passed, failed
   and skipped counts per suite and exits with failure if any test failed.
2. **Given** the harness is not running, **When** the suite command runs, **Then** it stops at once and says to start
   the harness first.
3. **Given** a previous run failed halfway, **When** the suite runs again, **Then** it starts from clean test data.

### Edge Cases

- The container runtime is not installed or not running: the start command says so and how to fix it.
- A port the harness needs is already in use: the start command names the port and the program likely using it.
- The developer's normal `.env` (with the real database and sign-in project) is present: the harness ignores it and
  uses only its own settings; the safety check in Story 1 still applies.
- A test mailbox's server is slow: tests wait for mail up to a fixed limit, then fail with which inbox and which
  message were expected.
- The production-style refusal of private or local mail hosts stays in force everywhere except inside the harness,
  where only the harness's own mail server is allowed.
- Certificate checks on mail connections stay on in the harness: the harness's mail server presents a certificate the
  harness trusts, rather than checks being switched off.
- Tests must not depend on the time of day they run: campaign windows and waits are driven by the test clock.
- A lead with no approved first email, or on the do-not-contact list, is skipped at enrollment and the test checks
  the stated reason.
- Two scheduler runs started together never send the same step twice.

## Requirements *(mandatory)*

### Functional Requirements

**Environment and safety**

- **FR-001**: The harness MUST start, with one command on Windows, a real mail server offering sending and reading for
  at least 6 test mailboxes, a test database, a secure password store equivalent to production's, and a sign-in
  service with test accounts.
- **FR-002**: The harness MUST provide one command to stop it and remove its test data.
- **FR-003**: The test database MUST hold Coldbrew's sending tables at the latest migration and the Lead Intel tables
  Coldbrew reads, created from the project's own migration history and table definitions.
- **FR-004**: The harness MUST refuse to start or run tests if any database, sign-in, password store or mail address it
  is given is not part of the local harness.
- **FR-005**: Real sending, real warm-up and real social sending switches MUST be on only inside the harness and MUST
  stay off by default everywhere else.
- **FR-006**: The rule that refuses private or local mail hosts MUST remain in force outside the harness; inside the
  harness only the harness's own mail server may be allowed, and that allowance MUST be impossible to enable in the
  production environment.
- **FR-007**: Secure (encrypted) connections with certificate checks MUST be used for every mail connection in the
  harness, exactly as in production.
- **FR-008**: The harness and its suites MUST NOT call any outside paid service (AI, people data, scraping, sending
  providers); wherever the engine would call one, the tests MUST supply a fixed stand-in answer.

**Control**

- **FR-009**: Tests MUST be able to run one scheduler pass, one inbox-reader pass and one warmer pass on demand.
- **FR-010**: Tests MUST be able to set the time each pass sees, so that waits of days and send windows can be tested
  in seconds and at any time of day.
- **FR-011**: Tests MUST be able to seed a workspace with test users (Admin, Management, Sales), an ICP, leads and
  approved first emails, and MUST start each run from clean data.
- **FR-012**: Tests MUST be able to read any test mailbox's inbox and spam folder, and to drop a message into either.

**Backend end-to-end coverage**

- **FR-013**: The suite MUST cover adding a mailbox and testing its connection, with both a correct and a wrong password.
- **FR-014**: The suite MUST cover enrolling leads, including the skip reasons: no email address, already in a running
  campaign, on the do-not-contact list, already replied/bounced/unsubscribed, no approved first email.
- **FR-015**: The suite MUST cover real delivery of the first email and its content (sender name, subject, body,
  signature, unsubscribe header).
- **FR-016**: The suite MUST cover follow-ups arriving in the same conversation after their wait.
- **FR-017**: The suite MUST cover daily limits per mailbox and per workspace, the random gap between sends from one
  mailbox, the send window and the pause switch.
- **FR-018**: The suite MUST cover recognising a reply, a bounce, an unsubscribe and an out-of-office message, the
  resulting campaign state, and that nothing more is sent to a stopped lead.
- **FR-019**: The suite MUST cover warm-up exchange within targets, rescue from spam, and that warm-up mail is never
  recorded as a lead's answer.
- **FR-020**: The suite MUST cover dry-run mode sending nothing.

**Browser end-to-end coverage**

- **FR-021**: The browser suite MUST cover sign-in, adding and testing a mailbox, creating a campaign with steps,
  enrolling leads, starting the campaign and seeing sends on the activity page.
- **FR-022**: The browser suite MUST cover that a Sales account can view but not change mailboxes.
- **FR-023**: On any browser test failure, a screenshot and a step recording MUST be kept for that test.

**Running and reporting**

- **FR-024**: One command MUST run both suites and print pass/fail/skip counts per suite, exiting with failure if any
  test failed.
- **FR-025**: Running the harness and suites MUST NOT change any Coldbrew screen or behaviour outside the sending
  dashboard, and MUST NOT require changing the developer's normal `.env` / `.env.local`.
- **FR-026**: Instructions to start, run and stop the harness MUST be written for a developer on Windows.

### Key Entities

- **Test mailbox**: an address on the harness's mail server with a password; used as a sending mailbox, a warming
  mailbox, or a lead's inbox. Has an inbox and a spam folder.
- **Test account**: a sign-in for the dashboard with a role (Admin, Management, Sales) and workspace access.
- **Seed set**: the workspace, ICP, leads (each tied to a test mailbox as their address) and approved first emails a
  test starts from.
- **Test clock**: the time a scheduler, reader or warmer pass is told it is.
- **Harness settings**: the addresses and switches the harness runs with, kept apart from the developer's normal
  settings and checked for safety (FR-004).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A developer on a clean Windows machine with the container runtime installed has the harness running in
  under 3 minutes with one command and no manual edits.
- **SC-002**: The full backend suite finishes in under 5 minutes and the browser suite in under 10 minutes.
- **SC-003**: Every acceptance scenario in Stories 1–5 has at least one automated test, and all pass on the current
  sending engine (any that fail reveal existing bugs and are reported, not hidden).
- **SC-004**: Ten consecutive runs of the full suite on the same machine give the same result (no flaky tests).
- **SC-005**: Zero emails leave the developer's machine and zero rows change in the real database during any harness
  run, verified by the safety check and by the harness having no route to outside mail or the real project.
- **SC-006**: When a test fails, the developer can tell which scenario failed and why from the summary alone, in
  under 1 minute.

## Assumptions

- The developer has a container runtime (Docker Desktop) on Windows; it is already installed on this machine.
- The user named GreenMail and Playwright as examples; the final tool choices are made in the plan, but the harness
  must be free and run locally.
- Delivery-failure notices are simulated by dropping a realistic failure notice into the sending mailbox, since a local
  mail server does not generate them on its own.
- AI-written follow-ups use a fixed stand-in text in tests (FR-008), so no AI calls are made.
- The suites run locally only. Running them in a hosted pipeline is out of scope until the user allows pushing to GitHub.
- The existing unit tests keep running as they do now; this harness adds to them and does not replace them.
- The test accounts and seed data are fictional and live only inside the harness.

## Out of Scope

- Any new sending behaviour (follow-up priority, stop rules, bounce list, master inbox, analytics): these are later
  phases and will add their own tests to this harness.
- LinkedIn and Instagram (social) campaigns: their provider cannot be run locally; they stay covered by existing tests.
- OAuth mailboxes, open and click tracking, and any change outside the sending dashboard.
- Load or volume testing.

## Dependencies

- The sending engine and dashboard as they exist on 2026-11-25 (migrations up to 0045).
- The feature reference in `specs/sending-dashboard/cheapsequencer-reference.md` for later phases' tests.
