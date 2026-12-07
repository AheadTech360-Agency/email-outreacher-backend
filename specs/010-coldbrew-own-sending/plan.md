# Implementation Plan: Coldbrew's Flow on Its Own Sending (Phase 9)

**Branch**: `010-coldbrew-own-sending` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

## Summary

The main app's flow is wired to the sending dashboard (own sending) instead of CheapSequencer:

1. **Queue** (`outreach.queue`, `POST /sending/queue`): keep the existing checks (sender settings, approved step 1, queued before, risky, do-not-contact, ICP). Each ICP group is enrolled with `own_sending.enroll` into the ICP's campaign (made if missing). Per-lead outcomes are returned, and the campaign is activated when it's a draft and has a connected mailbox. There are no CheapSequencer calls.
2. **ICP → campaign** (`routers/icps.create_icp`/`update_icp`, `smart_lists` ICP creation): `own_sending.sync_icp_campaign` makes or renames the ICP's campaign at once, or pauses it when the ICP is disabled.
   - Steps are 4, the first email and three follow-ups: waits 0, 2, 3, 4 (`ICP_CAMPAIGN_STEPS`; changed from 5 on 2026-12-03, user decision).
   - Old unchanged 3-step ICP campaigns get step 4 appended; unchanged 5-step ones lose step 5 unless an email went out on it (`ensure_icp_campaigns`).
3. **Write a day ahead** (`own_sending.write_ahead`): each tick, before `send_due`, every active enrollment whose next step is a `{{followUp}}` step due within the workspace's `followup_lead_hours` (Settings, default 24) and has no stored follow-up gets one written with `coldbrew_writer` (stand-in in the harness), and stored. `send_due` already prefers the stored text (`_follow_up` → `stored_follow_up`).
4. **Three bounces in a row** (migration `0055`: `eo_sequences.bounce_streak smallint default 0`, `pause_reason text`):
   - A bounce (at send in `_bounced_at_send`, or a notice in `read_inboxes`) adds 1 to the campaign's streak. A sent email resets it to 0.
   - At 3, the campaign is paused with `pause_reason = "3 bounces in a row"`, and `attention.py` lists it.
   - Starting the campaign again (`PATCH …/status active`) clears both.
5. **Mirror into Coldbrew** (`services/mirror.py`, new):
   - **On enrollment**: the first email gets `sequencer_campaign_id = "own:<campaign id>"` and `sequence_status = "queued"`, so the Outbox (`SendingRepo.outbox`) and `lead_state` include it.
   - **On each sent step**: `sequence_sent_count`, `sequence_status = "sending"`, `last_sent_at`; the stored follow-up `Email` is marked `sent` with `sent_at`; a `SendEvent` "sent" with provider `coldbrew`.
   - **On a stop** (reply, bounce, unsubscribe): `sequence_stop_reason`, and a `SendEvent` of that type.
   - **On completion**: `sequence_status = "completed"`.
6. **CheapSequencer off**: remove the `follow-ups` beat entry (the CheapSequencer check). Queue and ICP saving no longer call CheapSequencer. Copy points at Coldbrew Sending, and the Replies page links to the Master Inbox.

## Technical Context

Python 3.14, FastAPI, SQLAlchemy async, Alembic (migration `0055_eo_bounce_streak`), Celery beat; Next.js 16.4.3 (copy only). Tests: e2e harness (GreenMail, SMTP gate for bounces, stand-in writer), backend unit, frontend checks. No new packages.

## Constitution Check

All pass:
- Python stack.
- No new packages.
- Tracking off.
- Tests first.
- No paid calls in the harness (stand-in writer).
- Smallest diff: CheapSequencer code is kept, not deleted.
- Pushes only to a new branch with the user's OK.

**Approved exception**: the main app's queue, ICP routes, Outbox and Replies change (user request, 2026-12-02).

## Structure

```text
email-outreacher-backend-master/
├── migrations/versions/0055_eo_bounce_streak.py      # new
├── models.py                                         # Sequence.bounce_streak, pause_reason
├── services/own_sending.py                           # 5 ICP steps, sync_icp_campaign, enroll results + mirror, activate_if_ready, write_ahead, bounce streak
├── services/mirror.py                                # new: enrolled/sent/stopped/finished → Email + SendEvent
├── services/subsequences.py                          # sent resets the streak (campaign email)
├── services/outreach.py                              # queue → own sending
├── services/attention.py                             # "3 bounces in a row"
├── routers/sending.py                                # queue no longer needs CheapSequencer
├── routers/icps.py, routers/smart_lists.py           # own campaign on ICP save
├── routers/campaigns.py                              # resume clears the streak
├── routers/emails.py                                 # copy
├── jobs.py, celery_app.py                            # write_ahead in own_send; CheapSequencer check off
└── tests (unit): test_icp_steps.py
email-outreacher-master/  app/replies (Master Inbox link), components/review/drafts-view.tsx (copy)
e2e/  harness/ticks.py (write_ahead in tick send), backend/test_coldbrew_queue.py, test_write_ahead.py, test_bounce_streak.py, test_mirror.py, test_migration_0055.py
```

## Implementation notes (2026-12-02)

What changed from the plan while building, and why:

- **Queue checks**: the sender company and website check stays on CheapSequencer's old `outreach.queue` only. Own sending signs emails with the mailbox's persona, so `outreach.queue_own` doesn't need them.
- **CheapSequencer queue kept**: `outreach.queue` is kept for reference, and the route calls `queue_own`. `SendingRepo.in_sequence` skips `own:` emails, so the old follow-up check never asks CheapSequencer about them.
- **ICP hooks**: these live on `IcpCampaignRepo` (`own_sync`, `own_archive`), so unit tests fake them with the rest of that repo.
  - An archived ICP pauses its campaign instead of refusing while leads are mid-sequence.
  - A restored ICP brings its campaign back as a draft.
  - A deleted ICP archives its campaign.
- **No mailbox**: the lead is skipped with "No connected mailbox to send from" and is not claimed, so it can be queued later. The campaign stays a draft.
- **Harness**:
  - The queue runs as a background job, so the harness runs it with `background.run_job` in the test process, as the worker would.
  - The harness gained `LEAD_INTEL_ICP_CREATED_BY` (a fictional id) and the `icps` table's `id`, `created_at` and `updated_at` defaults, which Lead Intel's real table already has.
- **Tests first**: the backend changes were written before their harness tests this time. Each test was then run against them.

## Changes after the full run (2026-12-03, user decisions)

- **Three follow-ups by default**: ICP campaigns have 4 emails (waits 0, 2, 3, 4); a new campaign made in Sending starts with the same 4. The Outbox shows as many steps as the lead's campaign has (`SendingRepo.own_campaign_emails`); CheapSequencer rows keep 5.
- **No warm-up ramp**: `warmup.target_today` is the mailbox's own daily target from day one. The workspace start-per-day and ramp settings stay in the database, unused, and leave the Settings page.
- **CheapSequencer check**: stays off. CheapSequencer is closed, so the check would only call a closed service.

## Speed and bulk approve (2026-12-07, user request)

- **Approve all, and the ticked ones**: `POST /emails/approve` approves many first emails in one request (`EmailRepo.approve_many`). Only drafts and edited drafts change; approved, skipped, queued and sent ones stay as they are. Review has a checkbox per draft, "Approve N selected" and "Approve all N" (every draft under the current search and filters, on every page). Quick Start's button is now "Approve all", risky (catch-all) addresses included, since Queue still asks before sending to them.
- **Queue runs in the request**: own sending's queue is database work only, so `/sending/queue` may be called directly (`background.ALSO_INLINE`) and the pages do. It no longer waits for a free worker behind the scheduler, warmer and inbox reader. Starting it as a job still works.
- **Fewer round trips when queueing**: `own_sending.enroll` claims every address in one statement, picks mailboxes in memory (same rule: most room for its daily limit) and records the "queued" events in one statement, instead of several round trips per lead.
- **No ping on every request**: the engine checks a pooled connection only if it sat idle for 30 seconds (`database.ping_when_idle`), not on every checkout (`pool_pre_ping`). Measured from the dev machine: 1,340ms to 750ms per short session.
- **Not changed in code**: the API's distance from the database. The database is in Seoul and the Vercel functions run in iad1 (Washington); each query crosses the Pacific. Moving the Railway services and the Vercel function region near Seoul is the user's call.
