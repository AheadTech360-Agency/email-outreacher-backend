# Quickstart: Warm While Sending (Phase 6)

Everything runs locally on the harness. No paid calls are made.

1. Run `e2e\harness.cmd up`, then `reset`. Sign in as `manager@coldbrew.test`.
2. Add two warming mailboxes and one sending mailbox. All three are off by default: the sending mailbox shows no
   "Warming too" badge.
3. Open the sending mailbox's panel and turn on **Keep warming while sending**.
4. Run `e2e\harness.cmd tick warm` a few times and `tick send --due` for a campaign from it, then `align-days`. The
   panel shows Warm-up x of y, Campaigns x of y and Total, plus a Warm-up tab. The row shows "Warming too".
5. Check the Master Inbox: no warm-up email shows up there.
6. Sign in as Sales: the switch shows, read-only.

## Checks

```bat
e2e\harness.cmd test backend -k warm
e2e\harness.cmd test browser -k warm-while-sending
e2e\harness.cmd test all
```

The last one runs once at the end. Migrations both ways: `alembic downgrade 0051 && alembic upgrade head`.
