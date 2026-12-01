---
description: "Task list for Master Inbox and Reply Tags (Phase 2)"
---

# Tasks: Master Inbox and Reply Tags (Phase 2)

**Input**: Design documents from `specs/003-master-inbox/`

**Prerequisites**:

- [plan.md](./plan.md)
- [spec.md](./spec.md)
- [research.md](./research.md)
- [data-model.md](./data-model.md)
- [contracts/api.md](./contracts/api.md)
- [contracts/email-answer-forward.md](./contracts/email-answer-forward.md)
- [quickstart.md](./quickstart.md)

**Tests**: required by the spec (FR-019). Each story's E2E tests are written first and must fail before its code is written. Pure helpers get backend unit tests first.

**Organization**: by user story (spec.md US1–US5).

- Every story depends on the Foundational phase.
- US2–US5 open conversations that US1's reader change creates, so US1 comes first.
- After US1, US2–US5 are independent of each other, except that US3–US5 add their buttons to the thread view built in US2.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: different files, no dependency on an unfinished task
- Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`

## Ground rules for every task

- **Tests first**: run the story's new E2E tests and see them fail before writing its code; then make them pass.
- **CheapSequencer code is off limits**: `services/outreach.py`, `services/sending.py`, `routers/sending.py`, `routers/webhooks.py`, `routers/mailboxes.py`, and Coldbrew's own Replies page.
- **No pages outside `app/config`** change. The only shared-file touches are the ones named here:
  - `dependencies.py` `require_seller` (T008)
  - `crud.py` `remove_email` and the source label (T042)
- **`classify` in `BE/services/own_mail.py` is not changed** (research R1).
- **Migrations** use `models.TABLE_SCHEMA` / `OUTREACH_SCHEMA`, never a hard-coded schema.
- **After changing backend code** that the harness API serves, run `e2e\harness.cmd restart api`. After frontend changes, run `restart web`.
- **No paid calls in the harness**: the stand-in tagger only (T002). The real `.env` / `.env.local` are never read or changed.
- **No commits or pushes** unless the user asks. Next.js stays 16.4.3, and no new packages are added.

---

## Phase 1: Setup

- [X] T001 [P] Extend `e2e/harness/fixtures.py` with the following, and document each in its docstring:
  - `reply_from(..., text=None, html_only=False, attachment=False, refers_to=None)`. `refers_to` sets In-Reply-To and References to a given Message-ID.
  - New builders: `interested_reply`, which has "interested" in the text, and `not_interested_reply`, which has "not interested".
  - `long_reply`, with about 120 kB of the lead's own text.
  - `quoted_reply`, with the lead's text plus an "On … wrote:" quoted block.
  - A `forward` mailbox `colleague@forward.test` in `MAILBOXES`.
- [X] T002 [P] Add `stand_in_tagger(reply_text, answered_text) -> TagResult` to `e2e/harness/ticks.py`. Rules:
  - "not interested" → `not_interested`
  - "interested" → `interested`
  - `[ai-unsure]` → neutral with sure=false
  - `[ai-fails]` → an error result
  - anything else → `neutral`

  Every result uses model `"stand-in"` and tokens (40, 3), and there is no network. Also give `_read(now, tag=...)` a `tag` argument, but don't pass it to `read_inboxes` until T013.
- [X] T003 [P] Add these helpers to `e2e/backend/conftest.py`:
  - `inbox(api, **filters)`, which calls GET `/inbox/conversations` with the contract's query names.
  - `conversation(api, cid)`.
  - `conversation_of(api, lead_key, campaign_id=None)`.
  - `lead_says(sender, lead_key, message, at=None)`, which appends to the sending mailbox via `harness.mail.append_at` and then runs `run_read`.
  - `answer(api, cid, body)`, `forward(api, cid, source, to, note="")`, `set_tag(api, cid, tag)`.
  - `received(address)`, which returns the parsed messages in a GreenMail mailbox.
  - A `manager_api` fixture if the seed has no Management user. If needed, add a stable-id Management user to `e2e/harness/seed.py`.

---

## Phase 2: Foundational (Blocking Prerequisites)

**⚠️ CRITICAL**: No user story work starts until this phase is complete.

- [X] T004 Write migration `BE/migrations/versions/0048_eo_master_inbox.py` per data-model.md:
  - Add `body`, `quoted`, `has_attachments` and `truncated` to `eo_inbound_events`.
  - Create `eo_conversations`, with its checks, unique `enrollment_id` and both indexes.
  - Create `eo_inbox_messages`, with its checks and the `message_id` and `conversation_id` indexes.
  - Widen the `eo_exclusions.source` check with `master_inbox`. Reuse the 0046 `_replace_check` approach, which finds checks by their definition.
  - Backfill conversations from existing events: map tags from type, read them now, and make no AI calls.
  - The downgrade maps `master_inbox` sources to `manual`, restores the check, and drops the tables and columns.
- [X] T005 Update `BE/models.py` to match T004:
  - Add the new `InboundEvent` columns.
  - Add a `Conversation` model and an `InboxMessage` model.
  - Add `CONVERSATION_TAGS` and `TAG_SOURCES` constants.
  - Add `master_inbox` to `EXCLUSION_SOURCES`.
- [X] T006 Write `e2e/backend/test_migration_0048.py`. At head, check that the new tables, columns and checks exist and that `source='master_inbox'` is accepted. Then the backfill:
  1. `alembic downgrade 0047` (subprocess with the harness env).
  2. Insert one enrollment each with a reply, an auto-reply, an unsubscribe and a bounce event.
  3. `upgrade head`.
  4. Check that there are 4 conversations, the tags are neutral / out_of_office / unsubscribe / NULL, and `read_at` is set.
  5. Check that no `eo_provider_calls` rows were added.

  Run it and see it fail before T004 and T005, then pass.
- [X] T007 [P] Write `BE/tests/test_own_mail_full_text.py` first, then add `full_text(msg) -> FullText(body, quoted, has_attachments, truncated)` to `BE/services/own_mail.py` (research R1). Cases:
  - plain text
  - text with an "On … wrote:" block and `>` lines (they go to `quoted`)
  - HTML-only, converted with `html.parser`
  - multipart with an attachment (the flag is set; the attachment text is not included)
  - more than 100 kB (cut, `truncated`)
  - an empty body
- [X] T008 [P] Add `require_seller` (roles `sales`, `management`, `admin`) to `BE/dependencies.py`, next to `require_manager`, with the 403 message "Only Sales, Management and admins can do that." Write unit tests in `BE/tests/test_inbox_roles.py` covering each role, with prospector refused.
- [X] T009 [P] Add an optional `references: list[str] | None = None` to `Outgoing` in `BE/services/own_mail.py`. `build_message` then writes `References` from it when set; otherwise it writes the In-Reply-To value as today. Add a unit test in `BE/tests/test_own_mail_full_text.py` that a message built without `references` is byte-identical to before.
- [X] T010 Create `BE/services/inbox.py`, empty but with a docstring naming its parts (list, thread, answer, forward, housekeeping), and `BE/routers/inbox.py` with an `APIRouter(prefix="/inbox")`. Include the router on the protected router in `BE/main.py`. Run `e2e\harness.cmd restart api` and check that the Phase 0 and 1 suites still pass: `e2e\harness.cmd test backend`.

**Checkpoint**: migration and models are in place, the helpers are tested, and the existing suites are green.

---

## Phase 3: User Story 1 - See every conversation in one inbox (Priority: P1) 🎯 MVP

**Goal**: one row per lead and campaign, with Smart / Non-warmup / All views, filters, search, and workspace isolation.

**Independent Test**: `e2e\harness.cmd test backend -k inbox_list` and `e2e\harness.cmd test browser -g "inbox list"` pass.

- [X] T011 [US1] Write `e2e/backend/test_inbox_list.py`, covering spec US1 sc.1–6 and FR-001–003, then run it and see it fail:
  - **sc.1**: one reply gives a row with lead, messageCount, tag, lastMessageAt, subject and snippet, with `unread: true`.
  - **sc.2**: a reply, an out-of-office and an unsubscribe from three leads: Smart lists only the reply, Non-warmup lists all three.
  - **sc.3**: `warmup_like` sent to a sending mailbox and `tick warm` run: nothing in Smart or Non-warmup, and `GET /inbox/warmup` lists the warmer's messages.
  - **Bounce** (`bounce_for`): it appears in Non-warmup with no tag and never in Smart.
  - **Deferred** (4.x.x): it creates no conversation.
  - **sc.4**: the unread, archived (set directly in the DB for now), campaign, mailbox and tag filters (auto tags out_of_office / unsubscribe) each work and combine.
  - **sc.5**: `q` matches the lead's name, company, address, and a word in the snippet.
  - **sc.6**: a second workspace sees nothing, and another workspace's id gives 404 on GET `/inbox/conversations/{id}`. Add a second workspace to `e2e/harness/seed.py` if missing.
  - **Ordering**: a lead replying twice gives one row with 2+ messages, and the latest message sets the date and snippet.
- [X] T012 [P] [US1] Write the "inbox list" block of `e2e/browser/tests/inbox.spec.ts` (Sales user), then run it and see it fail:
  - Master Inbox is in the sidebar with the Smart count.
  - The page lists the reply row, unread, with its tag badge.
  - The Non-warmup and All tabs change the rows, and All shows the Warm-up section.
  - Search narrows the list.
  - Filtered-to-nothing shows the empty state.
- [X] T013 [US1] In `BE/services/own_sending.py` `read_inboxes`, after each new event commit, upsert `eo_conversations` per data-model.md "State changes":
  - Set the times, but only to later values.
  - Clear `read_at` and `archived_at`.
  - Set the auto tag (`neutral` / `out_of_office` / `unsubscribe`), with `tag_source='auto'` and `tag_event_id`, unless `tag_source='person'`.
  - A bounce keeps the tag. A deferred notice is skipped.

  Also accept the `tag=` argument here (stored for US4; no tagging yet), and have `e2e/harness/ticks._read` pass `stand_in_tagger`.
- [X] T014 [US1] Add `list_conversations(session, workspace_id, view, unread, archived, campaign_id, mailbox_id, tag, q, limit, offset)` and `warmup_messages(session, workspace_id, limit=50)` to `BE/services/inbox.py`:
  - One query, with a `LATERAL` latest message across step runs, events and inbox messages, plus a correlated message count.
  - The Smart, Non-warmup and archived predicates from data-model.md.
  - `ILIKE` search over the lead's name, company and email, and over the snippet and body of received and inbox messages.
  - `counts.smart` and `counts.unread`.
- [X] T015 [US1] Add `GET /inbox/conversations` and `GET /inbox/warmup` to `BE/routers/inbox.py`, with pydantic models in camelCase per contracts/api.md and the read guards (`get_current_user`, `require_workspace_id`). Restart the API, and check that T011 passes.
- [X] T016 [P] [US1] Add the inbox types (`Tag`, `ConversationRow`, `Message`, `ConversationList`, `WarmupRow`) and `fetchConversations(filters)` / `fetchWarmup()` to `FE/lib/config-api.ts`, using the existing `api<T>` / `useApi`.
- [X] T017 [P] [US1] Build `FE/components/config/inbox/inbox-list.tsx`:
  - View tabs: Smart / Non-warmup / All.
  - Filter controls: Unread only, Archived, Campaign, Mailbox, Tag.
  - A search field with a visible label, debounced.
  - Rows showing sender, count, tag badge, date, subject and snippet, with unread in bold.
  - Paging ("Load more").
  - Empty and filtered-zero states, and a Warm-up section in All.
- [X] T018 [US1] Create `FE/app/config/inbox/page.tsx` as a split pane, with the list left and a placeholder thread right, and the selected conversation in `?c=`. On phones, the list and thread are full width. Add `{ href: "/inbox", label: "Master Inbox", icon: Inbox }` after Activity in `FE/components/config/shell.tsx` NAV, with the Smart count badge. Run `restart web`, and check that T012 passes.

**Checkpoint**: US1 is green, and the inbox lists real conversations.

---

## Phase 4: User Story 2 - Read the whole conversation (Priority: P1)

**Goal**: every sent and received message, oldest first, with full text, the header "mailbox · campaign" and the lead's status, and read-on-open.

**Independent Test**: `e2e\harness.cmd test backend -k inbox_thread` and `-g "inbox thread"` pass.

- [X] T019 [US2] Write `e2e/backend/test_inbox_thread.py`, covering spec US2 sc.1–4, FR-004–006 and the edge cases, then run it and see it fail:
  - **sc.1**: after email 1, a follow-up (via `send_rounds`) and a `quoted_reply`, there are 3 messages oldest first. The kinds are sent, sent, received. The sent bodies equal the step runs' bodies, the received `body` is the lead's text only, and `quoted` holds the quoted block.
  - **sc.2**: `POST …/read {read:true}` gives `unread: false` in the list.
  - **sc.3**: an event inserted with `body` NULL (pre-feature) gives `fullTextKept: false`, with the snippet as body.
  - **sc.4**: the header is `mailbox = send1@…`, the campaign name, and `leadStatus` "Stopped: replied".
  - **Edge cases**:
    - a `long_reply` gives `truncated: true` and at most 100 kB stored
    - an HTML-only reply gives its plain text
    - an attachment gives `attachments: true`
    - the sender account deleted gives `mailboxGone: true` and the thread still loads
- [X] T020 [P] [US2] Write the "inbox thread" block of `e2e/browser/tests/inbox.spec.ts`, then run it and see it fail:
  - Clicking the row shows the messages in order, with the full reply text, the "Show quoted text" toggle and the header line.
  - The row turns from unread to read.
- [X] T021 [US2] In `BE/services/own_sending.py` `read_inboxes`, call `own_mail.full_text(msg)` and store `body`, `quoted`, `has_attachments` and `truncated` on the inserted `eo_inbound_events` row.
- [X] T022 [US2] Add `get_conversation(session, workspace_id, conversation_id, user)` to `BE/services/inbox.py`. It returns:
  - The merged messages: step runs with status sent, events other than deferred, and inbox messages, oldest first.
  - The header: mailbox, campaign, lead status label from status + stop_reason, and `mailboxGone`.
  - `lists`: `address_keys` against `eo_exclusions` and `eo_bounces`.
  - `can`: `answer`, plus `removeFromBlacklist` for managers only.

  Also add `set_read(…)`.
- [X] T023 [US2] Add `GET /inbox/conversations/{id}` (read guard) and `POST /inbox/conversations/{id}/read` (`require_seller`) to `BE/routers/inbox.py`. Restart the API, and check that T019 passes.
- [X] T024 [US2] Build `FE/components/config/inbox/inbox-thread.tsx`:
  - The header "mailbox · campaign" with the lead status.
  - Messages as cards showing sender, time and text.
  - Quoted text collapsed behind a toggle.
  - Notes for "Full text wasn't kept", "attachments not shown" and "cut at 100 kB".
  - A skeleton while loading.

  Add `fetchConversation`/`setRead` to `FE/lib/config-api.ts`. The page calls `setRead(true)` when a conversation opens. Run `restart web`, and check that T020 passes.

**Checkpoint**: US1 and US2 are green.

---

## Phase 5: User Story 3 - Answer from the inbox (Priority: P1)

**Goal**: answers go from the enrollment's mailbox, in the thread, with the signature. They are recorded, counted and handled, and refused with a reason when they can't be sent.

**Independent Test**: `e2e\harness.cmd test backend -k inbox_answer` and `-g "inbox answer"` pass.

- [X] T025 [US3] Write `e2e/backend/test_inbox_answer.py`, covering spec US3 sc.1–5, FR-007–009 and contracts/email-answer-forward.md, then run it and see it fail:
  - **sc.1**: the answer arrives in the lead's GreenMail box. Check that:
    - `From` is send1, with the persona name.
    - `Subject` is `Re: <lead's subject>`, with no doubled "Re:".
    - `In-Reply-To` is the lead's latest Message-ID.
    - `References` contains the thread's first Message-ID and ends with the lead's.
    - The body ends with the persona signature.
    - There is no `List-Unsubscribe-Post` and no unsubscribe link.
  - **sc.2**: the thread shows a message with `kind: answer` and `sentBy` the Sales user, and the conversation is `handled` and gone from Smart. A newer lead reply brings it back to Smart.
  - **sc.3**: a paused mailbox or a deleted sender account gives 409 with the reason. Nothing is stored and nothing is delivered.
  - **sc.4**: `eo_sender_usage` for send1 goes up by 1. There are no new `eo_step_runs`, and the enrollment's status, next_step_order and next_run_at are unchanged.
  - **sc.5**: the lead on the bounce list, or on the do-not-contact list, gives 409 naming the list.
  - **Other cases**:
    - The lead answers back, referring only to the answer's Message-ID and from a different address at the same lead, and it joins the same conversation.
    - Two answers sent back to back both arrive and both show.
    - A conversation with only a bounce gives 409 "no message from the lead".
- [X] T026 [P] [US3] Write the "inbox answer" block of `e2e/browser/tests/inbox.spec.ts`, then run it and see it fail:
  - Type an answer, press Send, and it appears in the thread. The row leaves Smart.
  - With the mailbox paused (API), Send shows the reason and the typed text is still in the box after a reload (draft kept).
- [X] T027 [US3] Add `answer(session, workspace_id, conversation_id, user, body)` to `BE/services/inbox.py`, following contracts/email-answer-forward.md and research R4:
  1. Check the mailbox, its state and the lists.
  2. Build the email: `build_message(Outgoing(..., in_reply_to=…, references=[…]))` with the persona signature and `reply_subject`.
  3. Send it with `smtp_send` in `asyncio.to_thread`, using the Vault password.
  4. Insert the `eo_inbox_messages` row.
  5. Upsert `eo_sender_usage` by +1.
  6. Set `handled_at`/`read_at`/`last_message_at`.

  Each refusal is a typed exception carrying the contract's sentence.
- [X] T028 [US3] In `BE/services/own_sending.py` `_match`, after the `eo_step_runs` lookup, find `eo_inbox_messages.message_id` in `refers_to` and return that conversation's enrollment and lead.
- [X] T029 [US3] Add `POST /inbox/conversations/{id}/answer` (`require_seller`) to `BE/routers/inbox.py`. It maps refusals to 409 and SMTP errors to 502 with the contract's wording, and returns 201 `{message, conversation}`. Restart the API, and check that T025 passes.
- [X] T030 [US3] Build `FE/components/config/inbox/answer-box.tsx`:
  - A labelled plain-text box, keeping a draft per conversation in `sessionStorage` (wrapped in try/catch).
  - A "Send answer" button showing the mailbox it sends from.
  - Disabled with the reason when `can.answer` is false.
  - The error shown inline with the text kept, and cleared after success.

  Add `answer()` to `FE/lib/config-api.ts`. Run `restart web`, and check that T026 passes.

**Checkpoint**: the MVP (US1–US3) is green. Show the user.

---

## Phase 6: User Story 4 - Tag how it went (Priority: P2)

**Goal**: automatic tags, with AI for real replies, Neutral as the fallback, usage logged, and a person's tag never overwritten.

**Independent Test**: `e2e\harness.cmd test backend -k inbox_tags` and `-g "inbox tags"` pass.

- [X] T031 [US4] Write `e2e/backend/test_inbox_tags.py`, covering spec US4 sc.1–4, FR-010–012 and SC-005, then run it and see it fail:
  - **sc.1**: an out-of-office gives `out_of_office`, and an unsubscribe reply gives `unsubscribe`.
  - **sc.2**: stand-in results:
    - `interested_reply` gives `interested`.
    - `not_interested_reply` gives `not_interested`.
    - `[ai-unsure]` and `[ai-fails]` give `neutral`.
    - Each tagging has an `eo_provider_calls` row with action "Tag replies", model "stand-in" and its tokens. The `[ai-fails]` row has status `failed`.
    - A second `tick read` adds no second row for the same event (idempotency key).
  - **Reply shown before tagging**: run `_read` with a checking tagger that asserts the conversation row already exists with `neutral` when it is called.
  - **sc.3**: `PUT …/tag {interested}` gives `tagSource: person`, with `tag_set_by` and `tag_set_at` set. Then a `not_interested_reply` and an out-of-office from the lead leave it `interested` (SC-005).
  - **Stale guard**: two replies in one tick, where the later one says "not interested", give `not_interested`.
  - **sc.4**: the tag filter lists only that tag.
  - **Default tagger**: with no API key (the harness), `read_inboxes` called without `tag` leaves the reply Neutral and adds no usage rows.
- [X] T032 [P] [US4] Write `BE/tests/test_reply_tagger.py` first, with a fake `AsyncAnthropic` whose `messages.parse` returns a canned result. Cases:
  - a parsed interested result with sure true
  - sure false gives neutral
  - `stop_reason="refusal"` gives neutral with an error
  - `parsed_output=None` gives neutral
  - `anthropic.APIConnectionError` gives neutral with `error_message`
  - the text sent is capped at 4 kB each
  - the model comes from the setting
- [X] T033 [US4] Write `BE/services/reply_tagger.py` per research R3: `ReplyTag`, `TagResult`, and `ReplyTagger(api_key, model, client=None, base_url=None)` with `max_retries=2, timeout=20.0`, using `messages.parse(output_format=ReplyTag, output_config={"effort": "low"})`. Add `default_tagger(settings)`, which returns a bound `tag` callable or None when there is no `anthropic_api_key`. Check that T032 passes.
- [X] T034 [US4] In `BE/services/own_sending.py` `read_inboxes`:
  - Collect the tick's new `reply` events, then tag them **after** every mailbox has been read, at most 100, logging any overflow.
  - Pass each reply the lead's own words plus the step text it answers.
  - Write the result with the guarded update (`tag_source='auto' AND tag_event_id=:e`).
  - Record each call with `ProviderCallRepo(session).record(..., "claude", "messages", status, key=f"reply-tag:{event_id}", cost_usd=cost_usd(...), action="Tag replies", model=..., lead_id=..., input_tokens=..., output_tokens=...)`.
  - When `tag` is not passed, use `default_tagger(get_settings())`.
  - One tagging failing never stops the others.

  Restart the API, and check that T031 passes.
- [X] T035 [US4] Add `PUT /inbox/conversations/{id}/tag` (`require_seller`, 422 for unknown tags) to `BE/routers/inbox.py`, with `set_tag(…)` in `BE/services/inbox.py`.
- [X] T036 [P] [US4] Write the "inbox tags" block of `e2e/browser/tests/inbox.spec.ts`: change a row's tag from the thread's tag menu, the badge updates, and the Tag filter shows it.
- [X] T037 [US4] Build `FE/components/config/inbox/tag-menu.tsx`: a badge with a label plus colour for each of the five tags, and a menu to change it, showing "set by <name>" when a person set it. Add `setTag()` to `FE/lib/config-api.ts`, and wire the menu into `inbox-thread.tsx` and the Tag filter in `inbox-list.tsx`. Run `restart web`, and check that T036 passes.
- [X] T038 [P] [US4] Check that the Usage page (`FE` Usage/AI costs component that reads `claude_per_use`) shows a new action "Tag replies" without code changes. This is a read-only check. If it maps labels and hides unknown ones, report it to the user instead of editing the page (FR-018).

**Checkpoint**: US1–US4 are green.

---

## Phase 7: User Story 5 - Keep the inbox tidy (Priority: P2)

**Goal**: mark read/unread, archive and unarchive, forward, unsubscribe, and remove from the blacklist (managers only).

**Independent Test**: `e2e\harness.cmd test backend -k inbox_housekeeping` and `-g "inbox housekeeping"` pass.

- [X] T039 [US5] Write `e2e/backend/test_inbox_housekeeping.py`, covering spec US5 sc.1–5, FR-013–017 and the edge cases, then run it and see it fail:
  - **sc.1**: mark unread gives `unread: true`, and the row appears in the unread filter.
  - **sc.2**: archive takes the row out of Smart and Non-warmup and into the archived filter. A new lead reply unarchives it and marks it unread. Unarchive works too.
  - **sc.3**: forwarding the lead's reply to `colleague@forward.test` with a note:
    - The email arrives from send1 with `Fwd: <subject>`, the note, and the "Forwarded message" block with From, Date, Subject, To and the full text.
    - The thread shows a forward with the note.
    - A forward to an address on the do-not-contact list is sent with `listed: true`.
    - A source from another conversation gives 404.
  - **sc.4**: Unsubscribe adds an `eo_exclusions` entry with reason `unsubscribed`, source `master_inbox` and the lead and campaign. Every active or paused enrollment of the lead ends `stopped` / `unsubscribed`, the tag is `unsubscribe` (person), and the next `tick send` sends the lead nothing.
  - **sc.5**:
    - A manager's "Remove from blacklist" deletes the lead's email entry. A domain entry and the bounce list stay, and the enrollments stay stopped.
    - Sales get 403 on that route, and `can.removeFromBlacklist` is false for them.
  - **FR-017**: a prospector gets 403 on every `/inbox/*` route.
- [X] T040 [P] [US5] Write the "inbox housekeeping" block of `e2e/browser/tests/inbox.spec.ts`:
  - Archive, then the row moves to Archived.
  - Mark unread.
  - Forward through the dialog, with a success message.
  - Unsubscribe with a named confirmation, after which the tag becomes Unsubscribe.
  - The manager sees "Remove from blacklist"; the Sales user doesn't.
- [X] T041 [US5] Add these to `BE/services/inbox.py`:
  - `set_archived(…)`, which also sets `handled_at`.
  - `forward(…)`, following contracts/email-answer-forward.md: the source must belong to the conversation, the `to` address is validated, and it records `eo_inbox_messages` (kind forward, `listed`) and counts sender usage.
  - `unsubscribe(…)`, using `ExclusionRepo.add_unsubscribe(..., "master_inbox", ...)`, then stopping all of the lead's active or paused enrollments in the workspace and setting the person tag.
  - `remove_from_blacklist(…)`.
- [X] T042 [US5] In `BE/crud.py`:
  - Add `ExclusionRepo.remove_email(address) -> int`, which deletes `key_type='email'` rows for the address only.
  - Add the source label "Master Inbox" wherever exclusion sources are labelled.
- [X] T043 [US5] Add these routes to `BE/routers/inbox.py`:
  - `POST …/archive`, `POST …/forward` and `POST …/unsubscribe` (`require_seller`).
  - `DELETE …/blacklist` (`require_manager`).

  Restart the API, and check that T039 passes.
- [X] T044 [US5] Build `FE/components/config/inbox/forward-dialog.tsx`, with labelled To and Note fields, validation on blur and a "Forward message" button. Add an action bar to `inbox-thread.tsx`:
  - Mark unread, Archive/Unarchive and Forward.
  - Unsubscribe, with a confirmation that names the lead.
  - Remove from blacklist, only when `can.removeFromBlacklist` is true.

  Add the API calls to `FE/lib/config-api.ts`, and show the source "Master Inbox" in `FE/components/config/lists.tsx`. Run `restart web`, and check that T040 passes.

**Checkpoint**: all stories are green.

---

## Phase 8: Polish & Cross-Cutting

- [X] T045 Performance check (plan Performance Goals). Add a one-off script, `e2e/harness/perf_inbox.py`, that seeds 10,000 conversations in a throwaway workspace, then times `GET /inbox/conversations` (Smart, a search, and a tag filter) 50 times each, and a 200-message thread. Record the p95 in `specs/003-master-inbox/research.md` under "Measured". If the list p95 is 300 ms or more, add the index research R9 names and measure again.
- [X] T046 Run the whole harness suite 3 times in a row (`e2e\harness.cmd test`). Both suites must be green every time. Record counts and times in `specs/003-master-inbox/research.md` under "Measured" (SC-006).
- [X] T047 [P] Run these checks:
  - `BE` `pytest`: the same results as the Phase 1 baseline (3 live-DB-only failures) plus the new unit tests.
  - `FE`: `node --test "tests/*.test.mjs"`, `npx tsc --noEmit`, and `npx eslint app/config components/config`.

  There must be no new errors.
- [X] T048 [P] Verify migrations both ways in the harness, with seeded inbox data: `alembic downgrade 0047`, then `upgrade head`. Rows must be intact and the backfill as in T006.
- [X] T049 [P] Review `git diff --stat`. CheapSequencer files, Coldbrew's Replies page and pages outside `app/config` must be unchanged, apart from the touches named in the ground rules. List them in the final report (FR-018).
- [X] T050 [P] Update `e2e/README.md` (new fixtures, stand-in tagger, forward mailbox) and `specs/003-master-inbox/quickstart.md` with anything that changed while building.
- [X] T051 Create the implementation PHR under `history/prompts/003-master-inbox/`, and report SC-001…SC-006 to the user.

---

## Dependencies & Execution Order

- **Setup (1)**: T001–T003 in parallel.
- **Foundational (2)**: T004 → T005 → T006. T007, T008 and T009 run in parallel with them. T010 comes after T005.
- **US1 (3)**: after Foundational. T011 and T012 (tests) → T013 → T014 → T015. Then T016 and T017 in parallel, then T018.
- **US2 (4)**: after US1, because it opens US1's conversations.
- **US3 (5), US4 (6) and US5 (7)**: after US2, because they add to `inbox-thread.tsx`. They are independent of each other.
  - US3 and US5 both send mail through `services/inbox.py`: do US3's T027 before US5's T041 (the same send helper).
  - US4's T034 and US3's T028 both edit `own_sending.py`: in order, T028 then T034.
- **Shared files, edited in order**:
  - `inbox.spec.ts`: T012, T020, T026, T036, T040.
  - `services/inbox.py`: T014, T022, T027, T035, T041.
  - `routers/inbox.py`: T015, T023, T029, T035, T043.
- **Polish (8)**: after the stories wanted.

### Parallel opportunities

- T001, T002 and T003 together.
- T007, T008 and T009 alongside T004–T006.
- T016 and T017 alongside T013–T015.
- T020 alongside T019.
- T026 alongside T025.
- T032 and T036 alongside T031.
- T038 any time after US4.
- T040 alongside T039.
- In Polish, T047–T050 together.

## Parallel Example: User Story 1

```text
After T011 + T012 (tests, failing):
  backend: T013 → T014 → T015            (same modules: in order)
  frontend, in parallel: T016 (API types), T017 (list component)
then T018 (page + nav), browser test T012 passes
```

## Implementation Strategy

1. Setup + Foundational. Stop and report if the migration's backfill test (T006) can't be made to pass both ways.
2. **MVP = US1 + US2 + US3** (all P1): see, read and answer. Validate with the harness, then show the user.
3. Then US4 (tags, AI with the stand-in) and US5 (housekeeping), each a stopping point.
4. If a new test exposes a bug in existing engine behaviour, keep it failing and report it; don't fix it silently.

## Notes

- 51 tasks. [P] = different files, no unfinished dependency.
- Per story: US1 8 (T011–T018), US2 6 (T019–T024), US3 6 (T025–T030), US4 8 (T031–T038), US5 6 (T039–T044). Setup 3, Foundational 7, Polish 7.
- No commits or pushes unless the user asks.
