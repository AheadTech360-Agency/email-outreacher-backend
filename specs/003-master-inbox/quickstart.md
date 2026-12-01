# Quickstart: Master Inbox (Phase 2)

How to see the feature working and how to run its checks. Everything runs locally against the Phase 0 harness: GreenMail, the local Supabase stack, the stand-in AI, and no paid calls.

## 1. Start the harness

```bat
e2e\harness.cmd up
e2e\harness.cmd reset
e2e\harness.cmd status
```

- `up` starts GreenMail, Supabase, the API (8100), the web app (3100) and the SMTP gate (3466).
- `reset` resets the database, migrates to 0048, and seeds.
- `status` should show every part ready.

## 2. Make some conversations by hand

1. Sign in at `http://127.0.0.1:3100/login` as the seeded Sales user.
2. Create and activate a campaign with lead1–lead3, then run `e2e\harness.cmd tick send --now`.
3. Reply as the leads: `e2e\harness.cmd lead-says lead1 interested`, `lead-says lead2 out_of_office`,
   `lead-says lead3 unsubscribe`. Each drops the answer in send1's inbox and runs an inbox pass.
4. The stand-in tagger tags replies: text with "interested" becomes Interested, "not interested" becomes Not
   interested, anything else Neutral.
5. Open **Sending dashboard → Master Inbox**.
   - **Smart** shows only the real reply.
   - **Non-warmup** shows all three.
   - **All** also has the warm-up section, after `tick warm --now`.
6. Open the reply:
   - The thread shows email 1, any follow-up and the full reply text.
   - The header reads "send1@… · <campaign>" with "Stopped: replied".
7. Write an answer and send it.
   - `e2e\harness.cmd mail-link lead1@…` shows it in the lead's GreenMail inbox: from send1, `Re:`, threaded, with the signature.
   - The conversation leaves Smart.
8. Change the tag, mark unread, archive (it moves to the Archived filter), forward to `colleague@forward.test`, and Unsubscribe.
9. Sign in as the seeded manager to see **Remove from blacklist**.

## 3. Run the checks

```bat
e2e\harness.cmd test backend -k inbox
e2e\harness.cmd test browser -k inbox
e2e\harness.cmd test all
```

- The first two run the Phase 2 suites only.
- `test all` runs everything: Phase 0 + 1 + 2, which must stay green (SC-006).

Backend unit and frontend checks:

```bat
cd email-outreacher-backend-master && .venv\Scripts\python -m pytest -q
cd email-outreacher-master && npm test && npx tsc --noEmit && npx eslint .
```

Migration up and down, from `email-outreacher-backend-master` with the harness env:

```bat
alembic downgrade 0047 && alembic upgrade head
```

## 4. What "done" looks like

- Every acceptance scenario in `spec.md` has a passing harness test, written before the code (FR-019).
- `test all` is green three runs in a row.
- `Tag replies` rows appear in `eo_provider_calls` for the stand-in, and none for a real Claude call in the harness.
- Nothing outside the sending dashboard changed behaviour (FR-018).

## 5. Stop

```bat
e2e\harness.cmd down
```
