# Quickstart: Spintax, Variants and Subsequences (Phase 3)

Everything runs against the local harness: GreenMail, local Supabase, and the stand-in AI. No paid calls are made.

## 1. Start

```bat
e2e\harness.cmd down
e2e\harness.cmd up
e2e\harness.cmd reset
```

Phase 3 adds 40 test mailboxes (`many01…40@many.test`), and GreenMail learns new mailboxes only at `up`. After the first `up`, `reset` is enough.

## 2. Try it by hand

1. Sign in at `http://127.0.0.1:3100/login` as `manager@coldbrew.test` (`up` prints the password). Make an email campaign.
2. **Spintax:** in email 1, write `{Hi|Hello|Hey} {{firstName}}, {quick idea|one thought} for {{company}}`.
   - The editor shows "6 versions" and a sample.
   - Remove a `}` and saving is refused, with the step named.
3. **Variants:** on email 1, choose **Add variant**, write B, and keep the split equal.
   - Activate, enroll `lead1`–`lead6`, then run `e2e\harness.cmd tick send --due` a few times.
   - Activity shows A/B on each send.
   - Pause B: the next leads all get A.
4. **Subsequences:** pause the campaign and add three:
   - **"Booking link"**: tag Interested, AI tags on, one email "Here's my calendar: …".
   - **"Last try"**: no reply, 7 days, one email.
   - **"Check back"**: phrase "next quarter", 60 days.

   Activate the campaign, then run these:
   - `e2e\harness.cmd lead-says lead1 interested`, then `tick send --advance 16m` (past the mailbox's gap since email 1).
     Lead1 gets the booking link in the same thread from send1. The send tick's output shows `subsequences_sent`.
   - Answer lead2 with text containing "next quarter", then `tick send --advance 60d`.
   - Let lead3 finish the campaign, then `tick send --advance 8d`.
5. Open **Master Inbox**. Each conversation shows the subsequence email, labelled with its name.

## 3. Run the checks

```bat
e2e\harness.cmd test backend -k "spintax or variant or subsequence"
e2e\harness.cmd test browser -k "spintax or variant or subsequence"
e2e\harness.cmd test all
```

`test all` runs Phases 0–3, which must all stay green (SC-006).

Unit and frontend checks:

```bat
cd email-outreacher-backend-master && .venv\Scripts\python -m pytest -q
cd email-outreacher-master && node --test "tests/*.test.mjs" && npx tsc --noEmit && npx eslint app/config components/config
```

Migrations both ways: `alembic downgrade 0048 && alembic upgrade head`, with the harness env.

## 4. Done means

- Every acceptance scenario has a harness test, written before the code.
- `test all` is green three times in a row.
- A campaign without variants, spintax or subsequences sends byte-for-byte the same emails as before (a dedicated test).
