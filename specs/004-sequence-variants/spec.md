# Feature Specification: Sequence Variety and Follow-up Branches (Phase 3)

**Feature Branch**: `004-sequence-variants`
**Created**: 2026-11-27
**Status**: Draft
**Input**: User description: "Sequence variety and follow-up branches for Coldbrew's own sending (Phase 3), on the sending dashboard only (email-outreacher-master/app/config campaign editor + backend own-sending: services/own_mail.py render/build_message, services/own_sending.py send_due/read_inboxes, routers/campaigns.py, eo_sequence_steps, eo_step_runs, eo_enrollments; Phase 2's eo_conversations tags). Reference: specs/sending-dashboard/cheapsequencer-reference.md section 7 (sequence editor: spintax {Hi|Hello}, A/B variants per step with delivery split) and section 2 (subsequences: "Send a follow-up the moment a lead changes status, finishes the campaign, or replies with a phrase you choose. They reply in the same thread, from the same mailbox."; triggers: lead status change e.g. interested, finished without reply, reply contains a chosen phrase). Build: (1) Spintax in a step's subject and body: {a|b|c} picks one option per email, nested allowed, works together with {{variables}}; the editor checks it (unbalanced braces) and the preview shows one pick and how many combinations; the text actually sent is what is stored. (2) A/B variants per email step: a step can have variants A, B, C… each with its own subject and body (and spintax), a delivery split (percent or equal), a variant can be paused; each lead gets one variant per step, the same one if the send is retried; what each variant sent is recorded per step run so Phase 4 analytics can compare them; editing locked while the campaign runs (Phase 1 lock). (3) Subsequences: a campaign can have subsequences, each a short list of email steps with delays, started by one trigger: the conversation's tag becomes X (Interested, Not interested, Neutral, Out of office, from Phase 2), the lead finished the campaign without replying, or a reply contains a phrase; it sends in the same thread from the same mailbox, respects the do-not-contact and bounce lists, the mailbox's limits and the campaign's sending window; stops when the lead replies (or per its own stop rules) and when they unsubscribe or bounce; a lead runs a given subsequence at most once; it shows in the conversation (Master Inbox) and in Activity. (4) Who: Management and admins edit variants, spintax and subsequences (as campaign setup today); everyone sees them. (5) Tests first in the existing harness (e2e/) against the real mail server: spintax picks vary and are stored, variant split holds over many leads within tolerance and each lead keeps its variant, a paused variant gets no new leads, each subsequence trigger fires once and sends threaded from the right mailbox, subsequences never email a listed address and stop on reply. Constraints: Python stack (FastAPI + Celery), no Rust, no OAuth, open/click tracking off, nothing pushed to GitHub, Next.js stays 16.4.3, the rest of Coldbrew is not changed, CheapSequencer integration untouched, no outside paid service called in the harness."

## Context

Phases 0–2 gave Coldbrew's own sending the rules, lists and inbox CheapSequencer has. What's still missing is variety and branching.

- **Variety**: every lead in a campaign gets the same wording, so the team can't test which version works, and identical emails at volume look like bulk mail to mail providers.
- **Branching**: once a lead answers or finishes the campaign, nothing more happens unless someone writes by hand. There is no "they said they're interested: send the booking link" or "they never answered: one last try in a week".

CheapSequencer covers both with spintax, A/B variants per step (reference §7) and subsequences (reference §2). Phase 4's analytics will compare variants and count subsequence outcomes.

**Users**:
- **Management and admins** set campaigns up: the wording, the variants and the subsequences.
- **Sales** watch what went out and answer in the Master Inbox.
- **Leads** only ever see the emails that arrive.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Vary the wording with spintax (Priority: P1)

A manager writes `{Hi|Hello|Hey} {{firstName}}` in a step. Each lead gets one of the options, picked separately for each email. The editor warns about a missing brace before the campaign can be saved, and the preview shows one possible email and how many versions exist.

**Why this priority**: It's the cheapest way to stop a campaign's emails looking identical at volume, and variants (US2) build on it.

**Independent Test**: In the harness, a campaign whose email 1 has three spintax choices goes to 30 leads. All three choices appear in what the leads receive, each email holds exactly one choice, and the text recorded as sent matches each lead's email word for word.

**Acceptance Scenarios**:

1. **Given** a step with `{Hi|Hello|Hey}` in the subject and body, **When** it goes to many leads, **Then** each email contains exactly one option at each spot, no braces or bars are left in it, and the different options all appear across the leads.
2. **Given** spintax nested inside spintax (`{Quick {idea|thought}|One question}`) and spintax mixed with variables (`{Hi|Hello} {{firstName}}`), **Then** both work: one option per spot, variables filled.
3. **Given** a step with an unbalanced brace or an empty spintax group, **When** the campaign is saved, **Then** saving is refused, and the error names the step and what's wrong.
4. **Given** the preview, **Then** it shows one possible version for a real lead, a way to see another, and how many different versions the step can produce.
5. **Given** an email went out, **Then** what was recorded as sent (subject and body) is exactly what the lead received.
6. **Given** a step with no spintax, **Then** it sends exactly as today (the text, braces of `{{variables}}` included, is unchanged).

---

### User Story 2 - Test versions of a step against each other (Priority: P1)

A manager adds variant B (and C…) to a step, each with its own subject and body, and sets how leads are split (equal, or by percent). Each lead gets one variant of that step and keeps it. A variant that's doing worse can be paused, and new leads then go to the others. Every send records which variant it was, so Phase 4 can compare them.

**Why this priority**: Testing wording is the main reason teams run more than one campaign; without it there's no way to learn what works.

**Independent Test**: In the harness, email 1 has variants A and B split 50/50 and goes to 40 leads. Each variant gets between 30% and 70% of them, and a retried send keeps its variant. After B is paused, the next 10 leads all get A.

**Acceptance Scenarios**:

1. **Given** variants A and B with an equal split, **When** a step goes to many leads, **Then** the share of each is near the split (within ±20 percentage points over 40 leads), and each email is exactly one variant's text.
2. **Given** a 70/30 split, **Then** over many leads the shares follow it within the same tolerance.
3. **Given** a lead was given a variant and the send failed and is retried, **Then** the retry uses the same variant.
4. **Given** a variant is paused, **Then** no new lead gets it; leads already given it at that step keep it, and its share goes to the active ones in proportion.
5. **Given** every variant of a step is paused, **Then** saving or activating is refused with the reason (a step needs at least one active variant).
6. **Given** a send, **Then** the variant it used is recorded with it, and the campaign's activity and the Master Inbox thread show which variant (A, B…) each email was.
7. **Given** a running campaign, **Then** variants can't be added, edited or deleted (Phase 1's lock), but a variant can be paused or resumed while it runs.
8. **Given** a step with a single variant, **Then** it behaves exactly like a step today: no split, no label in the activity.
9. **Given** a follow-up step written by Coldbrew's AI (`{{followUp}}`) with variants, **Then** each variant can wrap the AI text differently (e.g. a different opening line), and the AI text itself is written once per lead as today.

---

### User Story 3 - Follow up automatically when something happens (Priority: P2)

A manager adds a subsequence to a campaign: a few emails with delays, started by one trigger.

- **Tag**: the conversation's tag becomes Interested (or Not interested, Neutral, Out of office).
- **No reply**: the lead finished the campaign without replying.
- **Phrase**: a reply contains a chosen phrase (e.g. "next quarter").

When the trigger happens, the subsequence's emails go out in the same thread, from the same mailbox, within the campaign's sending window.

**Why this priority**: It turns the most common manual follow-ups into rules, but it's only worth having once the main sequence (US1, US2) and the inbox (Phase 2) are in place.

**Independent Test**: In the harness, a campaign has three subsequences:
- **Interested**: sends a booking-link email.
- **No reply**: a last-try email 7 days after the campaign ends.
- **Phrase "next quarter"**: a check-back email 60 days later.

Three leads hit one trigger each. Each gets the right email once, threaded under their conversation, from the mailbox they were emailed from. Nobody gets an email from a subsequence they didn't trigger.

**Acceptance Scenarios**:

1. **Given** a subsequence on tag Interested, **When** a lead's conversation becomes Interested, **Then** its first email goes out after its delay (0 = at the next send in the campaign's window), from the mailbox the lead was emailed from, with `Re:` and threading headers pointing at the lead's latest message.
2. **Given** a subsequence on "finished without reply", **When** a lead completes the campaign's last step and hasn't replied by the subsequence's delay, **Then** it starts; if they reply meanwhile, it doesn't.
3. **Given** a subsequence on a phrase, **When** a reply contains that phrase (ignoring case, whole words), **Then** it starts; a reply without it doesn't start it.
4. **Given** a subsequence with several emails, **Then** they go out in order with their delays, each in the same thread.
5. **Given** a lead already ran a subsequence, **When** its trigger happens again, **Then** it doesn't run a second time.
6. **Given** two subsequences whose triggers both happen for one lead, **Then** each runs once, independently; neither is skipped because of the other.
7. **Given** a lead in a running subsequence replies, unsubscribes or bounces, **Then** its remaining emails aren't sent. The exceptions: a reply is what a phrase or tag trigger was waiting for and the subsequence is set to continue on reply (off by default), or the reply is the same one that started it.
8. **Given** the lead's address is on the do-not-contact list or the bounce list, or the mailbox is paused, removed or at its daily limit, **Then** nothing is sent to them. A paused or full mailbox waits (as campaign steps do); listed addresses and a removed mailbox stop the subsequence with the reason.
9. **Given** a subsequence email went out, **Then** it appears in the lead's Master Inbox conversation and in the campaign's Activity, labelled with the subsequence's name.
10. **Given** the campaign is paused or archived, **Then** its subsequences don't send either; resumed, they continue.
11. **Given** a tag-triggered subsequence left at its default ("a tag a person set"), **When** the AI tags a reply
    Interested, **Then** it doesn't start. **When** a person then sets Interested, **Then** it starts.
12. **Given** a tag-triggered subsequence set to "a tag a person or the AI set", **When** the AI tags a reply
    Interested, **Then** it starts without anyone looking first.

---

### User Story 4 - See and manage variety and branches (Priority: P3)

In the campaign editor, a manager sees each step's variants and their split, the spintax check, and the campaign's subsequences with their trigger and emails. Everyone in the workspace sees the same, read-only.

**Why this priority**: The editing is part of US1–US3. This is the overview that makes a campaign readable at a glance.

**Independent Test**: In the harness, the campaign's page shows "Email 1 · 2 variants (A 50%, B 50%)" and a Subsequences section listing each subsequence's trigger, number of emails and how many leads have started it. A Sales sign-in sees it all without edit controls.

**Acceptance Scenarios**:

1. **Given** a campaign with variants, **Then** each step shows its variants, their split, which ones are paused, and how many leads each was sent to.
2. **Given** subsequences, **Then** each shows its trigger, its emails and delays, and how many leads have started and finished it.
3. **Given** a Sales user, **Then** they see everything but can't add, edit, pause or delete variants or subsequences.

### Edge Cases

- A variant is added to a step that some leads already passed: they're unaffected. Leads reaching that step later are split across the variants.
- A variant is deleted: not allowed once it was sent to anyone (pause it instead), so what was sent stays attributable.
- Split percentages that don't add up to 100 are refused; with "equal" there's nothing to add up.
- The editor saves the wording of a step that has spintax whose options contain `|` or braces meant literally: a backslash escapes them (`\{`, `\|`, `\}`).
- Spintax and a `{{variable}}` side by side (`{Hi|Hey} {{firstName}}`): the double-brace variable is never read as spintax.
- A very large spintax (more than 10,000 possible versions) is allowed, but the preview shows "10,000+".
- A subsequence trigger happens while the main campaign still has steps due (e.g. a tag set by a person before any reply): the subsequence runs, and the main campaign's next steps still follow its own stop rules.
- "Finished without reply" for a lead stopped by a list, a bounce or by hand: doesn't fire (they didn't finish the campaign).
- The mailbox the lead was emailed from is removed before a subsequence email is due: the subsequence stops for that lead with the reason "mailbox removed" (never a different mailbox).
- A phrase trigger and a tag trigger both match one reply: both subsequences run (US3 sc.6).
- LinkedIn and Instagram campaigns: variants, spintax and subsequences are not offered (email campaigns only).

## Requirements *(mandatory)*

### Functional Requirements

**Spintax (US1)**

- **FR-001**: An email step's subject and body MUST accept spintax: `{option|option|…}` picks one option for each email. Groups can be nested, and `{{variables}}` are never treated as spintax.
- **FR-002**: Saving a campaign MUST be refused, with the step and the problem named, when a step's spintax is malformed: a group with options that is never closed. Braces without a `|`
  (`{}`, `{name}`, a lone brace) are plain text, and an empty option such as `{a|}` is allowed.
- **FR-003**: The preview MUST show one rendered version for a chosen lead, let the person see another, and show how many versions the step can produce (capped display "10,000+").
- **FR-004**: The text recorded for each sent email MUST be exactly what was sent, with the picks made. Steps without spintax MUST send exactly as today.
- **FR-005**: A literal brace or bar MUST be writable by escaping it with a backslash.

**Variants (US2)**

- **FR-006**: An email step MUST be able to have up to 5 variants (A–E). Each has its own subject and body (spintax and variables allowed) and its own active/paused state.
- **FR-007**: A step's split MUST be either "equal" or percentages per variant adding up to 100. Paused variants' shares go to the active ones in proportion.
- **FR-008**: Each lead MUST be given one variant per step, the first time that step is sent to them, chosen by the split among active variants, and MUST keep it for retries.
- **FR-009**: Every send MUST record which variant it used. The campaign's activity and the Master Inbox thread MUST show the variant letter when a step has more than one.
- **FR-010**: Adding, editing and deleting variants MUST follow Phase 1's edit lock (only while not running); pausing and resuming a variant MUST be allowed while it runs. A variant already sent to anyone MUST NOT be deletable.
- **FR-011**: A step MUST always keep at least one active variant; a step with a single variant MUST behave exactly as steps do today.

**Subsequences (US3)**

- **FR-012**: A campaign MUST be able to have up to 10 subsequences. Each has a name, one trigger, up to 5 email steps with delays (0–90 days) and its own stop rules, and is active or paused.
- **FR-013**: Triggers MUST be one of:
  - (a) the conversation's tag becomes one chosen tag
  - (b) the lead finished the campaign's last step without replying
  - (c) a reply contains a chosen phrase (case-insensitive, whole words)
- **FR-014**: A subsequence MUST send in the lead's existing thread, from the mailbox the lead was emailed from (never another), within the campaign's window and the mailbox's daily limit and gap, and MUST check the do-not-contact and bounce lists before every email.
- **FR-015**: Each lead MUST run each subsequence at most once.
- **FR-016**: A subsequence MUST stop for a lead who replies after it started, unsubscribes or bounces, unless it's set to continue on reply; the reply that started it never stops it. It MUST also stop when its mailbox is removed.
- **FR-017**: Subsequence emails MUST appear in the Master Inbox conversation and the campaign's Activity, labelled with the subsequence's name, and MUST count toward the mailbox's daily limit.
- **FR-018**: A paused or archived campaign MUST pause its subsequences as well.
- **FR-019**: Each tag-triggered subsequence MUST have a setting for which tags start it: "a tag a person set"
  (default) or "a tag a person or the AI set". With the default, an automatic (AI) tag never starts it; a person
  setting the same tag later does (decided 2026-11-27: option C). A person's tag always counts.

**Access and compatibility**

- **FR-020**: Management and admins MUST be able to edit variants, spintax and subsequences; everyone in the workspace sees them; Sales can't change them (as campaign setup today).
- **FR-021**: Existing campaigns MUST keep sending exactly as before: one variant per step, no spintax picks, no subsequences, until someone adds them.
- **FR-022**: LinkedIn and Instagram campaigns, everything outside the sending dashboard, and the CheapSequencer integration MUST behave as before.
- **FR-023**: Every acceptance scenario MUST have an automated test in the E2E harness, written before the behaviour, against the real mail server; no outside paid service is called in the harness.

### Key Entities

- **Variant**: one version of a campaign email step. It has a letter (A–E), a subject and body, a split share, and is active or paused. A sent email records its variant.
- **Variant assignment**: which variant a lead got for a step, decided once.
- **Subsequence**: a named branch of a campaign. It has a trigger (tag, finished without reply, or phrase), a short list of email steps with delays, its stop rules, and is active or paused. A tag trigger also says whose tag counts: a person's only (default), or a person's or the AI's.
- **Subsequence run**: one lead going through one subsequence. It records when it started, which email is next and when, and whether it finished or stopped (and why). There is at most one per lead per subsequence.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In harness tests, 100% of emails from spintax steps contain exactly one option per group and no leftover spintax, and the recorded text matches the received email word for word.
- **SC-002**: Over 40 leads with an equal two-variant split, each variant receives between 30% and 70% of the leads; 100% of retries keep their variant; a paused variant receives 0 new leads.
- **SC-003**: Each subsequence trigger starts its subsequence within one inbox check (5 minutes in production) of the event, and its first email goes out at its first due time in the window.
- **SC-004**: Zero subsequence emails go to a listed address, from a different mailbox than the lead's, or to a lead who already ran that subsequence, in harness tests.
- **SC-005**: A manager can add a variant with a split, or a subsequence with a trigger and one email, in under 2 minutes.
- **SC-006**: All existing suites (Phase 0–2 harness, backend, frontend) still pass, and existing campaigns send byte-for-byte the same emails as before.

## Assumptions

- Spintax picks are made fresh for each email, with no attempt to keep a lead on the same pick across steps.
- The split is per step, decided when a lead first reaches that step (not at enrolment), so a variant added later still gets leads.
- Variant comparison (reply and interested rates per variant) is Phase 4; this phase records what it needs.
- Picking a winner automatically is out of scope; a person pauses the variants they don't want.
- Subsequence emails are written text: variables and spintax, no AI-written `{{followUp}}` (a booking-link or check-back email is the same for everyone).
- A subsequence's delay is counted from its trigger. For "finished without reply", the delay is from the campaign's last email; for the steps after the first, from the previous email.
- The campaign's unsubscribe-link setting (Phase 1) applies to subsequence emails as it does to campaign emails.
- Limits: 5 variants per step, 10 subsequences per campaign, 5 emails per subsequence. These are enough for every use seen in the reference.

## Out of Scope

- Automatic winner selection, statistical significance, and variant analytics charts (Phase 4).
- Subsequences that move a lead to another campaign, change tags or notify people (send-only branches here).
- Spintax, variants or subsequences in LinkedIn and Instagram campaigns.
- AI-written subsequence emails.

## Dependencies

- Phase 1 (`specs/002-sending-rules`): stop rules, lists, edit lock, sending windows, mailbox limits.
- Phase 2 (`specs/003-master-inbox`): conversations, tags, inbox answers.
- Phase 0 harness (`e2e/`).
- Reference `specs/sending-dashboard/cheapsequencer-reference.md` §2 and §7.
