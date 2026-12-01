# Feature Specification: Master Inbox and Reply Tags (Phase 2)

**Feature Branch**: `003-master-inbox`
**Created**: 2026-11-26
**Status**: Draft
**Input**: User description: "Master Inbox and reply tags for Coldbrew's own sending (Phase 2), on the sending dashboard only (email-outreacher-master/app/config + backend own-sending: services/own_sending.py read_inboxes, own_mail.py classify, routers/campaigns.py activity, eo_inbound_events, eo_step_runs). Reference: specs/sending-dashboard/cheapsequencer-reference.md section 5 (Master Inbox) and section 6 (reply breakdown uses Interested / Not interested). Today the inbox reader stores only a snippet of each answer and there is no place on the dashboard to read or answer replies. Build: (1) a Master Inbox page listing conversations (one per lead and campaign thread): sender, message count, tag badge, date, subject, snippet; views Smart (needs a human: replies not yet handled, no auto-replies, no warm-up), Non-warmup, All; filters unread only, archived, by campaign, by mailbox, by tag; search. (2) A thread view: every message in order (what Coldbrew sent and what came back, full text kept from now on), header "mailbox · campaign", the lead's status. (3) Actions: reply in the same thread from the mailbox the lead was emailed from (plain text, signature added, goes through that mailbox's SMTP, recorded in the thread, never through a different mailbox), forward a message to an address, mark read/unread, archive/unarchive, unsubscribe the lead (adds to the do-not-contact list, stops their campaigns), remove from the blacklist. (4) Reply tags: Interested, Not interested, Neutral, Unsubscribe, Out of office; auto-reply and unsubscribe come from the existing classifier; Interested / Not interested / Neutral are set automatically for each new reply and a person can change any tag; the tag a person sets is never overwritten. (5) Who sees and does what: everyone in the workspace reads; Sales and above reply, tag, archive; only Management and admins change the blacklist. (6) Tests first in the existing harness (e2e/) against the real mail server: a lead's reply appears in the inbox with its full text and tag, a dashboard reply arrives in the lead's mailbox threaded with In-Reply-To, from the right mailbox, forward arrives, unread/archive/unsubscribe/remove-from-blacklist work, warm-up mail never appears in Smart. Constraints: Python stack (FastAPI + Celery), no Rust, no OAuth, open/click tracking off, nothing pushed to GitHub, Next.js stays 16.4.3, the rest of Coldbrew is not changed (Coldbrew's own Replies page for CheapSequencer stays as it is), CheapSequencer integration untouched, no outside paid service called in the harness."

## Context

Phase 1 made campaigns stop, list and unsubscribe correctly. What happens *after* a lead answers still isn't on the
sending dashboard: the inbox reader records that a reply came (with a short snippet) and emails the team, but nobody
can read the whole reply, answer it, or mark how it went without opening the mailbox itself. CheapSequencer's Master
Inbox (reference §5) is where the team works today; its tags (Interested, Not interested…) also feed the reply
breakdown in analytics (reference §6, Phase 4).

Users: **Sales** handle replies every day; **Management and admins** also manage the do-not-contact list. Leads only
ever see the emails that arrive.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See every conversation in one inbox (Priority: P1)

A salesperson opens Master Inbox and sees one row per conversation (a lead in a campaign): who wrote, how many messages,
the tag, the date, the subject and the start of the latest message. "Smart" shows only what needs a person; "Non-warmup"
everything but warm-up mail; "All" everything. Filters narrow it to unread, archived, a campaign, a mailbox or a tag;
search finds a lead, company or text.

**Why this priority**: Without the list there's nowhere to start; replies that sit unseen go cold within a day.

**Independent Test**: In the harness, three leads answer (a reply, an out-of-office, an unsubscribe) and warm-up mail
arrives too; Smart shows only the real reply, Non-warmup shows the three, All includes warm-up; filters and search
narrow as expected.

**Acceptance Scenarios**:

1. **Given** a lead replied to a campaign email, **When** the inbox is opened, **Then** a row shows the lead, the message
   count, the tag, the date, the subject and the start of the reply, marked unread.
2. **Given** a real reply, an out-of-office and an unsubscribe, **When** Smart is chosen, **Then** only the real reply is
   listed (the others need no one); **When** Non-warmup is chosen, **Then** all three are.
3. **Given** warm-up mail in a sending mailbox, **Then** it never appears in Smart or Non-warmup, only in All.
4. **Given** the unread, archived, campaign, mailbox or tag filter, **Then** only matching conversations are listed, and
   filters combine.
5. **Given** a search for a lead's name, company, address or a word in a message, **Then** matching conversations are listed.
6. **Given** two workspaces, **Then** each sees only its own conversations.

---

### User Story 2 - Read the whole conversation (Priority: P1)

Opening a row shows every message in order: each email Coldbrew sent to the lead and each one that came back, with its
full text, and a header naming the mailbox and the campaign and the lead's current status in it.

**Why this priority**: A reply can only be answered well in context; today only a snippet is kept.

**Independent Test**: In the harness, after email 1, a follow-up and a reply, the thread shows all three in order with
the reply's full text (not just its first line), under "send1@… · <campaign>".

**Acceptance Scenarios**:

1. **Given** a conversation, **When** it's opened, **Then** every sent and received message is shown oldest first, with
   sender, time and full text, and quoted earlier text set apart from what the lead wrote.
2. **Given** it's opened, **Then** it is marked read for the workspace.
3. **Given** a reply that arrived before this feature (only a snippet was kept), **Then** it shows the snippet and says
   the full text wasn't kept.
4. **Given** the header, **Then** it shows the mailbox, the campaign and the lead's status (e.g. "Stopped: replied").

---

### User Story 3 - Answer from the inbox (Priority: P1)

From the thread, a salesperson writes a reply and sends it. It goes from the mailbox the lead was emailed from, in the
same email thread, with that mailbox's signature, and appears in the conversation at once.

**Why this priority**: Answering is the point of the inbox; sending from another mailbox or outside the thread would
look broken to the lead.

**Independent Test**: In the harness, a reply written in the dashboard lands in the lead's test mailbox from the right
sender address, threaded with the lead's message, with the signature, and shows in the conversation.

**Acceptance Scenarios**:

1. **Given** a conversation with a lead's reply, **When** a salesperson sends an answer, **Then** it arrives in the lead's
   mailbox from the mailbox the lead was emailed from, with the subject "Re: …", threaded with the lead's latest message,
   and with the mailbox persona's signature.
2. **Given** it was sent, **Then** it appears in the conversation as sent by that person, and the conversation is marked
   handled (it leaves Smart).
3. **Given** the mailbox can't send (disconnected), **Then** the answer isn't sent, the person sees why, and their text is kept.
4. **Given** an answer, **Then** it counts toward that mailbox's daily limit but never makes the campaign send anything else.
5. **Given** the lead's address is on the bounce list or the do-not-contact list, **Then** answering is refused with the reason.

---

### User Story 4 - Tag how it went (Priority: P2)

Every reply gets a tag: Interested, Not interested, Neutral, Unsubscribe or Out of office. Out of office and Unsubscribe
come from the existing reply recognition; Interested, Not interested and Neutral are set automatically for each new
reply. A person can change any tag; once a person has set it, it's never changed automatically again.

**Why this priority**: Tags make the inbox sortable and feed the reply breakdown in analytics (Phase 4); the list and
answering work without them.

**Independent Test**: In the harness, an out-of-office is tagged Out of office, an unsubscribe Unsubscribe, a real reply
gets one of Interested / Not interested / Neutral; a person changes it to Interested; a later reply in the same
conversation doesn't change it back.

**Acceptance Scenarios**:

1. **Given** a new out-of-office or unsubscribe reply, **Then** the conversation is tagged Out of office or Unsubscribe.
2. **Given** a new real reply, **Then** AI reads it (with the email it answers) and tags the conversation Interested,
   Not interested or Neutral (decided 2026-11-26: option A). **Given** the AI can't be reached, isn't set up, or isn't
   sure, **Then** the tag is Neutral and the reply is still shown at once (tagging never delays or blocks the inbox).
   Each AI tagging is logged with its cost on the Usage page like every other AI call.
3. **Given** a person changes the tag, **Then** it's saved with who and when, and no automatic tag replaces it later.
4. **Given** the tag filter, **Then** conversations with that tag are listed.

---

### User Story 5 - Keep the inbox tidy (Priority: P2)

A salesperson marks conversations read or unread, archives handled ones (and unarchives), forwards a message to a
colleague or a client, unsubscribes a lead who asked to stop in other words, and (Management and admins) removes a lead
from the blacklist when it was a mistake.

**Why this priority**: Day-to-day housekeeping; reading and answering come first.

**Independent Test**: In the harness, each action changes the conversation as expected; a forwarded message arrives in
the target mailbox; unsubscribing stops the lead's campaigns and adds them to the do-not-contact list; removing from the
blacklist takes them off it.

**Acceptance Scenarios**:

1. **Given** a read conversation, **When** "Mark unread" is used, **Then** it shows as unread again (and in the unread filter).
2. **Given** a conversation, **When** it's archived, **Then** it leaves the default views and shows under the archived
   filter; a new message from the lead brings it back unarchived.
3. **Given** a message, **When** it's forwarded to an address with an optional note, **Then** that address receives it
   from the conversation's mailbox, with the original message's text and headers summarised, and the forward is noted in
   the conversation.
4. **Given** "Unsubscribe" on a conversation, **Then** the lead is added to the do-not-contact list (reason Unsubscribed,
   source "Master Inbox"), their campaigns stop, and the tag becomes Unsubscribe.
5. **Given** a lead on the blacklist, **When** a manager uses "Remove from blacklist", **Then** the entry is removed (the
   lead's stopped campaigns stay stopped); Sales don't see this action.

### Edge Cases

- A reply can't be matched to a campaign lead (a forwarded thread, a new address at the same company): it's not shown
  in the inbox (as today it's not recorded); out of scope.
- A lead replies twice: one conversation, both messages, the latest decides the row's date and snippet.
- A lead answers a follow-up sent from a mailbox that has since been removed: the conversation still shows; answering
  says the mailbox is gone.
- Two people answer the same conversation at once: both answers are sent and shown; neither is lost.
- Very long replies or ones with attachments: the text is kept (up to a sensible size); attachments are not stored, and
  the thread says "attachments not shown".
- HTML-only replies: their plain text is shown.
- Archived conversations still count in analytics; archiving only hides them from the default views.
- A forward to an address on the do-not-contact list is still allowed (it's not outreach), but is noted.
- Warm-up mail never becomes a conversation (only All shows it, in a separate warm-up section) and never gets a tag.

## Requirements *(mandatory)*

### Functional Requirements

**Inbox list (US1)**

- **FR-001**: The sending dashboard MUST have a Master Inbox listing one conversation per lead and campaign thread, with
  sender, message count, tag, latest date, subject and the start of the latest message, newest first.
- **FR-002**: The inbox MUST offer views Smart (unhandled real replies: not out-of-office, not unsubscribe, not
  bounce, not warm-up, not archived), Non-warmup (every lead conversation) and All (also warm-up mail), and filters
  unread only, archived, campaign, mailbox and tag, combinable, plus search over lead name, company, address and
  message text.
- **FR-003**: Each workspace MUST see only its own conversations.

**Thread (US2)**

- **FR-004**: From now on the inbox reader MUST keep the full text of every lead answer it records (plain text, quoted
  part kept separately, up to 100 kB per message), alongside what it keeps today.
- **FR-005**: The thread view MUST show every message Coldbrew sent to the lead in that campaign and every answer,
  oldest first, with sender, time and full text, under a header with the mailbox, campaign and the lead's status.
- **FR-006**: Opening a conversation MUST mark it read for the workspace; answers recorded before this feature show their
  snippet and a note that the full text wasn't kept.

**Answering (US3)**

- **FR-007**: A person MUST be able to answer a conversation; the answer MUST go out from the mailbox the lead was
  emailed from, in the same thread (reply subject, threading headers pointing at the lead's latest message), plain text,
  with that mailbox's persona signature.
- **FR-008**: An answer MUST appear in the conversation at once, with who sent it, MUST count toward the mailbox's
  daily limit, and MUST mark the conversation handled.
- **FR-009**: Answering MUST be refused, with the reason and the person's text kept, when the mailbox can't send, is gone,
  or the address is on the bounce list or the do-not-contact list.

**Tags (US4)**

- **FR-010**: Each conversation MUST carry one tag: Interested, Not interested, Neutral, Unsubscribe or Out of office
  (or none for a conversation with no answer yet).
- **FR-011**: A new out-of-office answer MUST tag Out of office and a new unsubscribe answer Unsubscribe; a new real
  reply MUST be tagged Interested, Not interested or Neutral by AI reading it with the email it answers (user's decision,
  2026-11-26). When the AI isn't set up, fails, or isn't sure, the tag MUST be Neutral, and the reply MUST appear without
  waiting for the AI. Each AI tagging MUST be logged with its cost on the Usage page. In the E2E harness a fixed stand-in
  replaces the AI (no paid call, FR-019).
- **FR-012**: A person MUST be able to change a conversation's tag; the change is kept with who and when, and automatic
  tagging MUST never replace a tag a person set.

**Housekeeping (US5)**

- **FR-013**: A person MUST be able to mark a conversation read or unread, archive and unarchive it; a new answer from
  the lead MUST unarchive it and mark it unread.
- **FR-014**: A person MUST be able to forward any message of a conversation to an email address, with an optional note,
  from the conversation's mailbox; the forward is noted in the conversation.
- **FR-015**: A person MUST be able to unsubscribe a lead from the conversation: do-not-contact entry (reason
  Unsubscribed, source "Master Inbox"), the lead's campaigns stop per the Phase 1 rules, tag Unsubscribe.
- **FR-016**: Management and admins MUST be able to remove a lead from the blacklist from the conversation; the lead's
  stopped campaigns stay stopped.

**Access and compatibility**

- **FR-017**: Everyone in the workspace MUST be able to read the inbox; Sales, Management and admins answer, tag,
  forward, archive and unsubscribe; only Management and admins remove from the blacklist.
- **FR-018**: Coldbrew's own Replies page (CheapSequencer's inbox) and the CheapSequencer integration MUST be unchanged;
  everything outside the sending dashboard MUST behave as before.
- **FR-019**: Every acceptance scenario MUST have an automated test in the E2E harness written before the behaviour, using
  the real mail server; no outside paid service is called in the harness.

### Key Entities

- **Conversation**: a lead in a campaign thread: its mailbox, campaign, lead, tag (and who set it, when), read/unread,
  archived, handled, latest message time. Derived from what the engine records, plus the person-set state.
- **Message**: one item in a conversation: sent by Coldbrew (a campaign step, or an answer from the inbox, with who sent
  it), or received (a lead's answer, with its full text), or a forward note.
- **Tag**: one of Interested, Not interested, Neutral, Unsubscribe, Out of office; source automatic or person.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A lead's reply appears in the inbox, with its full text and a tag, within one inbox check of arriving
  (5 minutes in production).
- **SC-002**: A salesperson can find, read and answer a reply in under 1 minute.
- **SC-003**: 100% of answers sent from the inbox in harness tests arrive from the right mailbox, in the right thread,
  with the signature.
- **SC-004**: Zero warm-up messages, out-of-office replies or bounces appear in the Smart view in harness tests.
- **SC-005**: A tag set by a person is never changed automatically, across any number of later replies, in harness tests.
- **SC-006**: All existing test suites (Phase 0, Phase 1, backend, frontend) still pass.

## Assumptions

- "Handled" means answered from the inbox or archived; tagging alone doesn't remove a conversation from Smart.
- Read/unread and archived are shared by the workspace (not per person), as in a shared team inbox.
- Answers from the inbox are plain text, like every Coldbrew email; no attachments in answers.
- Only answers recorded from now on have their full text; older ones keep their snippet.
- Forwarding sends a new email containing the original's text (not the original raw message), from the conversation's
  mailbox, so it works with any mail provider.
- Replies the reader can't match to a campaign lead aren't shown (as today).
- AI tagging uses the workspace's existing Claude setup and the cheaper model Coldbrew already uses for scoring; its
  cost is about a tenth of a cent per reply.

## Out of Scope

- Assigning conversations to a person, snoozing, scheduled answers, templates/snippets.
- Attachments (stored or sent), HTML answers, rich-text editing.
- Replies to LinkedIn and Instagram campaigns (they're read on those networks).
- Analytics (Phase 4) beyond keeping tags it will use.
- Coldbrew's own Replies page for CheapSequencer.

## Dependencies

- Phase 0 harness (`e2e/`) and Phase 1 (`specs/002-sending-rules`: stop rules, do-not-contact "Unsubscribed", bounce list).
- Reference `specs/sending-dashboard/cheapsequencer-reference.md` §5 and §6.
