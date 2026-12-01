# Feature Specification: Warm While Sending (Phase 6)

**Feature Branch**: `007-warm-while-sending`
**Created**: 2026-11-30
**Status**: Draft
**Input**: User description: "Warm while sending (Phase 6), on the sending dashboard only. Reference: CheapSequencer reference §3: one inbox warms and sends at once, 'Capacity today: Warmup x/30, Campaigns x/18, Total x/48 (separate limits, summed)'. Build: a per-mailbox switch on sending mailboxes, 'Keep warming while sending', off by default for new and existing mailboxes (user decision 2026-11-30), editable by Management and admins; a switched-on sending mailbox takes part in warm-up exactly like a warming mailbox, with its own warm-up target and ramp, inside the workspace warm-up window, gap and cap; its campaign limit is unchanged and separate, and the two counts never mix; the warm-up partners are warming mailboxes plus switched-on sending mailboxes; warm-up mail is never treated as a lead's reply; capacity shows Warmup, Campaigns and Total for a switched-on mailbox; the Warm-up tab and status show for it; moving between pools keeps working. Tests first in the harness against the real mail server. Python stack, no Rust, no OAuth, tracking off for campaign mail, nothing pushed, Next.js 16.4.3, no new packages, the rest of Coldbrew unchanged, CheapSequencer untouched, no paid service in the harness, short harness runs."

## Context

Today a Coldbrew mailbox is in one of two pools:

- **Warming pool**: it only trades warm-up mail with other warming mailboxes.
- **Sending pool**: it only sends campaigns.

A mailbox that moves to sending stops warming the same day. Its reputation is then built only by campaign mail, which is exactly when it matters most.

CheapSequencer keeps warming an inbox while it sends (reference §3). The inbox has two separate daily limits, warm-up and campaigns, and their total. The team wants the same, but only for the mailboxes they choose: the switch is **off by default**, so nothing changes for any mailbox until someone turns it on.

**Users**: Management and admins decide which sending mailboxes keep warming. Everyone sees which ones do, and their numbers.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Keep a sending mailbox warming (Priority: P1)

A manager opens a sending mailbox (in the form or the panel) and turns on **Keep warming while sending**. They set its warm-up daily target (the same field warming mailboxes have).

From then on, the mailbox:
- trades warm-up mail with the workspace's other warm-up mailboxes, within its own warm-up target and ramp;
- keeps sending campaign emails up to its campaign daily limit, as before.

**Why this priority**: this is the feature. Without it nothing warms while sending.

**Independent Test**: in the harness, one sending mailbox has the switch on, and there are two warming mailboxes. Over one test day of warm-up ticks and campaign sends:
- it sends exactly its warm-up target of warm-up mail and up to its campaign limit of campaign mail;
- it receives warm-up mail from the others;
- its received warm-up mail is opened and rescued like any warming mailbox's.

**Acceptance Scenarios**:

1. **Given** a sending mailbox with the switch on, a warm-up target of 3 and a campaign limit of 5, and two connected warming mailboxes, **When** a full day of warm-up ticks and campaign sends runs, **Then**:
   - it has sent 3 warm-up emails and 5 campaign emails;
   - its campaign count for the day is 5 and its warm-up count is 3.
2. **Given** that day, **When** the warming mailboxes send warm-up mail, **Then** some of it goes to the switched-on sending mailbox, which opens it and rescues it from spam like a warming mailbox would.
3. **Given** warm-up mail in a sending mailbox's inbox, **When** the campaign reply reader reads that inbox, **Then** no warm-up email is ever recorded as a lead's reply, bounce or unsubscribe.
4. **Given** the switch is turned off, **When** the next warm-up tick runs, **Then**:
   - the mailbox sends no more warm-up mail;
   - no other mailbox picks it as a warm-up partner;
   - its campaigns are unaffected.

---

### User Story 2 - Off by default; nothing else changes (Priority: P1)

Every existing mailbox, and every new one, has the switch off. A switched-off sending mailbox behaves, counts and looks exactly as in Phase 5. Warming mailboxes warm as before.

**Why this priority**: the user's decision. The change has to be safe to ship with no one's sending changing.

**Independent Test**: in the harness:
- after the upgrade, every mailbox has the switch off;
- a new mailbox has it off;
- a warm-up day with only switched-off sending mailboxes and warming mailboxes gives the same warm-up partners and counts as before.

**Acceptance Scenarios**:

1. **Given** existing sending mailboxes, **When** the upgrade is applied, **Then** all have the switch off, and none sends or receives warm-up mail.
2. **Given** a sending mailbox added after the upgrade, **When** it is saved without touching the switch, **Then** the switch is off.
3. **Given** a switched-off sending mailbox, **When** its panel opens, **Then** it shows the Phase 5 capacity (Campaigns only) and no Warm-up tab.

---

### User Story 3 - See warm-up and campaign capacity together (Priority: P2)

For a switched-on sending mailbox, the panel's capacity shows three lines, like CheapSequencer:
- **Warm-up**: today's sent of today's target.
- **Campaigns**: today's count of the daily limit.
- **Total**: their sum of the summed limits.

Its Warm-up tab and warm-up status (Too early, Needs review, Ramping, Ready) show as for a warming mailbox. The list row shows a "Warming too" badge and the status. The sending list's capacity summary adds the warm-up part of switched-on mailboxes.

**Why this priority**: people need to see that both are happening and how much room is left in each.

**Independent Test**: in the harness, a switched-on sending mailbox with known warm-up and campaign counts today. The panel shows the three lines exactly. The summary includes the warm-up part. A switched-off mailbox shows no warm-up line.

**Acceptance Scenarios**:

1. **Given** a switched-on mailbox that sent 2 of 5 warm-up emails and 7 of 20 campaign emails today, **When** its panel opens, **Then** capacity shows Warm-up 2 of 5, Campaigns 7 of 20, Total 9 of 25. A note says the day resets at 00:00 UTC.
2. **Given** the same mailbox, **When** the panel opens, **Then** it shows a Warm-up tab with today's ramp, the 7-day numbers and the status.
3. **Given** the sending list, **When** it loads, **Then**:
   - the summary shows campaigns sent today of the campaign limits;
   - it shows, separately, warm-up sent today of the warm-up targets of switched-on mailboxes;
   - the switched-on row shows "Warming too" and its warm-up status.

---

### User Story 4 - Change pools without surprises (Priority: P3)

Moving a mailbox between pools keeps working:
- **Warming → sending**: the mailbox keeps warming only if the switch is on. It is off by default, so a move stops warming, as today. A manager can turn it on in the same form or panel. A mailbox that warmed before keeps its ramp (it doesn't start over).
- **Sending → warming**: the switch no longer applies (a warming mailbox always warms), and its value is kept for a later move back.

**Why this priority**: moving pools is how a mailbox graduates from warming. The switch must fit that path, not fight it.

**Independent Test**: in the harness:
- a warming mailbox on day 10 of its ramp moves to sending (switch off): no warm-up mail the next tick;
- turn the switch on: it warms at its day-10 target, not the starting one.

**Acceptance Scenarios**:

1. **Given** a warming mailbox on day 10, **When** it moves to sending with the switch off, **Then** it sends no warm-up mail on the next ticks.
2. **Given** it then turns the switch on, **When** a warm-up tick runs, **Then** its target today is its day-10 target.
3. **Given** a sending mailbox with the switch on moves to warming, **When** it warms, **Then** it warms as any warming mailbox. Moving back to sending keeps the switch on.

---

### User Story 5 - Who can change it (Priority: P3)

Management and admins change the switch and the warm-up target of a sending mailbox. Sales sees whether it is on, but can't change it.

**Why this priority**: the same rule as every mailbox setting today.

**Independent Test**: harness API and browser checks:
- a Sales request to change the switch is refused;
- the form and panel show it read-only to Sales.

**Acceptance Scenarios**:

1. **Given** a Sales user, **When** they try to change the switch, **Then** the change is refused and the switch is unchanged.
2. **Given** a Sales user opens a switched-on mailbox's panel, **When** it loads, **Then** they see "Warming too" and the Warm-up tab, with no control to change them.

---

### Edge Cases

- **Only one warm-up mailbox in a workspace** (one switched-on sending mailbox and no warming ones): no warm-up mail is sent, as today with one warming mailbox. The panel says it needs a partner.
- **A switched-on mailbox that can't connect or is paused**: it takes no part in warm-up as a sender or a partner, as today for warming mailboxes.
- **The workspace warm-up cap**: it counts all warm-up mail, from warming and switched-on sending mailboxes together.
- **A campaign email and a warm-up email due in the same tick**: they are counted separately. The campaign gap between campaign emails and the warm-up gap between warm-up emails each still apply to their own kind.
- **Daily limit reached**: a mailbox at its campaign limit can still send warm-up mail up to its warm-up target, and the other way round.
- **Warm-up mail arriving after the switch is turned off**: it is still opened and kept out of spam until the next day, and never counted as a reply.
- **Warm-up dry run** (live warm-up off): switched-on mailboxes only log warm-up mail, as warming ones do today.

## Requirements *(mandatory)*

### Functional Requirements

**The switch**

- **FR-001**: Each sending mailbox MUST have a "Keep warming while sending" setting. It MUST be off for every existing mailbox after the upgrade and off for new mailboxes unless set.
- **FR-002**: Management and admins MUST be able to change the setting and the mailbox's warm-up daily target, in the mailbox form and the panel. Other roles MUST NOT.

**Warm-up participation**

- **FR-003**: The mailboxes that take part in warm-up (as senders and as partners) MUST be connected, unpaused mailboxes that are either in the warming pool or in the sending pool with the setting on. Nothing else changes in how warm-up chooses partners, spreads sends over the window, respects gaps and caps, opens, rescues, stars and replies.
- **FR-004**: A switched-on sending mailbox's warm-up MUST use its own warm-up daily target and ramp. Its ramp starts when warm-up first starts for it. A mailbox that warmed before keeps its ramp start.
- **FR-005**: Warm-up mail MUST NOT count against a mailbox's campaign daily limit or the workspace's campaign cap. Campaign mail MUST NOT count against the warm-up target or the warm-up cap.
- **FR-006**: Warm-up mail sent to or from a sending mailbox MUST NEVER be recorded as a lead's reply, bounce, unsubscribe or out-of-office, and MUST NOT appear in the Master Inbox.

**Showing it**

- **FR-007**: For a switched-on sending mailbox, the panel's capacity MUST show Warm-up (sent today of today's target), Campaigns (counted today of the daily limit) and Total. Its Warm-up tab and status MUST show as for a warming mailbox.
- **FR-008**: The sending list MUST mark switched-on mailboxes ("Warming too") with their warm-up status. Its capacity summary MUST show the warm-up part (sent today of the summed targets of connected switched-on mailboxes) next to the campaign part.
- **FR-009**: A switched-off sending mailbox MUST look exactly as in Phase 5.

**Pools**

- **FR-010**: Moving a mailbox between pools MUST keep the setting's value. A warming mailbox moved to sending warms only if the setting is on.

**Scope**

- **FR-011**: Campaign sending, reading, limits, analytics and everything outside the sending dashboard MUST behave as before for switched-off mailboxes. CheapSequencer stays untouched.

### Key Entities

- **Mailbox**: gains one setting, "keep warming while sending" (off by default). It keeps its existing warm-up daily target and ramp start, now also used while it is in the sending pool with the setting on.
- **Warm-up message**: unchanged; may now be from or to a sending mailbox.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: After the upgrade, 100% of existing mailboxes have the setting off, and a full harness run (Phases 0–5) passes unchanged.
- **SC-002**: In the harness, a switched-on sending mailbox sends exactly its warm-up target of warm-up mail and up to its campaign limit of campaign mail on the same day, and neither count includes the other's mail.
- **SC-003**: Zero warm-up emails are recorded as replies, bounces, unsubscribes or Master Inbox conversations in any harness scenario.
- **SC-004**: The panel's three capacity lines and the summary's warm-up part equal the controlled setup exactly.
- **SC-005**: A manager can turn the setting on for a mailbox in under 30 seconds from the mailbox list.

## Assumptions

- **Off by default** (user decision 2026-11-30), for existing and new mailboxes.
- **The warm-up target** is the mailbox's existing warm-up daily target field. A sending mailbox that never warmed starts its ramp when the setting is first turned on.
- **Partners are shared**: switched-on sending mailboxes and warming mailboxes all trade warm-up mail with each other. There is no separate pool for them.
- **The workspace warm-up window, gap and cap** apply to all warm-up mail alike.
- **The campaign reply reader** already skips mail carrying the warm-up marker. The same marker is used, and the harness proves it for sending mailboxes.

## Out of Scope

- Warm-up for LinkedIn or Instagram accounts.
- A warm-up score, deliverability tests and seed lists.
- Changing how warm-up composes, opens, rescues, stars or replies.
- Turning on live warm-up (an environment switch the user controls).

## Dependencies

- Phase 5's panel, capacity and warm-up status.
- The existing warmer and its markers, and the campaign reply reader.
- The Phase 0 harness: real mail server, test clock, the warm and send ticks.
