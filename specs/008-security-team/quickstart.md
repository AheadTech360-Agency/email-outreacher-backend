# Quickstart: Security and Team (Phase 7)

Everything runs locally on the harness. No paid calls are made.

1. Run `e2e\harness.cmd up`, then `reset`. Sign in as `admin@coldbrew.test` in two browsers.
2. **Settings → Security**: both sessions show, one as "This device". Sign out the other: that browser is sent to
   sign-in on its next click.
3. **Settings → Team**: add "Pat" as Sales, change Pat to Management, then deactivate Pat. Signed in as
   `manager@coldbrew.test`, the list shows read-only.
4. **Settings → Webhooks**: add an https URL (a request bin you control, or any URL to watch the deliveries list).
   Copy the secret, press **Send test**, then run `e2e\harness.cmd tick hooks`. The deliveries list shows the attempt
   and its answer. The backend tests use their own local receiver (`harness/hook_receiver.py`).
5. **Settings → API**: create a key and copy it. Then
   `curl -H "Authorization: Bearer <key>" http://localhost:3100/api/v1/external/campaigns`
   lists the campaigns with the dashboard's numbers. A POST is refused.

## Checks

```bat
e2e\harness.cmd test backend -k test_sessions
e2e\harness.cmd test backend -k webhooks_out
e2e\harness.cmd test backend -k api_keys
e2e\harness.cmd test backend -k test_team
e2e\harness.cmd test browser -k security-team
e2e\harness.cmd test all
```

The last one runs once at the end.
