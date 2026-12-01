# Feature Specification: Sending Rules (Phase 1)

**Feature Branch**: `002-sending-rules`
**Created**: 2026-11-25
**Status**: Draft
**Input**: User description: "Sending rules for Coldbrew's own sending (Phase 1), on the sending dashboard only (email-outreacher-master/app/config + backend own-sending: services/own_sending.py, own_mail.py, routers/campaigns.py, senders.py, own_settings.py, exclusions). Make campaigns behave like CheapSequencer's (reference: specs/sending-dashboard/cheapsequencer-reference.md sections 1, 3, 4, 6 "Needs attention", 7 plain text): (1) Send priority per campaign: "Prioritize follow-ups" (default: when more is due than a mailbox's or campaign's limit allows, due follow-ups go before new leads) or "New leads first". (2) Stop rules per campaign, three toggles: stop on reply, stop on bounce, stop on unsubscribe (today all three always stop every campaign of the lead), plus "Stop the rest of the company when a lead replies" (other leads at the same company domain stop too). (3) Bounce list and blacklist: a hard bounce puts the address on a bounce list (never enrolled or emailed again, by any campaign); an unsubscribe (reply classified as unsubscribe, or the one-click link) puts the address on the blacklist / do-not-contact list with reason and source; both lists visible and editable on the dashboard (add by hand, remove), entries are an email address or a domain; bounces at send time (the receiving server refuses the recipient) count as hard bounces; temporary failures are retried, not bounced. (4) One-click unsubscribe link: per campaign toggle "Include an unsubscribe link", which emails get it, and the link text; clicking it unsubscribes the lead without signing in (RFC 8058 List-Unsubscribe-Post header too); applies to emails not yet sent. (5) Campaign limits and schedule: a daily limit per campaign (on top of each mailbox's own limit), per-weekday sending hours (each day its own start/end and on/off), and the send delay (min/max minutes between two sends from the same mailbox) per campaign; the dashboard shows the capacity the settings allow (per inbox per day over the window). (6) Mailbox tags: mailboxes get tags; a campaign's sending mailboxes are chosen by tag (any selected tag; mailboxes tagged later join automatically) plus individually selected mailboxes; enrollment only assigns leads to the campaign's mailboxes. (7) Plain-text toggle per step (formatting removed) and "Include recipient name" in the To field per campaign. (8) "Needs attention" per campaign: failed sends with the reason (e.g. mailbox not connected, missing variable), disconnected mailboxes, leads stuck; and campaign editing is locked while active (pause to edit steps, settings, mailboxes; enrolling and renaming still allowed). Every rule must get E2E tests in the existing harness (e2e/, specs/001-sending-e2e-harness) against the real mail server, written before the code. Constraints: Python stack (FastAPI + Celery), no Rust, no OAuth, open/click tracking stays off, nothing pushed to GitHub, Next.js stays 16.4.3, the rest of Coldbrew is not changed, CheapSequencer integration code is left as it is, existing campaigns keep today's behaviour by default where a new setting would change it unexpectedly."

## Context

Coldbrew's own sending engine already sends campaigns from the team's mailboxes, threads follow-ups, respects each
mailbox's daily limit and a workspace-wide cap, reads replies, bounces and unsubscribes, and stops a lead on any of
them. Phase 0 (`specs/001-sending-e2e-harness`) proved all of that against a real mail server.

What's missing, compared with how the team runs campaigns today in CheapSequencer
(`specs/sending-dashboard/cheapsequencer-reference.md`), is control **per campaign** and protection **across
campaigns**:

- Today every reply, bounce or unsubscribe always stops every campaign of that lead, and nothing else; colleagues at
  the same company keep getting emailed after one of them answers.
- A bounced address can be enrolled again in a new campaign; an unsubscribed address is only safe from campaigns it
  was already in.
- Unsubscribing needs the lead to email back; there's no one-click link.
- When mailboxes are short on capacity, follow-ups and first emails compete with no priority, so a conversation can
  go cold while new leads take the day's sends.
- Limits, hours and the delay between sends are workspace-wide; a campaign can't have its own, and every campaign
  sends from every mailbox.
- When something goes wrong (a mailbox disconnects, a variable is missing) the team only finds out by reading activity.

Users: **Management and admins** set campaigns up; **Sales** watch them. Recipients (the leads) only ever see the
emails and, now, the unsubscribe page.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Stop rules per campaign, and stopping the whole company (Priority: P1)

A manager decides, per campaign, what stops a lead: a reply, a bounce, an unsubscribe (each on or off), and whether a
reply from one person stops everyone else at the same company in that campaign.

**Why this priority**: Emailing colleagues of someone who already replied ("you just spoke to my partner") is the most
visible mistake in B2B outreach and the most common complaint CheapSequencer's setting prevents.

**Independent Test**: In the harness, a campaign with three leads at one company domain; one replies; the other two
stop with reason "company replied" and get no further email. With the company toggle off, they keep receiving
follow-ups. With "stop on reply" off, the replier keeps receiving follow-ups too.

**Acceptance Scenarios**:

1. **Given** a campaign with stop-on-reply on and stop-the-company on, and three enrolled leads with addresses at the
   same company domain, **When** one replies, **Then** that lead stops as "replied" and the other two stop as "company
   replied", and none of the three gets another email from this campaign.
2. **Given** the same setup with stop-the-company off, **When** one replies, **Then** only the replier stops.
3. **Given** stop-on-reply off, **When** a lead replies, **Then** the reply is recorded and shown, and the lead keeps
   receiving the campaign's remaining steps.
4. **Given** stop-on-bounce off, **When** a lead's email bounces, **Then** the bounce is recorded but the lead is still
   never emailed again at that address (the bounce list in User Story 2 still applies).
5. **Given** stop-on-unsubscribe off, **When** a lead unsubscribes, **Then** the lead is still never emailed again by
   any campaign (an unsubscribe is always honoured; see FR-008).
6. **Given** a lead at a free email provider (e.g. gmail.com) replies with stop-the-company on, **Then** no other lead
   is stopped (a shared public domain is not a company).
7. **Given** two campaigns contain leads from the same company, **When** one lead replies in campaign A with
   stop-the-company on, **Then** colleagues in campaign A stop; colleagues in campaign B follow campaign B's own setting.
8. **Given** an existing campaign created before this feature, **Then** it behaves as today: stop on reply, bounce and
   unsubscribe all on; stop-the-company off.

---

### User Story 2 - Bounce list and blacklist (Priority: P1)

An address that hard-bounces is put on a bounce list; an address that unsubscribes is put on the blacklist (do not
contact). No campaign ever enrolls or emails an address on either list. Managers see both lists on the sending
dashboard, can add an address or domain by hand, and can remove an entry.

**Why this priority**: Sending to dead addresses ruins mailbox reputation; emailing people who asked to stop is a legal
risk (CAN-SPAM, GDPR). Both must hold across every campaign, not only the one where it happened.

**Independent Test**: In the harness, a lead's address is refused by the receiving server at send time; it appears on
the bounce list, and enrolling it into a new campaign is refused with "On the bounce list". A lead replies
"unsubscribe"; their address appears on the blacklist with source "Reply classification", and no campaign can enroll
or email them.

**Acceptance Scenarios**:

1. **Given** the receiving server permanently refuses a recipient while an email is being sent, **Then** the send is
   recorded as a bounce (not a retryable failure), the address is added to the bounce list with source "Campaign
   bounce" and the campaign, and the lead stops per the campaign's stop rule.
2. **Given** a delivery-failure notice arrives later for a sent email, **When** it is a permanent failure, **Then** the
   same happens as in scenario 1.
3. **Given** the receiving server answers with a temporary failure (try again later), **Then** the send is retried
   later as today and the address is **not** put on the bounce list.
4. **Given** an address on the bounce list, **When** anyone enrolls it into any campaign, **Then** it is skipped with
   the reason "On the bounce list"; **and** if it's already enrolled elsewhere, it is never emailed (checked again just
   before each send).
5. **Given** a reply classified as an unsubscribe, **Then** the address is added to the blacklist with reason
   "Unsubscribed" and source "Reply classification".
6. **Given** a lead clicks the unsubscribe link (User Story 3), **Then** the address is added to the blacklist with
   source "Unsubscribe link".
7. **Given** a manager adds an email address or a whole domain to either list by hand, **Then** it takes effect at once
   for every campaign; **and** removing an entry lets that address be enrolled again (existing stopped enrollments stay
   stopped).
8. **Given** a Sales user, **Then** they can see both lists but cannot add or remove entries.

---

### User Story 3 - One-click unsubscribe link (Priority: P1)

A manager turns on "Include an unsubscribe link" for a campaign, picks which emails carry it (every email, or only the
first), and the link's text. A lead who clicks it lands on a simple page confirming they won't be emailed again; no
sign-in. Mail apps that offer their own "Unsubscribe" button (one-click) work too.

**Why this priority**: Bulk-sender rules at the big inbox providers expect a one-click unsubscribe, and making
unsubscribing easy keeps people from pressing "spam", which hurts every mailbox.

**Independent Test**: In the harness, an email with the link is delivered; requesting the link (as a browser and as a
mail app's one-click request) unsubscribes that lead only, adds them to the blacklist, stops their campaigns, and
shows the confirmation page. A tampered link does nothing.

**Acceptance Scenarios**:

1. **Given** a campaign with the link on for every email, **When** an email is sent, **Then** its body ends with the
   chosen link text and a link unique to that lead, and the email carries the headers mail apps need to offer one-click
   unsubscribe.
2. **Given** a lead opens the link, **Then** they see a page saying they've been unsubscribed, without signing in;
   **and** the lead's campaigns stop as "unsubscribed" and their address is added to the blacklist (User Story 2).
3. **Given** a mail app sends the one-click unsubscribe request for an email, **Then** the result is the same as
   scenario 2, with no page needed.
4. **Given** the same link is used again, **Then** the page still confirms and nothing is recorded twice.
5. **Given** a link with any character changed, or for a lead that no longer exists, **Then** nobody is unsubscribed and
   the page says the link isn't valid, with no detail about any lead.
6. **Given** the setting is changed (turned on, text changed), **Then** it applies to emails not yet sent; emails
   already sent keep the link they had (and their links keep working).
7. **Given** a campaign with the link off, **Then** emails carry no link in the body (the email header that lets mail
   apps offer unsubscribe stays, as today).

---

### User Story 4 - Follow-ups first when capacity is short (Priority: P2)

Each campaign has a send priority: "Prioritize follow-ups" (default) or "New leads first". When more emails are due
than the mailbox or campaign can send that day, follow-ups to leads already in conversation go first under the
default, and whatever capacity is left goes to new leads.

**Why this priority**: Matters only when capacity is short, but then it decides whether started conversations finish.

**Independent Test**: In the harness, one mailbox with a small daily limit, a campaign with both follow-ups and first
emails due at once; with the default, the follow-ups are sent first; with "New leads first", first emails are.

**Acceptance Scenarios**:

1. **Given** a mailbox that can send 2 more emails today and, due now, 2 follow-ups and 3 first emails in a campaign
   set to "Prioritize follow-ups", **Then** the 2 follow-ups are sent today and the first emails wait.
2. **Given** the same with "New leads first", **Then** 2 first emails are sent today and the follow-ups wait.
3. **Given** capacity for everything that's due, **Then** every due email is sent, whatever the priority.
4. **Given** emails that wait because of priority, **Then** they are sent on the next day with capacity, in the same
   order rule, and never sent twice.

---

### User Story 5 - Campaign limits, per-day hours and send delay (Priority: P2)

A manager sets, per campaign: a daily limit (on top of each mailbox's own), sending hours for each weekday (its own
start and end, and on or off), and the send delay (shortest and longest wait between two sends from the same
mailbox). The settings screen shows how many emails a day these settings allow.

**Why this priority**: Lets the team run a cautious campaign next to a busy one, and match each market's office hours.

**Independent Test**: In the harness, a campaign with a daily limit of 2 sends 2 a day even though its mailboxes could
send more; a campaign whose Saturday is off sends nothing on a simulated Saturday; a campaign with a send delay of
30–40 minutes waits at least 30 minutes between two sends from one mailbox.

**Acceptance Scenarios**:

1. **Given** a campaign daily limit of 2 and mailboxes with room for 30, **Then** the campaign sends at most 2 emails
   that day (follow-ups count toward it); the mailboxes' own limits still apply on top.
2. **Given** Monday 08:00–12:00 and Tuesday 13:00–17:00 in the campaign's timezone, **Then** emails go out only in those
   hours on those days, and a send that falls outside moves to the next open window.
3. **Given** a day switched off, **Then** nothing is sent on it.
4. **Given** a send delay of 30–40 minutes, **Then** two sends from the same mailbox for this campaign are at least 30
   minutes apart, and the actual waits vary within the range.
5. **Given** the settings screen, **Then** it shows the emails per mailbox per day the delay and hours allow, the number
   of mailboxes the campaign uses, and the resulting daily capacity next to the daily limit.
6. **Given** an existing campaign, **Then** its hours are its current window applied to its current days, its delay is
   the workspace's current one, and it has no daily limit, so it sends exactly as today.

---

### User Story 6 - Mailbox tags and choosing a campaign's mailboxes (Priority: P2)

Managers tag mailboxes (e.g. "batch-nov", "agency-a"). A campaign sends from the mailboxes that have any of its chosen
tags, plus any picked one by one; a mailbox tagged later joins automatically. Leads are only ever assigned to the
campaign's mailboxes.

**Why this priority**: Different campaigns need different sender domains and personas; today every campaign shares
every mailbox.

**Independent Test**: In the harness, two mailboxes tagged differently; a campaign set to one tag sends only from that
mailbox; tagging the second mailbox with the campaign's tag makes the next enrolled leads use it as well.

**Acceptance Scenarios**:

1. **Given** mailbox A tagged "x" and mailbox B tagged "y", **When** a campaign is set to tag "x", **Then** every lead
   enrolled is assigned to A and every email goes out from A.
2. **Given** that campaign, **When** B is tagged "x" too, **Then** leads enrolled afterwards are spread over A and B
   (fewest active leads per daily limit first, as today).
3. **Given** a campaign with tag "x" plus mailbox C picked individually, **Then** it uses A and C.
4. **Given** a campaign whose selection matches no connected mailbox, **Then** enrolling skips leads with "No connected
   mailbox in this campaign" and the campaign can't be started.
5. **Given** a mailbox is removed from a campaign's selection (tag removed), **Then** leads already assigned to it keep
   their thread from it (a follow-up never switches sender mid-thread), and it gets no new leads.
6. **Given** an existing campaign with no selection, **Then** it uses every connected sending mailbox, as today.

---

### User Story 7 - "Needs attention" and editing lock (Priority: P3)

Each campaign has a "Needs attention" view listing what's blocking it: failed sends with the reason, mailboxes of the
campaign that are disconnected, and leads that are stuck (paused by a missing variable, or overdue by more than a day).
While a campaign is active, its steps, settings and mailboxes can't be edited (pause it first); leads can still be
added and the campaign renamed.

**Why this priority**: Saves the team reading activity logs; the lock prevents half-edited campaigns sending.

**Independent Test**: In the harness, disconnect a campaign's mailbox (wrong password) and leave a lead without a value
for a variable its step uses; the campaign's "Needs attention" shows both with reasons and a count; trying to edit
steps while active is refused with "Pause it to edit".

**Acceptance Scenarios**:

1. **Given** a send failed because the mailbox's password was refused, **Then** "Needs attention" lists the mailbox as
   disconnected and the affected leads with the reason, and the campaign list shows a count.
2. **Given** a lead paused because a step uses a variable that's empty for them, **Then** it's listed with the step and
   the variable.
3. **Given** a lead whose next send is more than 24 hours overdue, **Then** it's listed as overdue with the likely
   reason (no capacity, window closed, mailbox disconnected).
4. **Given** the problem is fixed (mailbox reconnected, lead resumed), **Then** the item disappears on the next check.
5. **Given** an active campaign, **When** someone tries to change its steps, settings or mailboxes, **Then** it's refused
   with "Pause it to edit steps, settings or mailboxes"; renaming and adding leads still work.

---

### User Story 8 - Recipient name in the To field (Priority: P3)

A campaign can address emails as "Mia Lopez <mia@…>" instead of the bare address.

**Why this priority**: Small polish that some spam filters and readers prefer; CheapSequencer offers it.

**Independent Test**: In the harness, with the toggle on, the delivered email's To shows the lead's name; off, the bare
address.

**Acceptance Scenarios**:

1. **Given** "Include recipient name" on and a lead with a first and last name, **Then** the To field shows
   "First Last <address>".
2. **Given** a lead with no name, **Then** the bare address is used.
3. **Given** the toggle off (the default, as today), **Then** the bare address is used.

### Edge Cases

- A lead's address is on both lists: either list is enough to block it; the reason shown is the first that matched.
- An unsubscribe arrives for an address that's in campaigns of several workspaces: it is honoured everywhere
  (do-not-contact is one list for every workspace, see FR-008).
- A bounce notice can't be matched to a lead (no recognisable recipient): it's recorded, nothing is added to the list.
- A domain entry on the blacklist (e.g. "competitor.com") blocks every address at that domain and its subdomains.
- Company matching ignores free and public email domains (a maintained list: gmail.com, outlook.com, yahoo.com,
  icloud.com, hotmail.com and similar) and uses the lead's company website domain when it's known.
- Stop-on-reply off and the reply is an out-of-office: as today, auto-replies never stop anyone.
- A campaign daily limit lower than the number of due follow-ups: priority decides which go first; the rest wait.
- The campaign timezone's daylight-saving change: hours are kept in local time.
- The one-click unsubscribe request comes from a mail provider's servers (not the lead's browser): it must still work
  and must not need a page to be rendered.
- The unsubscribe page is reached by a link scanner (some corporate mail filters open every link): opening the page
  only shows a confirmation button; the unsubscribe itself happens on the confirmation or on the one-click request.
- A mailbox is tagged for two campaigns: it serves both, within its own daily limit, under each campaign's delay.
- Editing a paused campaign's steps must keep today's guard: a step that was already sent can't be removed.

## Requirements *(mandatory)*

### Functional Requirements

**Stop rules (US1)**

- **FR-001**: Each campaign MUST have three stop rules, each on or off: stop on reply, stop on bounce, stop on
  unsubscribe. A stop applies to that lead's enrollment in that campaign.
- **FR-002**: Each campaign MUST have "Stop the rest of the company when a lead replies". When on, a reply stops every
  other enrollment in that campaign whose address or company website shares the replier's company domain; their stop
  reason is "company replied".
- **FR-003**: Free and public email domains MUST never be treated as a company domain.
- **FR-004**: Existing campaigns MUST default to stop on reply, bounce and unsubscribe on, and company stop off. New
  campaigns MUST default to the same, with company stop on.
- **FR-005**: Auto-replies MUST continue never to stop anyone.

**Bounce list and blacklist (US2)**

- **FR-006**: A permanent refusal of a recipient by the receiving server during sending MUST be recorded as a bounce,
  not a failure to retry. A temporary refusal MUST be retried as today.
- **FR-007**: A permanent bounce (at send time or from a later delivery-failure notice) MUST add the address to the
  bounce list, with source, campaign and time.
- **FR-008**: An unsubscribe (reply classified as one, or the unsubscribe link) MUST add the address to the blacklist
  with reason "Unsubscribed" and its source, whatever the campaign's stop rules say; an unsubscribed address MUST never
  be emailed again by any campaign. **The blacklist is Coldbrew's existing do-not-contact list** (decided 2026-11-25):
  one list for every workspace, the same one Coldbrew's own Settings page shows and that finding companies and people
  already respects. So an unsubscribed person is also never found, made a lead, or written to again anywhere in
  Coldbrew. The list gains an "Unsubscribed" reason and a source for each entry; its existing entries and reasons stay.
- **FR-009**: Enrolling MUST skip any address on either list, with the reason "On the bounce list" or "On the
  do-not-contact list"; and the check MUST be repeated just before each send.
- **FR-010**: Both lists MUST be visible on the sending dashboard with each entry's address or domain, reason, source,
  related campaign and lead where known, and date; Management and admins MUST be able to add an email address or a
  domain and remove an entry; Sales MUST be able to view only. The blacklist view shows the whole do-not-contact list
  (including entries made on Coldbrew's Settings page, such as phone numbers or companies by name); changes made on
  either page show on both.
- **FR-011**: A domain entry MUST block every address at that domain and its subdomains.

**Unsubscribe link (US3)**

- **FR-012**: Each campaign MUST have "Include an unsubscribe link" (on/off), which emails carry it (every email, or the
  first email only) and the link text.
- **FR-013**: Each link MUST be unique to the lead and campaign, impossible to guess or alter into another lead's link,
  and work without signing in.
- **FR-014**: Emails with the link MUST carry the headers that let mail apps offer one-click unsubscribe, and a
  one-click request MUST unsubscribe without showing a page.
- **FR-015**: Opening the link in a browser MUST show a confirmation step before unsubscribing (so link scanners don't
  unsubscribe people), then a page confirming it; a reused link MUST confirm again without recording twice; an invalid
  link MUST reveal nothing about any lead.
- **FR-016**: Changes to the link settings MUST apply only to emails not yet sent; links in sent emails MUST keep working.
- **FR-017**: New campaigns MUST default to the link on, every email, text "Unsubscribe"; existing campaigns MUST
  default to off so their emails don't change. The existing unsubscribe header MUST stay on every email.

**Send priority (US4)**

- **FR-018**: Each campaign MUST have a send priority: "Prioritize follow-ups" (default for new and existing campaigns)
  or "New leads first".
- **FR-019**: When a mailbox or campaign can't send everything due, the scheduler MUST pick by the campaign's priority,
  then by how long each email has been due.

**Campaign limits, hours, delay (US5)**

- **FR-020**: Each campaign MUST have an optional daily limit, counted over all of its emails (first emails and
  follow-ups) per day, on top of each mailbox's and the workspace's limits.
- **FR-021**: Each campaign MUST have sending hours per weekday: each day on or off, with its own start and end, in the
  campaign's timezone.
- **FR-022**: Each campaign MUST have a send delay (shortest and longest minutes between two sends from one mailbox),
  defaulting to the workspace's current delay.
- **FR-023**: The campaign settings MUST show the resulting capacity: emails per mailbox per day the delay and hours
  allow, mailboxes in use, and the daily total next to the daily limit.
- **FR-024**: Existing campaigns MUST be converted so they send exactly as today (current window on current days,
  workspace delay, no daily limit).

**Mailbox tags (US6)**

- **FR-025**: Mailboxes MUST be able to carry tags, added and removed by Management and admins on the sending dashboard.
- **FR-026**: A campaign MUST be able to choose its mailboxes by tags (any selected tag matches) plus individually
  picked mailboxes; with no selection it uses every connected sending mailbox (today's behaviour).
- **FR-027**: Enrollment MUST assign leads only to the campaign's connected mailboxes, spreading load as today; a lead
  MUST keep its mailbox for the whole thread.
- **FR-028**: A campaign with no connected mailbox in its selection MUST refuse to start and skip enrollment with a
  clear reason.

**Needs attention and lock (US7)**

- **FR-029**: Each campaign MUST show a "Needs attention" list: failed sends with reasons, disconnected mailboxes it
  uses, leads paused by a missing variable (with step and variable), and leads more than 24 hours overdue (with the
  likely reason); the campaign list MUST show the count.
- **FR-030**: Items MUST clear when their cause is fixed.
- **FR-031**: While a campaign is active, changes to its steps, settings and mailbox selection MUST be refused with
  "Pause it to edit steps, settings or mailboxes"; renaming and enrolling MUST still work.

**Recipient name (US8)**

- **FR-032**: Each campaign MUST have "Include recipient name" (default off); when on, the To field shows the lead's
  name when known.

**Testing and compatibility**

- **FR-033**: Every acceptance scenario in User Stories 1–8 MUST have an automated test in the E2E harness, written
  and failing before the behaviour is built; dashboard screens MUST have at least one browser test per story.
- **FR-034**: Everything outside the sending dashboard and its engine MUST behave as before, except that the shared
  do-not-contact list gains entries from unsubscribes (FR-008) and Coldbrew's Settings page shows the new "Unsubscribed"
  reason and source; the CheapSequencer integration MUST be unchanged; all existing test suites MUST keep passing.

### Key Entities

- **Campaign rules**: per campaign: stop on reply / bounce / unsubscribe, stop the company, send priority, daily limit,
  hours per weekday, send delay, unsubscribe link (on, which emails, text), include recipient name, mailbox selection.
- **Bounce list entry**: an email address or domain; source (campaign bounce, delivery-failure notice, added by hand);
  related campaign and lead; who added it and when.
- **Blacklist entry**: an entry of Coldbrew's existing do-not-contact list (email address, domain, or the company keys
  it already supports); reason (existing reasons plus "Unsubscribed"); source (unsubscribe link, reply classification,
  added by hand); related lead and campaign when known; when.
- **Mailbox tag**: a short label on a mailbox; a mailbox can have several.
- **Unsubscribe link**: tied to one lead in one campaign; used once or many times; never reveals anything if invalid.
- **Attention item**: a campaign, a kind (failed send, disconnected mailbox, missing variable, overdue), the affected
  lead or mailbox, the reason, when it started.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In harness tests, zero emails are sent to an address after it is on the bounce list or blacklist, or to a
  colleague after a company-stop, across every campaign.
- **SC-002**: A permanent bounce or an unsubscribe is reflected on its list, and the lead stopped, within one inbox
  check (5 minutes in production) or immediately for a bounce at send time and a link click.
- **SC-003**: When capacity is short, 100% of due follow-ups are sent before any first email under "Prioritize
  follow-ups", in harness tests.
- **SC-004**: A campaign never exceeds its daily limit or sends outside its hours, in harness tests over a simulated week.
- **SC-005**: A manager can set up a campaign's rules, hours, limit, mailboxes and unsubscribe link in under 3 minutes
  on the dashboard.
- **SC-006**: Every problem a harness test creates (disconnected mailbox, missing variable, overdue lead) shows in
  "Needs attention" within one scheduler pass, and disappears within one pass after it's fixed.
- **SC-007**: All existing Coldbrew test suites and the Phase 0 E2E suite still pass, and existing campaigns behave
  exactly as before unless a manager changes a setting.

## Assumptions

- "Company domain" is the lead's company website domain when known, otherwise the domain of their email address, and
  never a public email provider's domain.
- A "permanent" bounce is a 5xx answer or a delivery notice with a 5.x.x status; a "temporary" one is 4xx / 4.x.x.
- Campaign daily limits count by the UTC day, the same day boundary mailboxes' daily limits use today.
- When a mailbox serves several campaigns, the delay that applies to a send is the delay of the campaign being sent.
- The unsubscribe page lives on Coldbrew's public web address; in the harness it's the harness dashboard's address.
- The overdue threshold for "Needs attention" is 24 hours.
- Emails are sent as plain text today (no formatting exists to remove), so the per-step "Plain text" toggle from the
  request isn't needed now; see Out of Scope.

## Out of Scope

- Plain-text vs formatted (HTML) emails: today every email is plain text; a formatted mode (and its toggle) is a
  separate feature.
- A/B variants, spintax and subsequences (Phase 3), Master Inbox and reply tags (Phase 2), analytics (Phase 4).
- Open and click tracking (stays off).
- LinkedIn and Instagram campaigns (their stop rules stay as they are).
- CSV import of list entries.
- Any change to the CheapSequencer integration.

## Dependencies

- Phase 0 E2E harness (`e2e/`, `specs/001-sending-e2e-harness`), extended with: a mail-server mode that refuses
  specific recipients (for bounces at send time) and the unsubscribe page on the harness dashboard.
- The feature reference `specs/sending-dashboard/cheapsequencer-reference.md`.
