# Feature Specification: Sending Analytics (Phase 4)

**Feature Branch**: `005-sending-analytics`
**Created**: 2026-11-28
**Status**: Draft
**Input**: User description: "Phase 4: analytics for Coldbrew's own sending on the sending dashboard, like CheapSequencer's (reference §6): a dashboard with Contacted, Sent, Replies, Interested and Bounced over 7/14/30 days, replies per day and a campaigns table; per-campaign analytics (Enrolled, Contacted, Sent, Delivered, Bounced, Unsubscribed, Replied, Interested, Not interested, Out of office, Queued; daily outcomes; reply breakdown; sends by hour; by step and variant; by mailbox); variant comparison and subsequence outcomes from Phase 3; a tags view from Phase 2's reply tags; richer campaign list columns. Python stack, no tracking, nothing pushed, Next.js stays 16.4.3, the rest of Coldbrew unchanged, CheapSequencer untouched, tests first in the harness with no paid service."

## Context

Phases 1–3 made Coldbrew's own campaigns send, stop, list, answer, tag, vary and branch like CheapSequencer. What's missing is seeing how they do. Today:

- The Overview page shows sending capacity and mailbox problems.
- Each campaign card shows a few counts.

No page answers the questions the team asks every week:

- Which campaign gets the most interested replies?
- Which variant of email 1 works better?
- Are we bouncing too much from one mailbox?
- When do people reply?

CheapSequencer's analytics (reference §6) answer these, and Phases 2–3 already record what they need: reply tags, the variant of every send, and subsequence runs.

**Users**:
- **Management** compare campaigns and variants and decide what to pause.
- **Sales** check how their replies are going.
- **Admins** spot deliverability problems (bounces by mailbox).

Everyone in the workspace sees the same numbers.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See how all campaigns are doing (Priority: P1)

A manager opens the dashboard's analytics, picks the last 7, 14 or 30 days, and sees:

- **Five summary numbers**: Contacted, Sent, Replies (with the share of contacted), Interested (with the share of replies) and Bounced (with the share of sent).
- **A chart** of replies and interested replies per day.
- **A table** of campaigns with Status, Sent, Replies, Interested, Bounced and how complete each is.

**Why this priority**: It's the one screen the team checks every morning; everything else drills down from it.

**Independent Test**: In the harness, two campaigns send to known leads; some reply, one is tagged Interested, one bounces. The dashboard's numbers, chart and table equal the counts the test set up, exactly.

**Acceptance Scenarios**:

1. **Given** sends, replies, tags and bounces in the last 7 days, **When** the 7-day range is chosen, **Then** the summary numbers equal: leads emailed, emails sent, leads who replied, of those the ones tagged Interested, and bounced emails, each with its share.
2. **Given** activity older than 7 days but within 30, **Then** it counts in 30 days and not in 7.
3. **Given** the chart, **Then** each day shows that day's replies and interested replies (UTC days), including days with none.
4. **Given** the campaigns table, **Then** each campaign row shows its own Sent, Replies, Interested and Bounced for the range, its status, and its completion (the share of its leads who finished or stopped).
5. **Given** two workspaces, **Then** each sees only its own numbers.

---

### User Story 2 - Look inside one campaign (Priority: P1)

Opening a campaign's analytics (last 7 days, 30 days, or all time) shows:

- **Tiles**: Enrolled, Contacted, Sent, Delivered, Bounced (share), Unsubscribed, Replied (share), Interested (share), Not interested (share), Out of office and Queued.
- **A daily chart** of outcomes.
- **The reply breakdown.**
- **Sends by hour of day**, in the campaign's time zone.
- **Results by step and by sending mailbox.**

**Why this priority**: Deciding what to change in a campaign needs its own numbers, not the workspace's.

**Independent Test**: In the harness, a campaign with two steps and two mailboxes goes to a set of leads with planned outcomes. Every tile, the step table, the mailbox table and the hour chart match the plan exactly.

**Acceptance Scenarios**:

1. **Given** a campaign, **Then** the tiles match these definitions (FR-004), each from its own records:
   - Enrolled: leads in it.
   - Contacted: leads sent at least one email.
   - Sent: emails sent.
   - Delivered: sent minus bounced.
   - Bounced, Unsubscribed, Replied, Interested, Not interested and Out of office.
   - Queued: active leads with an email still to come.
2. **Given** the reply breakdown, **Then** out-of-office answers are not counted as replies, and each reply is shown under its tag (Interested, Not interested, Neutral, untagged).
3. **Given** sends at different times, **Then** the hour chart places each in the campaign's time zone.
4. **Given** the step table, **Then** each step shows Sent, Delivered, Bounced, Replies and reply rate. A reply counts for the email it answered (or the last one sent before it).
5. **Given** the mailbox table, **Then** each mailbox shows Sent, Bounced, bounce rate and Replies, with its provider.
6. **Given** the range "all time", **Then** every count covers the campaign's whole life.

---

### User Story 3 - Compare variants and subsequences (Priority: P2)

For a step with variants, a manager sees each variant side by side: sent, delivered, replies, reply rate, interested and interested rate. That's enough to pause the losing one. For subsequences, they see how many leads started each, finished it, or stopped (and why), and how many replied after it started.

**Why this priority**: Variants and subsequences (Phase 3) are only worth running if their results are visible.

**Independent Test**: In the harness, variants A and B go to 20 leads each. Planned replies come back to A and B, and one of B's is tagged Interested. The comparison shows exactly those numbers. A subsequence started for 3 leads (one stopped by a reply) shows 3 started, 2 finished, 1 stopped (replied).

**Acceptance Scenarios**:

1. **Given** a step with variants, **Then** each variant's row shows its sent, delivered, replies, reply rate, interested and interested rate. A reply counts for the variant of the email it answered.
2. **Given** a paused variant, **Then** it still shows its results, marked paused.
3. **Given** a subsequence, **Then** it shows started, in progress, finished, stopped by reason, and replies received after it started.
4. **Given** a step without variants, **Then** no comparison is shown for it.

---

### User Story 4 - See replies by tag (Priority: P2)

A Tags view shows, for the chosen range, how many conversations carry each tag (Interested, Not interested, Neutral, Out of office, Unsubscribe), overall and per campaign. It shows how many tags a person set and how many the AI set, and opens the Master Inbox filtered to that tag and campaign.

**Why this priority**: The tags from Phase 2 are the team's pipeline signal; this turns them into counts.

**Independent Test**: In the harness, replies are tagged by the stand-in AI and by a person. The Tags view's counts per tag, per campaign and per source equal the setup. Its links open the Master Inbox with that filter.

**Acceptance Scenarios**:

1. **Given** tagged conversations, **Then** each tag's count, overall and per campaign, equals the conversations with that tag whose latest answer falls in the range.
2. **Given** a tag set by a person, **Then** it's counted as a person's. An automatic one is counted as the AI's.
3. **Given** a count, **When** it's opened, **Then** the Master Inbox lists exactly those conversations (tag and campaign filters set).

---

### User Story 5 - Read the campaign list at a glance (Priority: P3)

The campaign list shows, for each campaign: status, steps, mailboxes, daily limit, sends, replies, bounce rate, completion, and who created it. That's enough to spot the one that needs attention without opening it.

**Why this priority**: A convenience on top of US1–US2.

**Independent Test**: In the harness, the list's columns for a known campaign equal its setup and outcomes.

**Acceptance Scenarios**:

1. **Given** the campaign list, **Then** each campaign shows Status, Steps, Mailboxes, Daily limit, Sends, Replies, Bounce rate, Complete % and Created by, consistent with its analytics (all time).

### Edge Cases

- **A lead who replied twice** counts once as replied. Both replies show in the daily chart on their days.
- **A reply that matches no email of ours** (Phase 2's unmatched mail) isn't counted anywhere.
- **Dry runs** (`OWN_SENDING_LIVE` off) are never counted as sent.
- **Answers and forwards sent from the Master Inbox** are people's emails, not campaign sends. They aren't counted as Sent, and the campaign shows them separately as "Answered from the inbox".
- **Subsequence emails** count as the campaign's sends, under their subsequence (not under a step).
- **A bounce at send time and a later bounce notice** for the same email count once.
- **Shares with nothing to divide** (no sends, no replies) show "–", not 0% or an error.
- **A campaign deleted or archived** keeps its numbers in the ranges it had activity in. Archived ones are marked.
- **LinkedIn and Instagram campaigns** show their sends and replies only. There are no bounces, variants or hours by time zone for them.
- **Opens and clicks** are never shown: tracking is off.

## Requirements *(mandatory)*

### Functional Requirements

**Dashboard (US1)**

- **FR-001**: The sending dashboard MUST show analytics for ranges 7, 14 and 30 days (UTC days, today included). The summary is Contacted, Sent, Replies (share of Contacted), Interested (share of Replies) and Bounced (share of Sent).
- **FR-002**: It MUST show replies and interested replies per day for the range, every day included.
- **FR-003**: It MUST list the workspace's campaigns with Status, Sent, Replies, Interested, Bounced and Complete % for the range.

**Definitions (all stories)**

- **FR-004**: The counts MUST be defined as follows:
  - **Contacted**: distinct leads sent at least one email in the range.
  - **Sent**: emails Coldbrew sent out in the range, campaign steps and subsequence emails, including ones the
    receiving server then refused for good. Not dry runs, retryable failures or inbox answers.
  - **Bounced**: sent emails refused for good, at send time or by a later notice, counted once per email.
  - **Delivered**: Sent minus Bounced.
  - **Replied**: distinct leads with a real reply in the range. Out-of-office and unsubscribe answers are not replies.
  - **Interested / Not interested**: replied leads whose conversation's current tag is that tag.
  - **Out of office**: leads with an out-of-office answer.
  - **Unsubscribed**: leads who unsubscribed in the range, by link, by reply, or from the inbox.
  - **Enrolled**: leads in the campaign.
  - **Queued**: active leads with an email still to come.
  - **Complete %**: leads finished or stopped over all leads.
- **FR-005**: Shares MUST show "–" when there is nothing to divide by.

**Campaign analytics (US2)**

- **FR-006**: Each campaign MUST have an analytics view for 7 days, 30 days and all time, with:
  - the tiles of US2;
  - a daily outcome chart (sent, replied, bounced, unsubscribed);
  - the reply breakdown by tag;
  - sends by hour of day in the campaign's time zone;
  - a step table, with each subsequence on its own row;
  - a mailbox table, with each mailbox's provider.
- **FR-007**: A reply MUST be counted for the email it answers (by thread reference), or the last email sent to the lead before it.

**Variants and subsequences (US3)**

- **FR-008**: For every step with variants, the campaign view MUST compare its variants: sent, delivered, replies, reply rate, interested and interested rate. Paused variants are included and marked.
- **FR-009**: For every subsequence it MUST show started, in progress, finished, stopped by reason, and replies after start.

**Tags (US4)**

- **FR-010**: A Tags view MUST count conversations per tag for the range, overall and per campaign, split by who set the tag (person or AI). Each count MUST open the Master Inbox filtered to it.

**Campaign list (US5)**

- **FR-011**: The campaign list MUST show Status, Steps, Mailboxes, Daily limit, Sends, Replies, Bounce rate, Complete % and Created by for each campaign (all time).

**Access and compatibility**

- **FR-012**: Everyone in the workspace who opens the sending dashboard MUST see the same analytics, and only their workspace's.
- **FR-013**: Analytics MUST only read what Phases 0–3 record. Sending, the Master Inbox and everything outside the sending dashboard behave as before. Coldbrew's CheapSequencer pages and integration are unchanged.
- **FR-014**: Every acceptance scenario MUST have an automated test in the E2E harness, written before the behaviour, with exact expected numbers from a controlled setup. No outside paid service is called.

### Key Entities

- **Analytics range**: 7, 14 or 30 days on the dashboard; 7 days, 30 days or all time for a campaign.
- **Outcome counts**: the numbers of FR-004, for the workspace, a campaign, a step, a variant, a subsequence or a mailbox, derived from what the engine records. Nothing new is stored by people.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In harness tests, every number on every analytics view equals the controlled setup exactly.
- **SC-002**: The dashboard and a campaign's analytics open in under 2 seconds for a workspace with 100,000 sent emails.
- **SC-003**: A manager can tell which variant of a step has the better reply rate in under 30 seconds from opening the campaign.
- **SC-004**: All existing suites (Phases 0–3 harness, backend, frontend) still pass.

## Assumptions

- Days are UTC days (as in the reference). Only the hour-of-day chart uses the campaign's time zone.
- "Today" counts in every range. "Last 7 days" is today and the 6 days before.
- A lead's Interested / Not interested comes from the conversation's current tag, whoever set it. The Tags view shows who.
- Inbox answers and forwards are not campaign sends. They're shown as a separate count so they aren't lost.
- Numbers are worked out when a page opens, with no nightly job. A page shows numbers as of when it loaded.
- No CSV export, scheduled email report or charts outside the sending dashboard in this phase.

## Out of Scope

- Open and click tracking, and any metric needing it (tracking stays off).
- Revenue, meetings booked, or CRM stages.
- Automatic actions on results (e.g. pausing a losing variant); people decide.
- Exports and scheduled reports.
- Analytics for Coldbrew's CheapSequencer campaigns.

## Dependencies

- Phase 1 (`specs/002-sending-rules`): bounces, unsubscribes, lists.
- Phase 2 (`specs/003-master-inbox`): conversations and tags.
- Phase 3 (`specs/004-sequence-variants`): variants on sends, subsequence runs.
- Reference `specs/sending-dashboard/cheapsequencer-reference.md` §6.
