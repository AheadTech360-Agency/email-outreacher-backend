# Quickstart: Mailbox Panel (Phase 5)

Everything runs locally on the harness (GreenMail, local Supabase, the stand-in AI). No paid calls are made.

## 1. Start

```bat
e2e\harness.cmd up
e2e\harness.cmd reset
```

## 2. Try it by hand

1. Sign in at `http://localhost:3100/config/login` as `manager@coldbrew.test`.
2. Add two sending mailboxes. Make a campaign with `lead1`–`lead4` and start it.
3. Run `e2e\harness.cmd tick send --due` and `tick send --advance 16m` in turn until the emails have gone. Answer with
   `lead-says lead1 interested`, then run `e2e\harness.cmd align-days`.
4. Open **Sending accounts**:
   - The capacity summary above the list shows connected mailboxes, sent today of the total limit, and the room left.
   - Click a mailbox, or Tab to it and press Enter. The panel shows capacity, activity with a 30-day chart, outcomes,
     failed sends and the campaigns using it.
5. Add a mailbox on the SMTP gate's port (3466) and a campaign from it to `slow@later.test`, which the gate refuses for
   now. Run `tick send --due` three times: its panel shows the 3 failed attempts and the error, without hovering (the
   engine then stops the lead). A mailbox added with a wrong password shows "Can't
   connect" and why at the top of its panel.
6. Open **Warming accounts**, add two warming mailboxes, and run `tick warm` a few times. The rows and the panel's
   Warm-up tab show the status (Too early until 10 warm-up emails have been received in 7 days), today's target with
   the days left on the ramp, and the 7-day placement.
7. Sign in as the Sales account: the panel opens, with no edit, pause, move, test or delete controls.

## 3. Run the checks

Iterate on the files you change only (the standing preference), then one full run at the end:

```bat
e2e\harness.cmd test backend -k mailbox
e2e\harness.cmd test browser -k mailbox-panel
e2e\harness.cmd test all
```

Speed, at 100k sends and 20k warm-up messages in a throwaway workspace (SC-002):

```bat
cd e2e && .venv\Scripts\python -m harness.perf_mailbox
```

Migrations both ways: `alembic downgrade 0050 && alembic upgrade head`.

## 4. Done means

- Every number in the panel, the summary and the Warm-up tab equals the test's controlled setup (SC-001).
- The panel and Analytics agree for the same mailbox (SC-004).
- Panel p95 is under 1 s and the list under 2 s at volume (SC-002).
- `test all` is green, with any flake outside this phase diagnosed and noted (SC-005).
