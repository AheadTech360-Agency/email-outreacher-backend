# Quickstart: Sending Analytics (Phase 4)

Everything runs locally on the harness (GreenMail, local Supabase, the stand-in AI). No paid calls are made.

## 1. Start

```bat
e2e\harness.cmd up
e2e\harness.cmd reset
```

## 2. Try it by hand

1. Sign in at `http://localhost:3100/config/login` as `manager@coldbrew.test`.
2. Make a campaign with variants on email 1 and a subsequence on Interested, add `lead1`–`lead6` and a mailbox, then start it.
3. Run `e2e\harness.cmd tick send --due`, then `tick send --advance 16m`, in turn, until the emails have gone. Answer with
   `lead-says lead1 interested` and `lead-says lead2 not_interested`, then run `e2e\harness.cmd align-days` (the
   test clock may be past the real today, where the views look).
4. Open **Analytics** in the sidebar:
   - **7 days**: the summary, the replies chart and the campaigns table.
   - **Tags**: the counts by tag. Clicking one opens the Master Inbox filtered.
5. Open the campaign, then its **Analytics** tab:
   - the tiles, the daily chart and the reply breakdown;
   - the hour chart (in the campaign's time zone);
   - the steps, variants (A vs B), subsequences and mailboxes tables.
6. **Campaigns list**: the new columns (Steps, Mailboxes, Daily limit, Sends, Replies, Bounce rate, Complete %, Created by).

## 3. Run the checks

```bat
e2e\harness.cmd test backend -k analytics
e2e\harness.cmd test browser
e2e\harness.cmd test all
```

The browser blocks in `analytics.spec.ts` build on each other, so run the whole browser suite rather than a
`-k` filter. `test all` runs Phases 0–4, which must all stay green (SC-004).

Speed, at 100k sends in a throwaway workspace (SC-002: under 2 s):

```bat
cd e2e && .venv\Scripts\python -m harness.perf_analytics
```

Unit and frontend checks are as in Phase 3. Migrations both ways: `alembic downgrade 0049 && alembic upgrade head`.

## 4. Done means

- Every number in every view equals the test's controlled setup (SC-001).
- `test all` is green three times in a row.
- Nothing outside the sending dashboard changed, except that the Master Inbox page now reads its filters from the URL.
