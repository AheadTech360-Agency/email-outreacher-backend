# Feature Specification: Security and Team (Phase 7)

**Feature Branch**: `008-security-team`
**Created**: 2026-11-30
**Status**: Draft
**Input**: User description: "Security and team for the sending dashboard, like CheapSequencer's Settings (reference §8: Security with active sessions and 'sign out all other sessions'; Team; API; Webhooks). User decisions (2026-11-30):
- all four are in scope;
- team changes are admins only, reusing Coldbrew's existing user management;
- 'sign out other sessions' takes effect immediately;
- API keys are read-only;
- webhook signing secrets are kept in Supabase Vault (a new Vault approval beyond mailbox passwords).

The user accepted that sessions and team touch Coldbrew's sign-in, an exception to 'the rest of Coldbrew untouched'. Tests first in the harness. Python stack, no Rust, no OAuth, nothing pushed, Next.js 16.4.3, no new packages, CheapSequencer untouched, no paid service in the harness, short harness runs."

## Context

The sending dashboard now does everything a CheapSequencer workspace does for sending. Its Settings page still lacks the four things CheapSequencer's settings have:

- **Team**: who is in the workspace and with what role. Coldbrew already manages people and roles, on the main app's admin-only Users page. The sending dashboard has no view of it.
- **Security**: where each person is signed in. Signing out only ends the session on the device used. A lost laptop stays signed in.
- **API**: there's no way for another tool to read campaign numbers. People export by hand.
- **Webhooks**: nothing tells another system when a lead replies, bounces or unsubscribes. Someone has to watch the Master Inbox.

**Users**:
- **Admins** manage the team, create and revoke API keys, and set up webhooks.
- **Everyone** sees the team, and manages their own sessions.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See and sign out my sessions (Priority: P1)

Anyone opens **Settings → Security** and sees where they are signed in:
- each session's device and browser (from what it reported), its IP address, when it started and when it was last used;
- the current session, marked "This device".

They can sign out one session, or press **Sign out all other sessions**. A signed-out device is refused on its very next request and has to sign in again. The current session stays signed in.

**Why this priority**: a lost or shared device signed in to the dashboard can send email from company mailboxes. Ending that at once is the security feature people expect first.

**Independent Test**: in the harness:
- sign the same account in twice (two sessions);
- list sessions from one: both are shown, one marked current;
- sign out the other: its token is refused at once, the current one still works;
- "sign out all others" with three sessions leaves only the current one.

**Acceptance Scenarios**:

1. **Given** a person signed in on two devices, **When** they open Security on one, **Then** they see two sessions, with "This device" on the one they're using.
2. **Given** they sign out the other session, **When** that device makes its next request, **Then** it is refused as signed out, and it must sign in again.
3. **Given** three sessions, **When** they press "Sign out all other sessions", **Then** only the current one remains, and the others are refused at once.
4. **Given** someone else's session, **When** a person tries to sign it out, **Then** it is refused. People only manage their own sessions.

---

### User Story 2 - Webhooks for replies, bounces and unsubscribes (Priority: P1)

An admin opens **Settings → Webhooks** and adds an endpoint:
- a URL;
- the events it wants: reply, interested (tagged), bounce, unsubscribe, out of office.

Coldbrew shows the endpoint's **signing secret once**. From then on, each matching event is sent to the URL as a signed message. The receiver can check the signature to know it came from Coldbrew.

The admin sees each endpoint's recent deliveries (event, time, response code, attempts). Failed deliveries are retried with growing waits. They can send a test event, rotate the secret, pause or delete the endpoint.

**Why this priority**: replies and unsubscribes reaching the CRM without anyone copying them is the main reason teams ask for webhooks.

**Independent Test**: in the harness, a local receiver stands in for the customer's server. Then:
- a lead replies, is tagged Interested, bounces and unsubscribes;
- the receiver gets one signed message per subscribed event, with the lead, campaign, mailbox and time;
- the signature checks out with the shown secret;
- a receiver that fails twice and then accepts gets the message on the third attempt;
- unsubscribed event types aren't sent.

**Acceptance Scenarios**:

1. **Given** an endpoint subscribed to reply and unsubscribe, **When** a lead replies, **Then** the receiver gets one "reply" message with the lead's email, the campaign, the mailbox and the time. Its signature verifies with the endpoint's secret.
2. **Given** the receiver answers with an error, **When** Coldbrew retries, **Then** it tries again after growing waits, up to 6 attempts. Each attempt shows in the deliveries list with its response code.
3. **Given** an event type the endpoint didn't choose, **When** it happens, **Then** nothing is sent to that endpoint.
4. **Given** the admin rotates the secret, **When** the next event is sent, **Then** it is signed with the new secret, shown once.
5. **Given** a paused endpoint, **When** events happen, **Then** nothing is sent until it's resumed. Events while paused aren't replayed.

---

### User Story 3 - Read-only API keys (Priority: P2)

An admin opens **Settings → API** and creates a key with a name. Coldbrew shows the key **once**. With it, another tool can **read**, for this workspace only:
- campaigns, with their status and totals;
- a campaign's analytics;
- the mailboxes with today's capacity;
- leads' status in campaigns.

It can change nothing. The list shows each key's name, the first characters, when it was created and last used, and who created it. An admin can revoke a key, and it stops working at once.

**Why this priority**: reporting tools want numbers without a person exporting them. Read-only keeps the risk low.

**Independent Test**: in the harness:
- create a key;
- read campaigns and analytics with it: the numbers equal what the dashboard shows;
- any change with it is refused;
- another workspace's data isn't reachable;
- after revoking it, every call is refused;
- the key is never shown again and isn't stored in readable form.

**Acceptance Scenarios**:

1. **Given** a new key, **When** a tool reads the campaigns list with it, **Then** it gets this workspace's campaigns, with the same totals the dashboard shows.
2. **Given** the key, **When** the tool tries to create, change or delete anything, **Then** it is refused.
3. **Given** a revoked key, **When** it's used, **Then** it is refused.
4. **Given** the keys list, **When** an admin opens it, **Then** they see names, first characters, created and last used dates, and the creator, never a whole key.

---

### User Story 4 - The team, from the sending dashboard (Priority: P2)

**Settings → Team** lists the workspace's people, with their role (Admin, Management, Sales, Prospector), status (Active, Invited, Deactivated) and when they were last active.

Admins can, as on the main app's Users page:
- add a person with a role;
- change a role;
- deactivate or remove someone.

Everyone else sees the list read-only. The same rules hold: nobody changes their own role, and the last admin can't be removed or demoted.

**Why this priority**: a manager setting up campaigns needs to see who is on the team without leaving the dashboard. Managing people stays with admins, as today.

**Independent Test**: in the harness:
- an admin adds a Sales person, changes them to Management, then deactivates them; each change shows in the list and in the main app's Users data;
- a manager sees the list but every change is refused;
- the last-admin and own-role rules hold.

**Acceptance Scenarios**:

1. **Given** an admin, **When** they add "Pat" as Sales, **Then** Pat appears as Invited with role Sales, and can sign in.
2. **Given** a manager, **When** they open Team, **Then** they see everyone, with no add, change or remove controls. Any such request is refused.
3. **Given** one admin left, **When** they try to remove themselves or change their own role, **Then** it is refused with the reason.

---

### Edge Cases

- **Expired token, live session**: refreshing works as today. Only signed-out sessions are refused.
- **The session check costs a lookup per request**: it is cached briefly, but a sign-out must still take effect on the next request (the cache entry for that session is dropped at sign-out).
- **Old tokens without a session id** (issued before this phase): treated as their session being unknown. They keep working until they expire, at most an hour.
- **Webhook receiver slow or down**: deliveries time out after 10 seconds and are retried. Sending and reading never wait for webhooks.
- **Webhook URL**: must be https in production. In the harness a local http receiver is allowed. Private addresses are refused in production.
- **Many events at once** (a bulk unsubscribe): each is its own message, delivered in order per endpoint where possible.
- **A deleted endpoint with deliveries pending**: they are dropped.
- **An API key used by a removed admin's tool**: keys belong to the workspace, not the person. A removed admin's keys keep working until an admin revokes them. The list shows who created each.
- **Rate**: API keys are limited to 60 requests a minute per key, and answers beyond that are refused with "try later".

## Requirements *(mandatory)*

### Functional Requirements

**Sessions**

- **FR-001**: Every signed-in person MUST be able to list their own sessions: device, browser, IP, started, last used, and which is the current one.
- **FR-002**: A person MUST be able to sign out one of their sessions, or all except the current one. A signed-out session MUST be refused on its next request.
- **FR-003**: Nobody MUST be able to see or end another person's sessions through this feature.

**Webhooks**

- **FR-004**: Admins MUST be able to add, edit (URL, events), pause, resume, test and delete webhook endpoints. Other roles MUST NOT see secrets or change endpoints.
- **FR-005**: The events MUST be: reply, interested (a tag set by a person or the AI), bounce, unsubscribe and out of office. Each message MUST carry the event, its time, the lead (email, name), the campaign, the mailbox and the conversation link.
- **FR-006**: Each message MUST be signed with the endpoint's secret so the receiver can verify origin and freshness. The secret MUST be shown only when created or rotated, and kept encrypted (in Vault).
- **FR-007**: Failed deliveries MUST be retried with growing waits, up to 6 attempts. Every attempt MUST be recorded and visible to admins for 30 days.
- **FR-008**: Delivering webhooks MUST NEVER delay or block sending, reading or the Master Inbox.

**API keys**

- **FR-009**: Admins MUST be able to create (named) and revoke workspace API keys. A key MUST be shown once and stored only in a form that can't be read back.
- **FR-010**: A key MUST only read this workspace's campaigns, campaign analytics, mailboxes with capacity, and leads' campaign status. Any change MUST be refused. A revoked key MUST be refused at once.
- **FR-011**: Key use MUST record "last used", and be limited to 60 requests a minute per key.

**Team**

- **FR-012**: Everyone MUST be able to see the workspace's people with role, status and last active.
- **FR-013**: Only admins MUST be able to add people, change roles, deactivate and remove. The existing rules (no own role change, last admin kept) MUST hold. The same data MUST show on the main app's Users page.

**Scope**

- **FR-014**: Sign-in itself (email and password), roles' meanings and everything else in Coldbrew MUST behave as before. The changes outside the sending dashboard are only the session check on requests and the team data the Users page already uses. CheapSequencer stays untouched.

### Key Entities

- **Session**: an existing sign-in session (from the sign-in service): person, device or browser, IP, started, last used.
- **Webhook endpoint**: workspace, URL, events, status (active or paused), a secret kept in Vault, created by.
- **Webhook delivery**: endpoint, event, payload, attempts, last response code, next try, delivered or failed.
- **API key**: workspace, name, prefix (first characters), a one-way hash of the key, created by, created, last used, revoked.
- **Team member**: the existing user and membership records.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A signed-out session is refused on its very next request, with zero requests getting through after sign-out in the harness.
- **SC-002**: In the harness, each subscribed event reaches the receiver exactly once when it accepts, with a valid signature, and is retried up to 6 times when it fails. No unsubscribed event is ever sent.
- **SC-003**: An API key reads numbers identical to the dashboard's for the same campaign, and 100% of change attempts with a key are refused.
- **SC-004**: Zero secrets (API keys, webhook secrets) are readable from the database or any list after creation.
- **SC-005**: All existing suites (harness Phases 0–6, backend unit, frontend) still pass.

## Assumptions

- **Team management** reuses Coldbrew's existing user management (admins only), shown inside the sending dashboard. No new roles.
- **Session details** come from what the sign-in service already records for each session (device string, IP, times). A session is identified from the access token.
- **The webhook signature** follows the scheme Coldbrew already verifies for incoming webhooks (timestamp plus HMAC-SHA256), so customers get a familiar, documented format.
- **Delivery** uses the existing background worker, with a delivery record per attempt. The retry waits are 1 minute, 5 minutes, 30 minutes, 2 hours and 6 hours.
- **API key format**: `cbk_` plus random characters. Only a one-way hash and the first 8 characters are stored.
- **The read API** returns the same shapes the dashboard's own endpoints return, under a separate path for key access.

## Out of Scope

- Two-factor sign-in, single sign-on, OAuth.
- Keys that can change things, per-key scopes beyond read-only.
- Billing and custom fields (CheapSequencer pages not seen).
- Ending other people's sessions (admins can deactivate a person instead).

## Dependencies

- The sign-in service's session records and its admin API (already used for creating users).
- Supabase Vault (newly approved for webhook secrets).
- The background worker and scheduler.
- Phases 1–6 events: replies, tags, bounces and unsubscribes.
- The Phase 0 harness, with a local webhook receiver added.
