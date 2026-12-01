# Research: Master Inbox and Reply Tags (Phase 2)

**Feature**: `003-master-inbox` | **Date**: 2026-11-26 | **Spec**: [spec.md](spec.md)

Each decision below was made by reading the engine as it stands after Phase 1. The code it rests on:

- `services/own_sending.py` `read_inboxes` / `_match` / `send_due`
- `services/own_mail.py` `classify` / `build_message` / `own_words`
- `models.py`: `InboundEvent`, `StepRun`, `Enrollment`, `SenderAccount`, `Persona`, `Exclusion`, `ProviderCall`, `WarmupMessage`
- `services/scoring.py` `CompanyScorer`
- `dependencies.py` role guards

No item is left as NEEDS CLARIFICATION. The one product question (how tags are chosen) was settled in the spec: **AI, option A**.

---

## R1. Where the full text of an answer is kept

- **Decision**: add four nullable columns to `eo_inbound_events`:
  - `body`: what the lead wrote, plain text.
  - `quoted`: the quoted earlier email under it.
  - `has_attachments`: boolean.
  - `truncated`: boolean.

  `body IS NULL` means the full text wasn't kept. That covers rows from before this feature (FR-006). `body` and `quoted` together are capped at 100 kB (FR-004); past that, the text is cut and `truncated` is set.
- **Rationale**: one row per received message already exists, and it is unique per mailbox and Message-ID. The text belongs to that row. The unused `raw` JSONB column can't be searched with a plain `ILIKE` and would hide the shape. The text Coldbrew *sent* is already kept in full in `eo_step_runs.body`/`subject`, so nothing is needed on the sending side.
- **How the text is read**: a new `own_mail.full_text(msg) -> FullText(body, quoted, has_attachments, truncated)` does this:
  - Takes the `text/plain` part.
  - Falls back to the `text/html` part converted to text with the standard library's `html.parser` (no new dependency), for HTML-only replies.
  - Splits off the quoted part with the existing `QUOTE_START`/`>` rules (`own_words`).

  `classify` is **not** changed, so classification, snippets and the Phase 0/1 behaviour stay exactly as tested.
- **Alternatives rejected**:
  - A separate `eo_messages` table: it duplicates the event row and needs a join everywhere.
  - Storing the raw RFC 822 message: too large, may hold attachments, and isn't needed for plain-text display.

## R2. What a "conversation" is, and where its state lives

- **Decision**:
  - **A conversation is one enrollment**: a lead in a campaign. That is exactly what `_match` returns for every recorded event.
  - Its person-set and derived state lives in a new table, **`eo_conversations`**, with one row per enrollment. The inbox reader creates the row when it records the first event for that enrollment. The fields:
    - `tag`, `tag_source` (`auto` or `person`), `tag_event_id`, `tag_set_by`, `tag_set_at`
    - `read_at` (null means unread)
    - `archived_at`, `handled_at`
    - `last_message_at`, `last_inbound_at`, `last_reply_at`
  - Events whose enrollment was deleted (`enrollment_id` set to NULL) are not shown. The edge case already places unmatched mail out of scope.
- **Rationale**:
  - The list must filter and sort by tag, unread, archived and Smart over thousands of rows, so these need real, indexed columns.
  - The person-set parts (the tag a person chose, read, archived) have to be stored somewhere anyway.
  - The message list itself (step runs, events, inbox answers) stays derived from the engine's own rows. Nothing is copied.
- **When a conversation is listed**: once it has at least one received message (reply, auto-reply, unsubscribe or bounce) or one message sent from the inbox. Enrollments that have only been sent to belong on the Activity page, not the inbox. Deferred notices (4.x.x) are not from the lead, so they don't create or bump a conversation. They stay on Activity as today.
- **Views** (FR-002):
  - **Smart**: has at least one `reply` event, `archived_at IS NULL`, tag not `out_of_office`/`unsubscribe`, and (`handled_at IS NULL OR handled_at < last_reply_at`). An answer sets `handled_at = now`. A newer reply makes the conversation unhandled again without any extra write.
  - **Non-warmup**: every conversation that isn't archived.
  - **All**: the same, plus the warm-up section (R8).
  - The `archived` filter switches to archived conversations only.
- **Unread and archive** (FR-013): every new recorded event sets `read_at = NULL` and `archived_at = NULL`. Both values are shared by the whole workspace (Assumptions).
- **Backfill (migration 0048)**:
  - Create conversations for existing enrollments that have reply, auto-reply, unsubscribe or bounce events.
  - Tags map from type: `reply` → `neutral`, `auto_reply` → `out_of_office`, `unsubscribe` → `unsubscribe`, bounce → none. Source is `auto`.
  - Mark them read (`read_at` = migration time) so the inbox doesn't open with every old reply unread. They are still not handled, so old real replies appear in Smart until someone archives or answers them.
  - **No AI on backfill**: no surprise spend.
- **Alternatives rejected**:
  - Computing everything on read: there is nowhere to put the person-set fields, and filtering by tag gets slow.
  - A key of lead plus mailbox: one lead can be in two campaigns, and the spec says one conversation per lead **and campaign**.

## R3. The AI tagger (FR-011)

- **Decision**: a new `services/reply_tagger.py`, modelled on `services/scoring.CompanyScorer`:

  ```python
  class ReplyTag(BaseModel):               # structured output via client.messages.parse(output_format=...)
      tag: Literal["interested", "not_interested", "neutral"]
      sure: bool

  @dataclass
  class TagResult:
      tag: str            # "interested" | "not_interested" | "neutral"
      model: str
      input_tokens: int = 0
      output_tokens: int = 0
      error: str | None = None   # services/claude.error_message(exc) on failure

  class ReplyTagger:
      def __init__(self, api_key, model, client=None, base_url=None): ...
      #   AsyncAnthropic(max_retries=2, timeout=20.0)
      async def tag(self, reply_text: str, answered_text: str) -> TagResult: ...
  ```

  - **Model**: `settings.claude_scoring_model`, which defaults to `claude-haiku-5-5`. That is the cheaper model Coldbrew already uses for scoring.
  - **Input**: the lead's own words (up to 4 kB) plus the step text it answers (up to 4 kB). Prompts stay small: about 2,000 input tokens and 20 output tokens, roughly $0.0003 per reply at Haiku prices (`services/claude.PRICES`).
  - **Neutral fallback**: any of these gives Neutral:
    - an error
    - a refusal
    - an unreadable answer
    - `sure = false`
    - no `ANTHROPIC_API_KEY`
- **Where it runs**: `read_inboxes(..., tag=...)` takes an injectable `tag` callable, in the same style as `fetch`, `alert` and `deliver`.
  - Every new `reply` event is committed with tag **Neutral first**. The reply is in the inbox at once.
  - After **all** mailboxes have been read, the tick tags that pass's new replies, at most 100 per tick. Anything past the cap stays Neutral and is logged.
  - The AI result is written with a guarded update: `WHERE id = :conversation AND tag_source = 'auto' AND tag_event_id = :event`.
    - It never replaces a tag a person set (FR-012).
    - An older reply's result never replaces a newer one's.
  - Default when `tag` isn't passed: a real `ReplyTagger` if `anthropic_api_key` is set, else none (Neutral, nothing recorded). `jobs.own_read` passes nothing, so production gets the default.
- **Usage logging**: every call is logged on the Usage page.
  - The record call is `ProviderCallRepo.record(workspace_id, "claude", "messages", "succeeded"|"failed", key=f"reply-tag:{event_id}", cost_usd=cost_usd(model, in, out), action="Tag replies", model=model, lead_id=..., input_tokens=..., output_tokens=...)`.
  - The idempotency key means a retried tick never pays twice.
  - `ProviderCallRepo.claude_per_use` groups by `action`, so "Tag replies" shows on the Usage page with no Usage page change. The tasks verify the page renders an unknown action label.
- **Harness**: `e2e/harness/ticks._read` passes a deterministic **stand-in tagger** that makes no network call (FR-019):
  - `not interested` → not_interested
  - `interested` → interested
  - `[ai-unsure]` → sure=false
  - `[ai-fails]` → error
  - anything else → neutral

  It returns token counts with model `"stand-in"`, so the usage-row path is tested too. The harness already blanks `PROVIDER_KEYS`, so the real tagger can't run there.
- **Alternatives rejected**:
  - Tagging inside the per-message loop: one slow AI call would delay recording the other mailboxes' mail.
  - A separate Celery task per reply: more moving parts for a few calls per tick. It can come later if volume needs it.
  - Keyword rules: the user chose AI.

## R4. Answering from the inbox (FR-007–FR-009)

- **Decision**: `POST /inbox/conversations/{id}/answer` sends **synchronously in the request**: `smtp_send` runs in `asyncio.to_thread` with the mailbox's existing timeout. Outgoing inbox mail is stored in a new table, **`eo_inbox_messages`**, with `kind` = `answer` or `forward`.
- **The mailbox**: `enrollment.sender_account_id`, the mailbox the lead was emailed from, and never another.
  - Account is NULL or gone: refused with "The mailbox this lead was emailed from has been removed."
  - Paused, failed, or no SMTP secret: refused with the mailbox's state.
  - SMTP error: refused with the server's message.

  In every refusal the browser keeps the text (FR-009).
- **The lists**: before sending, the lead's `address_keys(email, domain)` are checked against `eo_exclusions` and `eo_bounces`, as `send_due` does. A match refuses with the list and the entry.
- **The email**:
  - Built with `build_message(Outgoing(...))`.
  - `from_name`: `account.from_name`, else the persona's name. Signature: the mailbox persona's `signature`, exactly as campaign sends do (`own_sending.py:330`).
  - Subject: `reply_subject(<lead's latest subject>)`.
  - Threading: `in_reply_to` is the lead's latest message's Message-ID. A new optional `Outgoing.references: list[str] | None` carries `[enrollment.thread_message_id, …, lead's latest]`. When it's unset, `References = In-Reply-To` as today, so existing sends are unchanged.
  - **No unsubscribe link or List-Unsubscribe-Post** on a person's one-to-one answer; the mailto `List-Unsubscribe` stays, as on every email.
  - No open or click tracking (none exists).
- **After sending**:
  - Insert the `eo_inbox_messages` row with `sent_by`, `message_id`, `in_reply_to` and `references`.
  - Increment `eo_sender_usage` for the mailbox and day, with the same upsert as `send_due` (FR-008).
  - Set `handled_at = now` and `read_at = now`.

  The daily limit **counts** answers but **never blocks** them: a person answering a lead isn't outreach. Because answers live outside `eo_step_runs`, campaign limits, priority, attention and step counts are untouched, and the answer never moves an enrollment (spec US3 sc.4).
- **Lead replies to an answer**: `_match` also looks up `eo_inbox_messages.message_id` (after `eo_step_runs`) when the lead replies to an answer, so the next reply lands in the same conversation even if the lead's address differs.
- **Two people answering at once**: each request sends and inserts its own row. Nothing is locked and nothing is lost (edge case).
- **Alternatives rejected**:
  - A Celery task: the person must see a refusal and keep their text, and there's no queue UI.
  - Storing answers as `eo_step_runs` with `step_id NULL`: every Phase 1 query that counts a campaign's sends (limits, priority, `send_rounds`, attention) would have to learn to skip them.

## R5. Forwarding (FR-014)

- **Decision**: `POST /inbox/conversations/{id}/forward {source, to, note}`. `source` names one message: a received event, a sent step run, or an inbox message.
  - It sends a **new** plain-text email from the conversation's mailbox:
    - Subject: `Fwd: <subject>`.
    - Body: the note, then `---------- Forwarded message ----------` with From, Date, Subject and To lines, then the full text. For older events, the snippet.
  - It is stored in `eo_inbox_messages` (`kind='forward'`, `note`, `to_email`, source reference) and counted in sender usage.
  - Forwarding to an address on the do-not-contact list is allowed; the response and thread note say so. One address per forward, validated with `email.utils.parseaddr` plus the `@domain` shape.
- **Rationale**: re-sending the raw message would break DKIM and leak headers. A new email works with any provider (Assumptions).

## R6. Unsubscribe from the inbox (FR-015) and remove from blacklist (FR-016)

- **Unsubscribe** (`POST …/unsubscribe`, Sales and above):
  - `ExclusionRepo.add_unsubscribe(lead.email, "master_inbox", lead.id, sequence_id)`.
  - Then stop **every** active or paused enrollment of the lead in the workspace with `stop_reason='unsubscribed'`. The do-not-contact list blocks them anyway (Phase 1), and stopping makes it visible.
  - Then set the tag to `unsubscribe` with `tag_source='person'`.
  - **Migration 0048 widens `eo_exclusions.source`** to allow `master_inbox`. On the Lists page, `REASON_LABEL` and the source label get "Master Inbox".
- **Remove from blacklist** (`DELETE …/blacklist`, `require_manager`):
  - Deletes the `eo_exclusions` rows with `key_type='email'` for the lead's address.
  - Domain entries and the bounce list are left alone. They are managed on the Lists page, and removing a domain from one conversation would be a surprise.
  - The lead's stopped enrollments stay stopped.
  - The action is hidden for Sales and refused by the server.

## R7. Who may do what (FR-017)

- **Read** endpoints use `get_current_user` and `require_workspace_id`: Sales, Management and admins.
- **Prospectors stay as today**: `limit_prospectors` already refuses every sending-dashboard route for them, and that's unchanged (FR-018). "Everyone in the workspace" therefore means everyone who can open the sending dashboard.
- **Writes** (answer, forward, tag, read/unread, archive, unsubscribe) use a new `require_seller` (role `sales`, `management` or `admin`) in `dependencies.py`, next to `require_manager`.
- **Remove from blacklist** uses `require_manager`.
- Workspace isolation comes from every query filtering on `eo_conversations.workspace_id = :workspace`. A conversation id from another workspace returns 404 (FR-003).

## R8. Warm-up in the All view

- **Decision**: warm-up mail never becomes a conversation and never gets a tag. That is still enforced by `classify` returning None, unchanged.
  - The All view adds a separate, read-only **"Warm-up" section** listing Coldbrew's own warm-up messages from `eo_warmup_messages`: from/to mailbox, subject, sent time, landed in. It covers the workspace's mailboxes, newest 50.
  - Warm-up-style mail from outside tools that reaches a sending mailbox is recognised and skipped as today, so it appears nowhere.
- **Rationale**: the warmer already records its own traffic, so nothing new has to be stored. This is how "only All shows it, in a separate warm-up section" is met.

## R9. List query, search, paging

- **Decision**: one SQL query over `eo_conversations` joined to `eo_enrollments`, `eo_leads`, `eo_sequences` and `eo_sender_accounts`. A `LATERAL` subquery picks the latest message for subject and snippet, and correlated counts give the message count.
  - **Search** is `ILIKE` over the lead's name, company, email, and the text of the conversation's received and inbox messages (`EXISTS`).
  - **Paging** is `limit` (default 50, max 100) and `offset`, newest `last_message_at` first.
  - Index: `(workspace_id, last_message_at DESC)`.
  - The response also carries `counts.smart` and `counts.unread` for the nav badge.
- **Budget**: p95 under 300 ms for 10,000 conversations per workspace on the harness database. Measured in the tasks; trigram indexes are added only if search misses this.
- **Alternatives rejected**: full-text search (`tsvector`). It's not needed at this size and adds a migration-maintained column.

## R10. Harness additions (FR-019)

- **Fixtures** (`e2e/harness/fixtures.py`):
  - `reply_from(...)` gains `text=`, `html_only=`, `attachment=` and `refers_to=`.
  - New `interested_reply`, `not_interested_reply` and `long_reply` (over 100 kB) builders.
  - A forward target address `colleague@forward.test`.
- **Ticks**: `_read` passes the stand-in tagger (R3).
- **Backend suites**: `e2e/backend/test_inbox_*.py`, one per user story, against GreenMail.
  - Answers and forwards are checked in the receiving mailbox: From, In-Reply-To, References, Subject and signature.
- **Browser suite**: `e2e/browser/tests/inbox.spec.ts`. It covers the list, the views, opening a thread, sending an answer, changing a tag, archiving, and the manager-only action.
- **Suite time**: the backend suite already takes about 9–10 min. The new suites reuse `fresh` and run in the same worker. Splitting across workers stays a separate improvement (Phase 1 PHR).

## R11. Frontend shape

- **Decision**: a new page, `app/config/inbox/page.tsx`. It uses the split-pane inbox pattern: the list on the left; the thread on the right, or full screen on phones. The selected conversation is in the URL (`?c=<id>`).
- **Components** live in `components/config/inbox/`:
  - `inbox-list.tsx`: views, filters, search
  - `inbox-thread.tsx`: header, messages, quoted text collapsed
  - `answer-box.tsx`: keeps a draft per conversation in `sessionStorage`, so a refused answer keeps its text
  - `tag-menu.tsx`
  - `forward-dialog.tsx`
- **API calls**: `lib/config-api.ts` gains `fetchConversations`, `fetchConversation`, `answer`, `forward`, `setTag`, `setRead`, `setArchived`, `unsubscribe` and `removeFromBlacklist`.
- **Nav**: `components/config/shell.tsx` NAV gets `{ href: "/inbox", label: "Master Inbox", icon: Inbox }` after Activity, with the Smart count as a badge, as Campaigns shows its attention count.
- Next.js stays 16.4.3, with no new packages.

## Decisions made while building

- **R12. When an answer is filed.** An answer, a forward and an archive are stamped "now, but never before the
  conversation's latest message" (`services/inbox._after`). A lead's mail server clock can run ahead of ours, and a
  reply is filed under its own Date header; without this, an answer could sort above the message it answers and leave
  the conversation in Smart. (The harness found it: its test clock runs ahead of the API's real clock.)
- **R13. The list query.** The page's ids and the total come from one pass over the matches (`count(*) over ()`);
  each row's latest message and message count are then computed for those ids only. Computing them for every match
  first made Smart take 670 ms at 10,000 conversations.
- **R14. Searching message text.** The answers' text is matched once per workspace (`c.enrollment_id IN (…)`) rather
  than with an `EXISTS` per conversation. On its own that change made no measurable difference; the total and the
  page in one pass (R13) is what brought search under budget. No trigram index needed.
- **Prospectors.** The sending dashboard already refuses them (`limit_prospectors`); the harness now has a Prospector
  sign-in and checks every `/inbox/*` route answers 403.
- **Usage page.** It shows any action name it doesn't know as-is (`components/usage/usage-view.tsx` `actionOf`), so
  "Tag replies" appears with no change outside the sending dashboard (T038).

## Measured

- **Speed** (T045, `e2e\harness\perf_inbox.py`, 10,000 conversations, 50 calls each through the API, harness on a
  Windows laptop, fresh table statistics):

  | Call | p50 | p95 | Budget |
  |---|---|---|---|
  | List, Smart | 68 ms | 85 ms | 300 ms |
  | List, search "Number 4242" | 141 ms | 195 ms | 300 ms |
  | List, tag filter | 51 ms | 61 ms | 300 ms |
  | Thread, 200 messages | 95 ms | 114 ms | 500 ms |

  Before R13: Smart p95 672 ms, search p95 432 ms.
- **Tests** (T046, T047): see the implementation PHR for the three full harness runs. Backend unit suite: 874 passed,
  1 failed (`test_background.py::test_the_worker_runs_the_endpoint_as_its_starter_and_past_the_guards`: 503
  "APOLLO_API_KEY is not set" from the local `.env`, unrelated to this feature). Frontend: 23/23 node tests, `tsc` and
  `eslint` clean.
- **Full harness, three runs in a row** (T046, 2026-11-27): backend 134/134 and browser 22/22 every time (Phase 0 + 1 +
  2). Backend 20m10s, 22m38s, 16m26s; browser about 4m45s. The backend suite has grown from about 10 minutes (Phase 1)
  to 16–23 minutes: running it on two workers remains the next improvement.
