# Implementation Plan: Master Inbox and Reply Tags (Phase 2)

**Branch**: `003-master-inbox` | **Date**: 2026-11-26 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/003-master-inbox/spec.md`

## Summary

The sending dashboard gets a **Master Inbox**: one conversation per lead and campaign, with Smart, Non-warmup and All views, filters, search, and a full-text thread view. From the thread, people can:

- answer from the same mailbox, in the same email thread, with the signature
- forward a message
- mark read or unread, archive and unarchive
- unsubscribe the lead
- (managers only) remove the lead from the blacklist

Each reply is tagged Interested, Not interested, Neutral, Unsubscribe or Out of office. The AI (Claude Haiku) picks among the first three, falls back to Neutral, and never replaces a tag a person set.

Technical approach:

- **Inbox reader**: it now keeps each answer's full text on `eo_inbound_events`.
- **`eo_conversations`**: a new table, one row per enrollment, holding the tag, read, archived and handled state.
- **`eo_inbox_messages`**: a new table for answers and forwards. Kept outside `eo_step_runs`, so Phase 1's campaign counting is untouched.
- **AI tagger**: injectable, runs after the tick has recorded every mailbox, and logs to the Usage ledger. A stand-in replaces it in the harness.
- **Answers**: sent synchronously in the request through the enrollment's mailbox SMTP.
- **Migration**: one, `0048_eo_master_inbox`.
- **Dashboard**: a new page, `/config/inbox`.

## Technical Context

**Language/Version**: Python 3.14 (backend, harness); TypeScript with Next.js 16.4.3 and React 19.3 (dashboard; versions unchanged)

**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async + asyncpg, Alembic 1.20, smtplib/imaplib, and the `anthropic` SDK (already used by scoring). On the dashboard, the existing shadcn/Radix and lucide icons. **No new packages.**

**Storage**: Supabase Postgres. Migration `0048_eo_master_inbox`:

- new columns on `eo_inbound_events`
- new tables `eo_conversations` and `eo_inbox_messages`
- the `eo_exclusions.source` check widened with `master_inbox`
- a backfill of conversations, with no AI

**Testing**: the E2E harness (`e2e/`), which is GreenMail plus local Supabase plus the stand-in AI. It runs pytest 9.1.1 + httpx (backend) and `@playwright/test` (browser). The backend unit suite and the frontend node/tsc/eslint checks also run.

**Target Platform**: Linux server (API + Celery worker/beat) and the web dashboard; local development on Windows.

**Project Type**: web application (existing backend and frontend folders)

**Performance Goals**:

- The inbox list stays under 300 ms p95 at 10,000 conversations per workspace.
- A thread of up to 200 messages loads in under 500 ms.
- An answer is sent in under 10 s, bounded by the mailbox's SMTP timeout.

**Constraints**:

- Full text is capped at 100 kB per message.
- AI tagging never delays recording: at most 100 taggings per tick, a 20 s timeout, and Neutral on any failure.
- An answer only ever goes out from the enrollment's mailbox.
- No open or click tracking.
- No paid service is called in the harness.

**Scale/Scope**:

- Backend: one migration, two new services (`reply_tagger`, `inbox`) and one new router (`inbox`). Small changes to `own_sending.read_inboxes` and `_match`, `own_mail` (`full_text`, `Outgoing.references`), `models`, `crud` and `dependencies`.
- Dashboard: one page, 5 components, and API helpers.
- Harness: new fixtures, the stand-in tagger, about 5 backend suites and 1 browser suite.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*

`.specify/memory/constitution.md` is still the unfilled template. The gates therefore come from `CLAUDE.md`'s default policies and the user's standing decisions (memory: sending-dashboard scope).

| # | Gate | Before research | After design |
|---|---|---|---|
| G1 | Python stack only; no Rust service | PASS | PASS: FastAPI + Celery task already present (`own_read`) |
| G2 | Next.js stays 16.4.3; no upgrades | PASS | PASS: no package changes |
| G3 | Only the sending dashboard changes; Coldbrew's CheapSequencer Replies page and integration untouched | PASS | PASS: all changes are in own-sending modules, the `/config` pages and the harness. The only shared touch is `dependencies.require_seller`, a new guard that changes nothing existing. |
| G4 | Open/click tracking off | PASS | PASS: no pixels or link rewriting; answers carry no tracking |
| G5 | No OAuth | PASS | PASS: SMTP/IMAP with the existing Vault passwords |
| G6 | Tests first in the harness, real mail server, no paid calls | PASS | PASS: stand-in tagger; GreenMail checks of From, In-Reply-To, References and signature |
| G7 | No secrets in code, logs or responses; `.env` never read by the harness | PASS | PASS: passwords stay in Vault; the AI key is read from settings only |
| G8 | Smallest viable diff; no unrelated refactors | PASS | PASS: `classify` is unchanged; new optional `Outgoing.references` and an injectable `tag`, both defaulting to today's behaviour |
| G9 | Nothing pushed to GitHub; no commits unless asked | PASS | PASS |
| G10 | Do not invent contracts | PASS | PASS: every endpoint and email rule is in `contracts/` and comes from FR-001…FR-019 |

No violations, so Complexity Tracking stays empty.

## Project Structure

### Documentation (this feature)

```text
specs/003-master-inbox/
├── spec.md
├── plan.md                 # this file
├── research.md             # R1–R11 decisions
├── data-model.md           # 0048: columns, eo_conversations, eo_inbox_messages, state changes
├── quickstart.md
├── contracts/
│   ├── api.md              # /inbox/* endpoints
│   └── email-answer-forward.md
├── checklists/requirements.md
└── tasks.md                # /sp.tasks (not created here)
```

### Source Code (repository root)

```text
email-outreacher-backend-master/
├── migrations/versions/0048_eo_master_inbox.py      # new
├── models.py                  # InboundEvent body/quoted/has_attachments/truncated; Conversation; InboxMessage; EXCLUSION_SOURCES
├── crud.py                    # REASON/SOURCE label "Master Inbox"; ExclusionRepo.remove_email(address)
├── dependencies.py            # require_seller (new guard)
├── services/
│   ├── own_mail.py            # full_text(msg) (new), Outgoing.references (new, optional)
│   ├── own_sending.py         # read_inboxes: store full text, upsert conversation, tag=…; _match: eo_inbox_messages
│   ├── reply_tagger.py        # new: ReplyTagger, TagResult, record usage
│   └── inbox.py               # new: list/thread queries, answer, forward, unsubscribe, remove-from-blacklist
├── routers/inbox.py           # new: /inbox/* (contracts/api.md)
├── main.py                    # include inbox router on the protected router
└── tests/test_reply_tagger.py, tests/test_own_mail_full_text.py   # new unit tests

email-outreacher-master/
├── app/config/inbox/page.tsx                         # new
├── components/config/inbox/{inbox-list,inbox-thread,answer-box,tag-menu,forward-dialog}.tsx   # new
├── components/config/shell.tsx                       # NAV: Master Inbox + Smart badge
├── components/config/lists.tsx                       # source label "Master Inbox"
└── lib/config-api.ts                                 # inbox types + calls

e2e/
├── harness/fixtures.py        # reply_from(text, html_only, attachment, refers_to), interested/not_interested/long replies
├── harness/ticks.py           # _read passes stand_in_tagger
├── backend/test_inbox_list.py, test_inbox_thread.py, test_inbox_answer.py,
│   test_inbox_tags.py, test_inbox_housekeeping.py, test_migration_0048.py   # new
└── browser/tests/inbox.spec.ts                       # new
```

**Structure Decision**: this is the existing two-folder web app; Phase 2 adds files beside the Phase 1 ones.

- Backend: the logic goes in `services/inbox.py` and `services/reply_tagger.py`, and the HTTP layer in `routers/inbox.py`, following the `services/attention.py` + `routers/campaigns.py` pattern.
- Dashboard: the page goes under `app/config/inbox`, with its components in a `components/config/inbox/` folder because there are five of them.
- Harness: the suites follow the Phase 1 naming.

## Key flows

1. **Reader tick** (`read_inboxes`): for each message it runs `classify` (unchanged), then `_match` (now also checks inbox answers), then `full_text`.
   - It inserts the event with `body`, `quoted` and the flags, and commits; the stop trigger runs as today.
   - It upserts the conversation (unread, unarchive, times, auto tag Neutral/OOO/Unsubscribe unless a person set one).
   - Then it runs the existing bounce, unsubscribe and `stop_company` handling and the alert.
   - After all mailboxes, it tags the new replies: the `tag` callable, a guarded update, and a `ProviderCallRepo.record` with action "Tag replies".
2. **Answer** (`POST /inbox/conversations/{id}/answer`):
   - Run the guards (role, workspace), then the mailbox checks (exists, can send), then the list checks (`address_keys` against exclusions and bounces).
   - Build the message with `build_message`, using `reply_subject`, `In-Reply-To` and `References` per the email contract.
   - Send with `smtp_send` in a thread, then insert into `eo_inbox_messages`, upsert `eo_sender_usage` by +1, and set `handled_at`/`read_at`. It returns 201.
3. **Inbox list**: one SQL query with `LATERAL` latest message and counts, the view predicates from data-model.md, `ILIKE` search, and limit/offset.

## Risks

- **AI cost or latency surprises**: bounded by the cap per tick, the 20 s timeout, the cheaper model and no AI on backfill. Every call appears on Usage.
- **Threading differs across mail apps**: In-Reply-To and References are both set per RFC 5322, and GreenMail checks assert them. Gmail also needs the same subject, which `reply_subject` keeps.
- **Harness time grows**: about 5 new suites on top of roughly 9–10 min. They reuse the `fresh` fixture, and parallelising stays a follow-up.

## Complexity Tracking

No Constitution Check violations.
