# Implementation Plan: Sequence Variety and Follow-up Branches (Phase 3)

**Branch**: `004-sequence-variants` | **Date**: 2026-11-27 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/004-sequence-variants/spec.md`

## Summary

Coldbrew's own email campaigns gain three things:

1. **Spintax**: `{a|b}` picks one option per email.
2. **A/B variants**: up to 5 per step, split equally or by percent, sticky per lead, and pausable while the campaign runs.
3. **Subsequences**: short follow-up branches started by a tag, by finishing without a reply, or by a phrase in a reply. They send in the same thread from the same mailbox.

Technical approach:

- **Spintax**: a pure `services/spintax.py` that skips `{{variables}}`. A group needs a `|`, so existing text never changes. Picks happen before variables are filled.
- **Variants**: stored in `eo_step_variants`. A step without rows is today's step, and variant A is mirrored into the step's own text. The split is deterministic (deficit-based), and the variant is recorded on every step run, which also keeps it sticky.
- **Subsequences**: three tables. Their sends are recorded as `eo_step_runs` rows with the subsequence columns set, so the Master Inbox, Activity, reply matching and usage need no new reading code.
- **Scheduling**: `send_subsequences` runs in the same tick as `send_due`.
- **Triggers**:
  - tag: hooked where Phase 2 sets tags, with option C: AI tags count only when the subsequence opts in;
  - phrase: hooked into the inbox reader;
  - no reply: evaluated in the send tick.
- **One migration**: `0049_eo_sequence_variants`.

## Technical Context

**Language/Version**: Python 3.14 (backend, harness); TypeScript with Next.js 16.4.3 and React 19.3 (dashboard; versions unchanged)

**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async + asyncpg, Alembic 1.20, smtplib/imaplib, shadcn/Radix; no new packages

**Storage**: Supabase Postgres; migration `0049_eo_sequence_variants` (new `eo_step_variants`, `eo_subsequences`, `eo_subsequence_steps`, `eo_subsequence_runs`; `split` on `eo_sequence_steps`; variant and subsequence columns on `eo_step_runs`; no backfill)

**Testing**: E2E harness (`e2e/`: GreenMail + local Supabase + stand-in AI; pytest 9.1.1 + httpx, `@playwright/test`), backend unit suite (spintax, split), frontend node/tsc/eslint

**Target Platform**: Linux server (API + Celery worker/beat) and the web dashboard; local development on Windows

**Project Type**: web application (existing backend and frontend folders)

**Performance Goals**: a send pass with subsequences adds under 200 ms at 1,000 active runs; spintax check under 50 ms for 20 kB of text

**Constraints**: existing campaigns send byte-identical emails; a subsequence never uses another mailbox; at most one email per mailbox per gap across campaign steps and subsequences; no tracking; no paid calls in the harness

**Scale/Scope**:
- Backend: one migration, two new services (`spintax`, `subsequences`), one new router file (`subsequences`), and changes to `send_due`, `read_inboxes`, `inbox` (tag hooks and labels), `campaigns` (variants, lock, preview, stats) and `jobs.own_send`.
- Dashboard: variant editing in the campaign editor, a spintax check, and a Subsequences tab.
- Harness: 40 extra mailboxes and about 5 backend suites plus 1 browser suite.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

The constitution file is still the template. The gates come from `CLAUDE.md` and the user's standing decisions (memory: sending-dashboard scope).

| # | Gate | Before | After design |
|---|---|---|---|
| G1 | Python stack only; no Rust | PASS | PASS |
| G2 | Next.js stays 16.4.3; no upgrades or new packages | PASS | PASS |
| G3 | Only the sending dashboard changes; CheapSequencer and the rest of Coldbrew untouched | PASS | PASS: own-sending modules, the `/config` pages and the harness only; social campaigns refuse the new fields |
| G4 | Open/click tracking off | PASS | PASS: subsequence emails are plain text like every other |
| G5 | No OAuth | PASS | PASS |
| G6 | Tests first in the harness, real mail server, no paid calls | PASS | PASS: stand-in AI for `aiTags`; GreenMail checks threading and From |
| G7 | No secrets in code, logs or responses | PASS | PASS |
| G8 | Smallest viable diff | PASS | PASS: plain steps keep using their own text; sends reuse `eo_step_runs`; no assignment table |
| G9 | Nothing pushed to GitHub; no commits unless asked | PASS | PASS |
| G10 | No invented contracts | PASS | PASS: `contracts/api.md` from FR-001…FR-023 |

There are no violations.

## Project Structure

### Documentation (this feature)

```text
specs/004-sequence-variants/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md            # /sp.tasks
```

### Source Code (repository root)

```text
email-outreacher-backend-master/
├── migrations/versions/0049_eo_sequence_variants.py     # new
├── models.py                    # StepVariant, Subsequence, SubsequenceStep, SubsequenceRun; SequenceStep.split; StepRun columns
├── services/spintax.py          # new: parse / spin / versions
├── services/subsequences.py     # new: on_tag, on_reply (phrase), due runs, send_subsequences
├── services/own_sending.py      # send_due: variant pick + spintax; read_inboxes: phrase trigger; stop checks shared
├── services/inbox.py            # tag hooks (record_event, tag_replies, set_tag); variant/subsequence labels in the thread
├── routers/campaigns.py         # variants in StepIn/CampaignOut, lock, PATCH variant pause, POST /campaigns/spintax, preview spins, stats
├── routers/subsequences.py      # new: /campaigns/{id}/subsequences CRUD + status
├── jobs.py                      # own_send also runs send_subsequences
├── main.py                      # include the subsequences router
└── tests/test_spintax.py, tests/test_variant_split.py   # new unit tests

email-outreacher-master/
├── components/config/campaign-editor.tsx     # variants per step (tabs A–E, split, pause), spintax hint and check
├── components/config/step-variants.tsx       # new
├── components/config/spintax-check.tsx       # new: valid / versions / sample under a text field
├── components/config/subsequences.tsx        # new: list + editor dialog
├── app/config/campaigns/[id]/page.tsx        # Subsequences tab
├── components/config/activity-feed.tsx       # variant and subsequence labels
├── components/config/inbox/inbox-thread.tsx  # labels
└── lib/config-api.ts                         # types and calls

e2e/
├── harness/fixtures.py, seed.py           # MANY mailboxes and an on-demand bulk-leads helper
├── harness/ticks.py                       # _send also runs send_subsequences
├── backend/test_spintax.py, test_variants.py, test_subsequence_triggers.py, test_subsequence_sending.py,
│   test_plain_campaign_unchanged.py, test_migration_0049.py           # new
└── browser/tests/sequence-variety.spec.ts # new
```

**Structure Decision**: the existing two-folder web app, with the same placement as Phases 1–2. Pure logic lives in services with unit tests, the engine wiring goes in `own_sending`, there is one router per resource, and dashboard components sit in `components/config`.

## Key flows

1. **A campaign step** (`send_due`):
   1. Find the variant: the lead's earlier run of this step, or the deficit pick among active variants.
   2. Take the template (subject and body).
   3. `spin(rng)`, then `render(values)`.
   4. Thread as today.
   5. Record the `StepRun` with `variant_id` and `variant`.
2. **A trigger**: a tag set (person or AI), a phrase in a new reply, or the campaign finishing without a reply. Each inserts an `eo_subsequence_runs` row, once per lead.
3. **A subsequence email** (`send_subsequences`, same tick):
   1. Pick the due runs.
   2. Wait if paused, if the mailbox is full or in its gap, or if outside the window.
   3. Stop on a list, a removed mailbox, or a reply, unsubscribe or bounce after the start.
   4. Otherwise send `Re:` in the thread from the enrollment's mailbox and record it as a `StepRun` with the subsequence columns set.

## Risks

- **A literal `{a|b}` in an existing step would start spinning.** It is very unlikely in sales copy. The migration checks it: it counts steps whose text already contains a `{…|…}` group and logs them, and it changes nothing.
- **Two senders, one mailbox.** `send_due` and `send_subsequences` share the mailbox gap check, so a mailbox still sends at most once per gap. The harness tests this.
- **A trigger storm** (many AI tags at once): runs are only inserted, and sending stays bound by mailbox limits and gaps.

## Complexity Tracking

No Constitution Check violations.
