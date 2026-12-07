---
description: "Task list for Coldbrew's Flow on Its Own Sending (Phase 9)"
---

# Tasks: Coldbrew's Flow on Its Own Sending (Phase 9)

Tests first (each seen failing), short runs, no commits or pushes without the user's OK. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`.

## Foundational
- [X] T001 `e2e/backend/test_migration_0055.py`: the columns exist, defaults 0 and null, both ways keep data. See it fail.
- [X] T002 `BE/migrations/versions/0055_eo_bounce_streak.py` and `Sequence.bounce_streak`, `pause_reason`. T001 passes.
- [X] T003 `BE/services/mirror.py` (enrolled, sent, stopped, finished).

## US2: ICP campaign at once (P1)
- [X] T004 `e2e/backend/test_coldbrew_queue.py::test_an_icp_gets_its_campaign_at_once`:
  - creating an ICP (API) makes a campaign with 5 steps, waits 0, 2, 3, 4, 6;
  - disabling it pauses the campaign;
  - an older 3-step campaign gets steps 4 and 5.

  See it fail.
- [X] T005 `ICP_CAMPAIGN_STEPS` (4 since 2026-12-03; was 5), `sync_icp_campaign`, the upgrade in `ensure_icp_campaigns`; hooks in `routers/icps.py` and `routers/smart_lists.py`.

## US1: Queue → own sending (P1)
- [X] T006 `test_coldbrew_queue.py`, then see it fail:
  - queueing 3 approved emails gives 3 queued, enrolled in the ICP's campaign, active, with the first email's mirror fields set;
  - refusals (do-not-contact, queued before, bounced) come back per email with their reason;
  - with no mailbox, the campaign stays a draft, with a note;
  - the send pass delivers the exact approved text.
- [X] T007 `enroll` per-lead results plus the mirror on enroll; `activate_if_ready`; `outreach.queue` on own sending; `routers/sending.queue` without CheapSequencer.

## US3: Write a day ahead (P1)
- [X] T008 `e2e/backend/test_write_ahead.py`, then see it fail:
  - due in 30 h: not written; at 20 h: written once and stored;
  - sent text equals the stored text;
  - a replied lead is never written;
  - the lead time comes from Settings.
- [X] T009 `own_sending.write_ahead`, wired into `jobs.own_send` and `harness/ticks._send`.

## US4: Three bounces in a row (P2)
- [X] T010 `e2e/backend/test_bounce_streak.py`, then see it fail:
  - bounce, bounce, sent, bounce, bounce keeps the campaign active; a third bounce in a row pauses it, with the reason and an attention item;
  - each address is on the bounce list;
  - resuming clears the streak.
- [X] T011 The streak in `_bounced_at_send`, `read_inboxes` (bounce) and the sent paths (`send_due`, `subsequences`); `attention.py`; `routers/campaigns.set_status` clears it.

## US5: Mirror (P2)
- [X] T012 `e2e/backend/test_mirror.py`, then see it fail:
  - 3 queued leads: lead1 replies, lead2 bounces, lead3 gets all 5;
  - the Email rows, `/sending/outbox` states, `sequence_sent_count`, the follow-ups' `sent`, and the SendEvents all match.
- [X] T013 Mirror calls in `send_due` (sent, finished), `read_inboxes` (reply, bounce, unsubscribe, auto-reply no stop), `_bounced_at_send`, the unsubscribe link, and `inbox.unsubscribe`.

## CheapSequencer off and copy
- [X] T014 Remove the `follow-ups` beat entry. Copy in `routers/emails.py` and FE `drafts-view.tsx`; FE Replies links to the Master Inbox.

## Polish
- [X] T015 Unit tests, FE checks, `test_prospector` and route guards; update the CheapSequencer queue tests that assumed the old path.
- [X] T016 Affected harness files, then one full run.
- [X] T016a Three follow-ups by default, no warm-up ramp (user decisions 2026-12-03); affected tests updated.
- [X] T017 Research notes, PHR, report; push a branch (with the user's OK) and the production steps (migration 0055).
