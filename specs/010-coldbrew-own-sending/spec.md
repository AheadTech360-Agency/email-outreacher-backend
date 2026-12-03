# Feature Specification: Coldbrew's Flow on Its Own Sending (Phase 9)

**Feature Branch**: `010-coldbrew-own-sending`
**Created**: 2026-12-02
**Status**: Draft
**Input**: User request (2026-12-02): CheapSequencer is shut down. Coldbrew's main flow (ICPs → leads → approved emails → **Queue**) must now run on the sending dashboard built in Phases 1–8. The seven points, verbatim:

1. Queued emails should be sent to ColdBrew Sending; will be sent based on pre-discussed variables.
2. On bounce, that email should be blacklisted.
3. On ICP creation, a campaign should be created.
4. On reply received, pause the campaign for that lead.
5. Everything should be mirrored in Coldbrew.
6. Only back-to-back bounces pause that campaign.
7. All emails should be written one day before their assigned queued time.

User decisions (2026-12-02):
- 4 emails per lead (the first and three follow-ups), on days 1, 3, 6 and 10 (changed from 5 on 2026-12-03, user decision).
- **3 bounces in a row** pause a campaign.
- An ICP's campaign starts on its first queued lead (if a sending mailbox is connected).
- All connected sending mailboxes send.

## Context

Today, pressing **Queue** on approved emails in Coldbrew sends them to CheapSequencer, which no longer exists. The sending dashboard can send, read replies, handle bounces and write follow-ups, but it is not connected to Coldbrew's flow:

- Queueing doesn't put anyone into a campaign.
- Making an ICP makes a CheapSequencer campaign.
- The Outbox, Replies and lead statuses in the main app only show CheapSequencer's data.

Every lead queued now goes nowhere.

**Users**: the team that finds leads, approves emails and queues them in Coldbrew, and reads the outcomes (Outbox, Replies, lead pages).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Queue sends through Coldbrew (Priority: P1)

A person approves first emails for leads of an ICP and presses **Queue**. Each lead joins that ICP's campaign on the sending dashboard and is sent:
- the approved first email;
- then 4 follow-ups, on days 3, 6, 10 and 16;
- from the connected sending mailboxes, within the campaign's schedule and limits.

The campaign starts by itself on its first queued lead.

**Why this priority**: without it nothing Coldbrew queues is ever sent.

**Independent Test**: in the harness, an ICP with approved first emails for 3 leads. Queue them, and then:
- each lead is in the ICP's campaign, and the campaign is active;
- the send pass delivers each approved first email, with its exact subject and body, from a connected mailbox;
- the leads show as queued, then sent, in Coldbrew.

**Acceptance Scenarios**:

1. **Given** 3 approved first emails of one ICP and a connected mailbox, **When** they are queued, **Then**:
   - 3 leads join that ICP's campaign;
   - the campaign is active;
   - the queue answer says 3 queued.
2. **Given** a lead whose address is on the do-not-contact list, was queued before, or bounced before, **When** queued, **Then** it is refused with the reason, as before, and not enrolled.
3. **Given** no connected sending mailbox, **When** leads are queued, **Then** they are enrolled, the campaign stays a draft, and the answer says no mailbox is connected yet.
4. **Given** the campaign sends, **When** a step goes out, **Then** it is the approved text for email 1, and the follow-up written for that lead for emails 2–5.

---

### User Story 2 - A campaign per ICP, at once (Priority: P1)

Making (or turning on) an ICP makes its campaign right away:
- named after the ICP;
- 5 email steps: the approved first email, then follow-ups 2 days, 3 days, 4 days and 6 days after the previous one (days 1, 3, 6, 10, 16);
- all connected sending mailboxes;
- Coldbrew's default schedule;
- stop on reply, bounce and unsubscribe.

Renaming or turning off the ICP follows through.

**Why this priority**: queueing needs the ICP's campaign to exist.

**Independent Test**: create an ICP through Coldbrew's API. Its campaign exists at once, with 5 steps and the right waits, as a draft until its first queue.

**Acceptance Scenarios**:

1. **Given** a new ICP, **When** it is saved, **Then** a campaign linked to it exists with 4 steps (waits 0, 2, 3, 4 days).
2. **Given** an ICP turned off, **When** saved, **Then** its campaign is paused, and leads in it keep their history.
3. **Given** an ICP with an older 3-step campaign (made before this phase), **When** the ICP is saved or the campaign is next checked, **Then** the campaign gets steps 4 and 5 if it has no leads that finished past step 3.

---

### User Story 3 - Each follow-up written a day ahead (Priority: P1)

Each follow-up (emails 2–5) is written by Coldbrew's AI about one day before it's due, using the existing follow-up writing time setting (24 hours by default). It is stored, so it can be read before it goes. At send time the stored text is sent. Only if writing failed ahead is it written at send time.

**Why this priority**: the user wants every email ready a day before it goes, as with CheapSequencer.

**Independent Test**: in the harness, with the stand-in writer:
- a lead whose email 2 is due in 30 hours: nothing is written yet;
- move to 20 hours before: the write-ahead pass writes it, and it is stored as that lead's email 2;
- at send time, exactly that text is sent.

**Acceptance Scenarios**:

1. **Given** a follow-up due within the lead time, **When** the write-ahead pass runs, **Then** it is written once and stored. A second pass doesn't write it again.
2. **Given** a stored follow-up, **When** its step is sent, **Then** the stored text is what is sent.
3. **Given** the writer failed ahead, **When** the step is due, **Then** it is written at send time (as today), or retried an hour later.
4. **Given** the lead replied before the follow-up's time, **When** the pass runs, **Then** nothing is written for that lead.

---

### User Story 4 - Three bounces in a row pause a campaign (Priority: P2)

When 3 emails of a campaign in a row bounce (at sending, or by a bounce notice), with no delivered email between them, the campaign pauses:
- the dashboard's **Needs attention** says "3 bounces in a row";
- the campaign page shows why.

A delivered email between bounces resets the count. Every bounced address is still put on the bounce list and never emailed again, the single-bounce rule that already exists.

**Why this priority**: a bad list or a broken mailbox burns reputation fast, and one bounce alone is normal.

**Independent Test**: in the harness, through the SMTP gate (which refuses @bounce.test):
- bounce, bounce, delivered, bounce, bounce: the campaign stays active;
- then a third bounce in a row: it pauses, with the attention item;
- each bounced address is on the bounce list.

**Acceptance Scenarios**:

1. **Given** 3 consecutive bounces in one campaign, **When** the third is recorded, **Then** the campaign is paused with the reason, and no more of its emails go out.
2. **Given** bounce, bounce, then a delivered email, **When** another bounce follows, **Then** the campaign stays active (the count restarted).
3. **Given** any bounce, **When** it is recorded, **Then** the address is on the bounce list, and the lead stops in every campaign.

---

### User Story 5 - Everything shows in Coldbrew (Priority: P2)

The main app shows what own sending does, the way it showed CheapSequencer's:

- **Each queued email**: its status (queued, sent), how many of the 5 were sent, and the stop reason (replied, bounced, unsubscribed, finished).
- **Each follow-up**: queued, then sent when it goes.
- **The lead's timeline**: sent, replied, bounced and unsubscribed events.
- **The Outbox**: lists own-sending leads with their state.
- **Replies**: shows the replies, or links to the Master Inbox.
- **Copy**: texts that say "CheapSequencer" now say Coldbrew Sending.

**Why this priority**: the team works from Coldbrew's pages. A sent lead must not look stuck.

**Independent Test**: in the harness, queue 3 leads and send.
- lead1 replies, lead2 bounces, lead3 gets all 5.
- Coldbrew's records show: lead1 replied (1 sent), lead2 bounced, lead3 finished (5 sent).
- The Outbox lists all 3 with those states.
- The timeline has the events.

**Acceptance Scenarios**:

1. **Given** a lead's first email sent, **When** Coldbrew's records are read, **Then** it shows as sent, with 1 of 5 sent and the send time.
2. **Given** a reply, a bounce or an unsubscribe, **When** recorded, **Then** the stop reason and a timeline event show in Coldbrew.
3. **Given** all 5 sent, **When** the campaign finishes the lead, **Then** Coldbrew shows it finished.

---

### Edge Cases

- **Queue with live sending off**: leads are enrolled and the campaign is active. The scheduler only logs (dry run), so nothing shows as sent until live sending is on.
- **An ICP with no approved first email for a lead**: that lead isn't queued (as today).
- **A lead queued twice**: refused the second time ("already queued"), whatever the campaign.
- **The ICP's campaign paused (by hand, or 3 bounces)**: new queues still enroll. Nothing goes out until it's resumed. The queue answer says the campaign is paused.
- **The writer has no AI key**: follow-ups fall back to the stored fallback texts (Coldbrew's existing follow-up fallbacks), never an empty email.
- **Old CheapSequencer data**: earlier emails keep their CheapSequencer fields and history, and nothing is deleted. The CheapSequencer follow-up check no longer runs.
- **Back-to-back across mailboxes**: the count is per campaign, across its mailboxes, in the order the outcomes are recorded.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Queueing approved first emails MUST enroll each lead into its ICP's own-sending campaign, with that approved email as email 1. It MUST apply the existing refusals (do-not-contact, bounce list, queued before, risky address) and claim the address once.
- **FR-002**: An ICP's campaign MUST start (become active) when leads are queued into it and a sending mailbox is connected. Otherwise it stays a draft, and the answer says why.
- **FR-003**: Making or turning on an ICP MUST make its campaign at once: 5 steps with waits 0, 2, 3, 4 and 6 days; all connected sending mailboxes; stop on reply, bounce and unsubscribe. Renaming MUST rename it. Turning the ICP off MUST pause it.
- **FR-004**: Follow-ups (emails 2–5) MUST be written ahead, once each, within the follow-up writing time setting (default 24 hours) before they're due, and stored. Sending MUST use the stored text, and write at send time only if none is stored.
- **FR-005**: A bounce MUST put the address on the bounce list (existing) and stop the lead (existing). Three consecutive bounces in a campaign, with no delivered email between, MUST pause the campaign and raise a Needs attention item.
- **FR-006**: A reply MUST stop that lead's campaign emails (existing; the lead only, not the campaign).
- **FR-007**: Coldbrew's records MUST mirror own sending:
  - the email's sent status and count;
  - each follow-up's sent status;
  - the stop reason;
  - timeline events for sent, replied, bounced and unsubscribed.

  The Outbox MUST list own-sending leads with their state.
- **FR-008**: Texts that send people to CheapSequencer MUST point to Coldbrew Sending instead. CheapSequencer's code stays but is no longer called by the queue, by ICP saving, or by the follow-up check.

### Key Entities

- **ICP**, **campaign** (sequence, linked to an ICP), **enrollment**, **approved email** and **follow-up emails** (Coldbrew's existing email rows), **send events** (Coldbrew's timeline), and **bounce list**: all existing.
- **Bounce streak** (derived): the campaign's consecutive bounces since its last delivered email.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the harness, 100% of queued approved emails are enrolled and sent with their exact approved text. Their follow-ups are written at least 20 hours before they're due.
- **SC-002**: Three consecutive bounces pause the campaign within the same send pass. Two never do.
- **SC-003**: Coldbrew's records and Outbox match the sending dashboard for every queued lead (status, sent count, stop reason), with zero mismatches in the harness scenario.
- **SC-004**: All existing suites still pass, with the CheapSequencer queue tests replaced by their own-sending equivalents.

## Assumptions

- "Pre-discussed variables": the ICP campaign's schedule, limits and gaps are those of the sending dashboard (Coldbrew's default schedule, each mailbox's daily limit, the workspace cap). They're editable on the campaign.
- Follow-up writing time: Coldbrew's existing setting (Settings → follow-up lead hours, default 24, 2–72).
- The bounce streak counts emails in the order their outcome is recorded. A bounce notice for an older email counts when it arrives.
- Replies: the main app's Replies page links to the Master Inbox, where own-sending replies live, rather than copying them.

## Out of Scope

- Moving old CheapSequencer leads into own sending.
- LinkedIn and Instagram steps in ICP campaigns.
- Deleting CheapSequencer code.
