# Go-Live Runbook: Coldbrew's Own Sending

For the owner or an admin with Railway and Supabase access. Follow the steps in order. Each step says what to do, what
success looks like, and what to do if it doesn't.

**Nothing in this runbook is done for you.** You set the variables and flip the switches. Until step 9, nothing is sent:
the scheduler and the warmer only log what they would do (dry run).

> **Kill switch (any time):** Dashboard → **Settings → Sending tab**. Turn the switch on the **Sending** card from
> "On" to "Paused" and save. Every campaign is held from the next tick, with no deploy. For a hard stop, set `OWN_SENDING_LIVE=false` on the **worker** service and redeploy it.
> Warm-up stops the same way with `OWN_WARMUP_LIVE=false`.

---

## 0. Prerequisites (outside Coldbrew)

- [ ] **Each sending domain** has SPF, DKIM and DMARC records, checked with your DNS provider's tester. Without them,
      mail lands in spam whatever Coldbrew does.
- [ ] **Each mailbox** has SMTP and IMAP enabled, with an app password (Google Workspace and Microsoft 365 need an
      app password or an admin setting). No OAuth mailboxes in this version.
- [ ] **A plan for warm-up**: how many weeks new mailboxes warm before they send campaigns. Coldbrew ramps 3 a day,
      plus 2 a day, up to each mailbox's target. It doesn't decide how long you wait.
- [ ] **The leads you'll send to** are ones you may contact, and the do-not-contact list (Lists) is filled.

## 1. Back up

- In Supabase: confirm daily backups (or point-in-time recovery) are on for the project. If not, take a dump first:
  `pg_dump "$DATABASE_URL" --schema=outreach -Fc -f coldbrew-outreach-before-golive.dump`.
- **Success**: the backup shows in Supabase, or the dump file exists and isn't empty.

## 2. Migrations

From a shell with the production `DATABASE_URL` (a Railway shell on the API service works):

```bash
alembic current            # where production is now
alembic upgrade head --sql # preview the SQL, without changing anything
alembic upgrade head       # apply: up to 0054 (sending rules → security and team)
```

- **Success**: `alembic current` shows `0054 (head)`.
- **If it fails**: nothing after the failing revision was applied. Read the error, fix the cause (often a permission),
  and run `upgrade head` again. To go back one step: `alembic downgrade -1`.
  - 0051–0054 only add indexes, one column and new tables.
  - Downgrading 0054 drops webhook endpoints, deliveries and API keys.
  - Downgrading 0053 drops the "keep warming while sending" switch.

## 3. Environment variables

Set these on **both** the API and the worker services unless noted. Never paste them into chat or a ticket.

| Variable | What it does | Value |
|---|---|---|
| `ENVIRONMENT` | turns off test-only behaviour | `production` |
| `DATABASE_URL`, `DB_SCHEMA` | the Supabase database and schema | your project's; `outreach` |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWKS_URL` | sign-in checks and creating users | from Supabase → Settings → API |
| `API_SECRET` | only the dashboard's server may call the API | a long random string, the same on the frontend service |
| `AUTHORIZED_URLS` | the dashboard's addresses | `https://…` only |
| `APP_URL` | links in emails (unsubscribe page, inbox links) | the dashboard's `https://` address |
| `UNSUBSCRIBE_SECRET` | signs unsubscribe links | optional but recommended: a long random string, set once and **never changed** (empty: derived from `API_SECRET`, so changing `API_SECRET` would break every link already sent) |
| `REDIS_URL` / `CELERY_BROKER_URL` | the worker's queue | Railway's Redis |
| `ANTHROPIC_API_KEY` | tags replies (Interested, Not interested…) | optional; without it replies stay Neutral |
| `OWN_SENDING_TICK_SECONDS` | how often the scheduler runs | `300` (5 minutes) is a good start |
| `RESPONSE_CACHE_SECONDS` | the API's 60-second read cache | `0` if "sign out other sessions" must cut every device off at once; otherwise a signed-out device can re-read a page it just loaded for up to this long |
| `WEBHOOKS_ALLOW_HTTP` | test-only: http webhook URLs | **unset or `false`** |
| `OWN_SENDING_LIVE`, `OWN_WARMUP_LIVE` | the live switches | **`false` for now** (step 9 turns them on) |

- **Success**: the check in step 5 reports every required setting as PASS.

## 4. Deploy

- **API**: `railway.json` (`uvicorn main:app`). Public domain: yes.
- **Worker**: `railway.worker.json` (`celery … worker --beat … --concurrency=1`). **Exactly one replica**, because beat
  runs inside it. Two would schedule every tick twice.
- **Frontend**: deploy the dashboard with the same `API_SECRET` and the backend's URL.
- **Success**:
  - the API's `/api/v1/health` answers;
  - the worker's log shows `own-send`, `own-read`, `own-warm` and `own-webhooks` ticks every few minutes, each saying
    dry run.

## 5. Run the check

In a shell on the API service:

```bash
python scripts/golive_check.py
```

It changes nothing and prints no secret. Every line should be **PASS**. These WARNs are expected now:
- the live switches are off;
- `RESPONSE_CACHE_SECONDS` is on, if you kept it.

- **If anything is FAIL**: fix that setting or grant, redeploy, and run it again. Two common ones:
  - "auth.sessions not readable": grant the database user `select, delete on auth.sessions`, or use the Supabase
    `postgres` connection string.
  - "Vault not reachable": check that Vault is enabled for the project.

## 6. One mailbox first

1. Dashboard → **Sending accounts → Add a sending mailbox**. Set a low daily limit (10–20).
2. **Test connection**. It must say Connected.
3. Open its panel: capacity, no failed sends.

- **Success**: Connected, with the panel showing "0 of N sent today".
- **If it can't connect**: the panel's header shows the exact error (wrong app password, SMTP blocked…).

## 7. Warm up

- Add new mailboxes under **Warming accounts** (at least two), or turn on **Keep warming while sending** for a
  sending mailbox.
- Set `OWN_WARMUP_LIVE=true` on the worker and redeploy. This is your switch.
- **Success**:
  - the Warm-up tab shows today's sends rising toward the target;
  - the status goes Too early, then Ramping, then Ready;
  - inbox placement stays at 80% or higher.
- **If it shows Needs review**: placement is under 80%. Check DNS (step 0), and keep warming before sending campaigns.

## 8. Dry run a small campaign

1. Make a campaign with 5–10 leads whose inboxes you own (your team's addresses).
2. Start it. With `OWN_SENDING_LIVE=false`, the scheduler only logs.
3. Open **Activity**: each planned email shows as a dry run, from the right mailbox, at the planned times, with the
   text you expect (variables filled, spintax picked).

- **Success**: every lead has a dry-run entry, and nothing arrives in the inboxes.
- **If text looks wrong**: fix the step and run the dry run again. Nothing was sent.

## 9. Switch live sending on (you)

- Set `OWN_SENDING_LIVE=true` on the **worker** and redeploy.
- Start with the small campaign from step 8 (your own inboxes), then a real campaign with a low daily limit.

## 10. The first day

- **Activity**: sends spread over the window, never in bursts.
- **Mailbox panels**: no failed sends. Bounce share under 2–3% (stop and check the list if higher).
- **Master Inbox**: replies arrive and stop follow-ups.
- **Webhooks** (if set): deliveries are 200.
- **Needs attention** (Overview): empty.

## 11. Rollback

- **Stop sending**: use the kill switch at the top.
- **Bad release**: redeploy the previous Railway deployment (API and worker), then `alembic downgrade` to that
  release's revision if it added one (see step 2 for what each drops).
- **Restore data**: from the step 1 backup. This only applies if data was damaged, which sending never does by itself.
