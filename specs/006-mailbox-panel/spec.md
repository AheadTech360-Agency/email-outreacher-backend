# Feature Specification: Mailbox Panel (Phase 5)

**Feature Branch**: `006-mailbox-panel`
**Created**: 2026-11-30
**Status**: Draft
**Input**: User description: "Mailbox panel for Coldbrew's own sending (Phase 5), on the sending dashboard only (mailboxes page and its components; backend own-sending and Phase 4's analytics definitions). Reference: CheapSequencer reference §3 (Inboxes): list with used/limit today and warmup status; a side panel per mailbox with Overview (capacity today resetting at 00:00 UTC with warmup, campaigns and total; sending activity today, yesterday, 7 and 30 days with a 30-day chart; a failed-send note; campaign outcomes over 30 days) and a Warmup tab (daily warmup limit, status, score). Every number uses Phase 4's definitions. Everyone sees the panel; editing stays with Management and admins. Tests first in the harness against the real mail server, plus a speed check. Python stack, no Rust, no OAuth, tracking off, nothing pushed, Next.js stays 16.4.3, no new packages, the rest of Coldbrew unchanged, CheapSequencer untouched, no paid service in the harness, short harness runs."

## Context

Phases 1–4 made campaigns send, stop, answer, vary and report like CheapSequencer. The mailbox pages still show only part of each mailbox's story. Today:

- **Sending mailboxes** list each mailbox with its status, tags, today's sends against its daily limit, and when its connection was last checked. The last error only shows on hover.
- **Warming mailboxes** list today's warm-up sends against the day's target, 7-day inbox placement, and replies and rescues, with a summary for the whole pool.
- Clicking a row opens the edit form, and only for Management and admins. Nobody can see one mailbox's sending history, its failed sends, or how its campaign emails did.

The questions this leaves open:

- Is this mailbox the one that bounces, or the one people answer?
- How many failed sends did it have this month, and why?
- How much room is left today across all sending mailboxes?
- Is this warming mailbox ready, or does it land in spam?

CheapSequencer answers these in one side panel per inbox (reference §3). Coldbrew already records everything the panel needs: campaign and subsequence sends, failed sends with their error, replies, bounces, unsubscribes, warm-up messages with where they landed, and each day's usage.

**Users**:
- **Admins and Management** check deliverability and capacity, and decide which mailbox to pause, fix or move between pools.
- **Sales** check where their replies come from.

Everyone sees the same numbers. Changing a mailbox stays with Management and admins, as today.

**How Coldbrew differs from CheapSequencer**: a Coldbrew mailbox is in either the sending pool or the warming pool, not both. A sending mailbox sends campaign emails and never warm-up emails. A warming mailbox only trades warm-up emails. The panel shows each mailbox the budget it actually has. This phase doesn't change that model (see Assumptions).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Open one mailbox and see how it's doing (Priority: P1)

Anyone on the sending mailboxes page clicks a mailbox. A side panel opens over the list, which stays where it was, showing:

- **Header**: the address, the sender name, the provider, and badges for its status (Connected, Can't connect, Not tested, Paused), its pool and its tags.
- **Capacity today**: emails sent today against the mailbox's daily limit, and how many are left. A note says the count resets at 00:00 UTC.
- **Sending activity**: emails sent today, yesterday, in the last 7 days and in the last 30 days, and a chart of sends per day over 30 days.
- **Campaign outcomes, 30 days**: Sent, Contacted (leads emailed), First contacts (leads whose first email went in the 30 days), Replied (and its share of contacted), Interested, Out of office, Bounced (and its share of sent) and Unsubscribed (and its share of contacted).
- **Campaigns using it**: each campaign that sent from it in the 30 days or that has leads waiting on it, with its status and what it sent from this mailbox.

**Why this priority**: this is the panel itself. Without it nobody can answer "how is this mailbox doing?"

**Independent Test**: in the harness, send a known set of campaign emails from two mailboxes over several days, with known replies, tags, bounces and unsubscribes. Then check that each mailbox's panel shows exactly those numbers, and that the other mailbox's activity isn't in it.

**Acceptance Scenarios**:

1. **Given** a mailbox sent 3 emails today, 2 yesterday and 5 more earlier this month, **When** anyone opens its panel, **Then** activity shows today 3, yesterday 2, 7 days and 30 days as they fall, and the chart has one bar per day matching those counts.
2. **Given** a mailbox's 30-day sends had 1 reply tagged Interested, 1 out-of-office, 1 bounce and 1 unsubscribe, **When** the panel opens, **Then** the outcomes show those counts, and the shares use the same rules as the Analytics dashboard.
3. **Given** a daily limit of 30 and 12 counted sends today, **When** the panel opens, **Then** capacity shows 12 of 30 and 18 left, with the UTC reset note.
4. **Given** the UTC day turns over, **When** the panel opens, **Then** capacity starts again from 0. Yesterday's sends move to "yesterday".
5. **Given** a Sales user, **When** they open the panel, **Then** they see everything, with no edit, pause, move or delete controls.

---

### User Story 2 - See failed sends and why (Priority: P1)

The panel's Overview has a failed-sends note, like CheapSequencer's "3 failed send attempts in the last 30 days". It shows how many sends from this mailbox failed in 30 days and when the latest one failed. It also shows the latest error in full, readable without hovering, plus up to the last 5 failures with time, campaign, lead and error. If the mailbox can't connect, the connection error shows at the top of the panel.

**Why this priority**: failed sends are the first thing to check when a campaign slows down, and today the error is hidden in a hover.

**Independent Test**: in the harness, make a mailbox's sends fail (wrong password at the mail server), then fix it. Check that the panel counts the failures, shows the latest error text, and lists the attempts. Check that a mailbox with no failures says so.

**Acceptance Scenarios**:

1. **Given** 3 failed send attempts in the last 30 days, **When** the panel opens, **Then** it says 3 failed attempts in the last 30 days, with the latest error and time. The recent-failures list shows all 3, newest first.
2. **Given** a failure 31 days ago and none since, **When** the panel opens, **Then** the count is 0, the old failure isn't listed, and the panel says there were no failed sends in 30 days.
3. **Given** the mailbox's connection test failed, **When** the panel opens, **Then** the header shows "Can't connect" and the error from the last check, readable without hovering.

---

### User Story 3 - See room left across all sending mailboxes (Priority: P2)

Above the sending mailboxes list, a capacity summary shows:

- **Connected mailboxes** out of all mailboxes.
- **Sent today** out of the total daily limit of connected, unpaused mailboxes, and how much is left.
- **The workspace's daily cap**, when one is set and it is lower than the summed limits.

Each row's "Today" meter already shows sends against the mailbox's limit. It stays, with a "full" mark when the mailbox has reached its limit.

**Why this priority**: knowing the day's headroom decides whether to start another campaign today. The per-row meters already give part of the answer.

**Independent Test**: in the harness, set up 3 mailboxes (one paused, one failing) with known limits and sends today. Check the summary's totals, that paused and failing mailboxes don't add to the room left, and that the workspace cap limits the total when it is lower.

**Acceptance Scenarios**:

1. **Given** two connected mailboxes with limits 30 and 20 that sent 10 and 20 today, and a paused one with limit 30, **When** the list opens, **Then** the summary says 2 of 3 connected, 30 sent of 50, 20 left. The second mailbox's meter shows it is full.
2. **Given** a workspace daily cap of 40 with the same mailboxes, **When** the list opens, **Then** the summary shows the cap and 10 left, because the cap is reached before the mailboxes' limits.

---

### User Story 4 - Check a warming mailbox's warm-up (Priority: P2)

On the warming mailboxes page, clicking a mailbox opens the same panel. Its first tab is **Warm-up**:

- **Today**: warm-up emails sent against today's target, and the full daily target it is working up to, with how many days are left at today's ramp.
- **7 days**: warm-up emails received, how many landed in the inbox and in spam, the inbox placement share, how many were rescued from spam, and how many were replied to.
- **Warm-up status**, one of:
  - **Ramping**: today's target is still below the full target.
  - **Ready**: the full target is reached and 7-day inbox placement is at least 80%.
  - **Needs review**: 7-day inbox placement is below 80%.
  - **Too early**: fewer than 10 warm-up emails received in 7 days, so placement can't be judged.
- **Warm-up failures, 30 days**: count, latest error and time.
- **A 30-day chart** of warm-up emails sent and received per day.

The list's warming rows also show the warm-up status as a badge.

A sending mailbox's panel has no Warm-up tab, because it doesn't warm. It shows its pool, and for managers the existing "Move to warming" action.

**Why this priority**: CheapSequencer's warm-up status ("Needs review") is what the team checks before moving a mailbox to sending. Coldbrew shows the raw numbers but no verdict.

**Independent Test**: in the harness, run warm-up between connected warming mailboxes over several test days, with known spam landings and rescues. Check each panel's counts, the ramp numbers and each status: Too early at the start, Ramping during the ramp, Needs review with heavy spam, Ready after the ramp with good placement.

**Acceptance Scenarios**:

1. **Given** a warming mailbox on day 3 of its ramp (target today 7, full target 20) that sent 4 today, **When** its panel opens, **Then** it shows 4 of 7 today, working up to 20, 7 days left at the current ramp, and the status Ramping.
2. **Given** 7-day warm-up mail received 20, inbox 14, spam 6, **When** the panel opens, **Then** it shows inbox placement 70% and the status Needs review.
3. **Given** a mailbox past its ramp with 7-day placement of 90% over 25 received, **When** the panel opens, **Then** the status is Ready, and the list row shows the same badge.

---

### User Story 5 - The panel agrees with Analytics (Priority: P2)

For any mailbox and the last 30 days, the panel's Sent, Replied, Interested, Bounced and Unsubscribed match the Analytics views for the same emails. One example is the mailboxes table on a campaign's Analytics tab, when that campaign is the only one using the mailbox.

**Why this priority**: two pages with different numbers for the same thing make people distrust both.

**Independent Test**: in the harness, one campaign sends from one mailbox. Compare the panel's 30-day numbers with that campaign's Analytics tab and the dashboard for 30 days.

**Acceptance Scenarios**:

1. **Given** one campaign sending only from mailbox M, **When** the user opens M's panel and the campaign's Analytics tab for the same 30 days, **Then** Sent, Bounced and Replied agree, and so do Interested and Unsubscribed with the dashboard's.

---

### Edge Cases

- **A mailbox that never sent**: the panel shows zeros, "–" for shares (nothing to divide), an empty chart with a plain message, and no failed sends.
- **Master Inbox answers**: they count against the mailbox's daily limit, so capacity includes them. They aren't campaign emails, so Sent in activity and outcomes leaves them out. The capacity line says so.
- **Subsequence emails**: they are campaign sends. They count in activity, outcomes and capacity, as in Phase 4.
- **A deleted campaign**: its past sends still count in the mailbox's numbers. The "Campaigns using it" list shows it as "(deleted campaign)".
- **A mailbox moved between pools**: the panel shows the current pool's view. Its campaign history stays in activity and outcomes. Its warm-up history shows only while it is warming.
- **A paused mailbox**: the panel shows "Paused", and capacity shows today's sends with no room left.
- **A deleted mailbox**: its panel can't be opened. Its past sends stay in Analytics, as today.
- **A bounce notice for a send from 31 days ago**: like Phase 4, a bounce counts on the day of the send, so it falls outside the 30 days.
- **Two people view at once**: the panel shows the numbers when it was opened, and refreshes when reopened.
- **A long error text**: the panel shows it in full, wrapped, and never cut off mid-word without a way to read the rest.

## Requirements *(mandatory)*

### Functional Requirements

**Panel**

- **FR-001**: Clicking a mailbox on the sending or warming mailboxes page MUST open a side panel for that mailbox, for every role. The list stays in place behind it. The panel MUST be reachable by keyboard, close with Escape, and return focus to the row.
- **FR-002**: The panel header MUST show the address, sender name, provider, status, pool and tags. When the last connection check failed, it MUST show that error in full.
- **FR-003**: For Management and admins, the panel MUST offer the mailbox's existing actions (edit, edit tags, test connection, pause or resume, move pool, delete). Each MUST behave exactly as it does from the list today. Sales MUST see no edit, pause, move, test or delete controls.

**Capacity**

- **FR-004**: The panel MUST show capacity today for the mailbox's pool:
  - **Sending**: sends counted against the daily limit today (UTC day), the limit, and the room left.
  - **Warming**: warm-up emails sent today against today's target.
  It MUST say that the day resets at 00:00 UTC.
- **FR-005**: Capacity for a sending mailbox MUST count exactly what the sending engine counts against its daily limit, including Master Inbox answers. A paused or failing mailbox MUST show no room left.
- **FR-006**: The sending list MUST show a capacity summary: connected mailboxes of all, today's sends of the summed daily limits of connected, unpaused mailboxes, and the room left. When a workspace daily cap is set and lower, the summary MUST show it and use it for the room left.
- **FR-007**: A row whose mailbox has reached its daily limit MUST show it is full.

**Activity and outcomes**

- **FR-008**: The panel MUST show the mailbox's campaign emails sent today, yesterday, in the last 7 days and in the last 30 days (UTC days, today included). It MUST also show a chart of sends per day over the 30 days, with a table view of the same numbers.
- **FR-009**: The panel MUST show 30-day campaign outcomes for the mailbox: Sent, Contacted, First contacts, Replied, Interested, Out of office, Bounced and Unsubscribed, with shares (Replied and Unsubscribed of contacted, as on the Analytics dashboard; Bounced of sent). Shares MUST show "–" when there is nothing to divide.
- **FR-010**: Every count in FR-008 and FR-009 MUST use the definitions the Analytics views use (Phase 4), limited to sends from this mailbox. Sent, Replied, Interested, Bounced and Unsubscribed MUST equal what Analytics shows for the same emails (User Story 5).
- **FR-011**: The panel MUST list the campaigns that sent from the mailbox in the 30 days or have leads waiting to send from it. Each shows its status, the emails it sent from this mailbox in 30 days and its leads still waiting, and links to the campaign.

**Failed sends**

- **FR-012**: The panel MUST show the number of failed campaign send attempts from the mailbox in the last 30 days, the latest failure's time and full error, and the last 5 failures (time, campaign, lead, error), newest first. With none, it MUST say there were no failed sends in 30 days.

**Warm-up**

- **FR-013**: A warming mailbox's panel MUST show a Warm-up tab with:
  - today's sent against today's target, the full daily target and the days left at the current ramp;
  - 7-day received, inbox, spam, inbox placement share, rescued and replied;
  - warm-up failures in 30 days, with the latest error;
  - a 30-day chart of warm-up sent and received per day, with a table view.
- **FR-014**: The panel and the warming list rows MUST show a warm-up status derived only from what warm-up already records, in this order:
  - **Too early**: fewer than 10 received in 7 days.
  - **Needs review**: 7-day inbox placement below 80%.
  - **Ramping**: today's target below the full target.
  - **Ready**: otherwise.
- **FR-015**: A sending mailbox's panel MUST NOT show warm-up numbers it doesn't have.

**Scope and access**

- **FR-016**: Everything in this phase MUST only read what Phases 0–4 and warm-up already record. Sending, warm-up, limits and everything outside the sending dashboard MUST behave as before. Coldbrew's CheapSequencer pages and integration stay unchanged.
- **FR-017**: Every number MUST be limited to the user's workspace. A mailbox from another workspace MUST NOT be openable.

### Key Entities

- **Mailbox**: an existing sending account, in the sending or warming pool. Has a status, tags, a daily limit (sending) or a warm-up target and ramp (warming), the last check's time and error.
- **Daily usage**: the existing count per mailbox per UTC day of what counts against its limit.
- **Send attempt**: the existing record of each campaign or subsequence email: sent, bounced, failed (with its error) or skipped, with its mailbox, campaign, lead and time.
- **Warm-up message**: the existing record of each warm-up email: who sent it to whom, when, where it landed, whether it was rescued, opened or replied to, and any error.
- **Warm-up status** (derived, not stored): Too early, Needs review, Ramping or Ready, by the rules in FR-014.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the harness, every number in the panel, the capacity summary and the warm-up tab equals the test's controlled setup. That covers activity by day, outcomes, failures, capacity across the UTC day change, warm-up counts and each warm-up status.
- **SC-002**: In a workspace with 100,000 campaign sends and 20,000 warm-up messages over 30 days, a mailbox's panel opens with its numbers in under 1 second (95th percentile). The mailbox list with its capacity summary loads in under 2 seconds.
- **SC-003**: A manager can find a mailbox's latest send error and its failed attempts this month in under 10 seconds from the mailboxes page, without hovering.
- **SC-004**: For the same mailbox and 30 days, the panel and the Analytics views show the same Sent, Replied, Interested, Bounced and Unsubscribed every time (zero mismatches in the harness checks).
- **SC-005**: All existing suites (harness Phases 0–4, backend unit, frontend) still pass.

## Assumptions

- **Pools stay as they are.** A mailbox is in the sending pool or the warming pool, not both. CheapSequencer warms and sends from the same inbox, with "Warmup x/30, Campaigns x/18, Total x/48". Coldbrew's panel instead shows the one budget the mailbox has. Letting sending mailboxes keep warming would change the sending engine, so it is left for a later phase if wanted.
- **Warm-up status thresholds**: 80% inbox placement (the warn level the warming list already uses) and at least 10 received in 7 days to judge. No numeric "score" is invented. The status is the verdict, and the placement share is the number behind it.
- **UTC days** everywhere, matching CheapSequencer's reset and the daily limit, which already counts by UTC day.
- **30 days** for outcomes and failures, matching CheapSequencer. There is no range picker in the panel. The Analytics page keeps its 7/14/30 picker.
- **Failed sends** means campaign and subsequence send attempts recorded as failed. Warm-up failures show separately on the Warm-up tab.
- **Row click**: today a manager's click opens the edit form. Now it opens the panel for everyone, and managers reach the edit form from the panel or the row's "..." menu.

## Out of Scope

- Warming and sending from the same mailbox at once (CheapSequencer's combined capacity).
- A numeric warm-up or deliverability score, and Deliverability tests (CheapSequencer's tab, not seen).
- Buying inboxes, OAuth mailboxes, bulk actions on rows.
- Open or click tracking (stays off).
- Changing limits, the ramp, or how sends and warm-up are scheduled.
- Anything outside the sending dashboard, and Coldbrew's CheapSequencer integration.

## Dependencies

- Phase 4's analytics definitions (one place for Sent, Bounced, Replied, Interested and Unsubscribed).
- Phases 1–3 records: daily usage, send attempts with errors, reply tags, subsequence sends.
- Warm-up's existing records and its ramp rule.
- The Phase 0 harness: real mail server, test clock, Playwright.
