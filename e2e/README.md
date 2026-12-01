# Coldbrew sending dashboard: E2E test harness

A local, one-command test environment for the sending dashboard (`email-outreacher-master/app/config`) and Coldbrew's
own sending engine (`email-outreacher-backend-master/services/own_sending.py`, `own_mail.py`, `warmup.py`). It runs
the real engine against a **real SMTP + IMAP server**, a real sign-in service and a real database, all on this
machine. Spec, plan and decisions: [`specs/001-sending-e2e-harness/`](../specs/001-sending-e2e-harness/).

Nothing here touches your `.env` / `.env.local`, your real Supabase project, any paid service, or any real inbox: every
harness process gets its settings from `e2e\.state\harness.env`, and a safety gate stops everything if a setting
points anywhere else (`UNSAFE SETTING: …`).

## Once

- **Docker Desktop** running (WSL 2). 4 GB of memory for Docker is enough.
- Node.js 22 and Python 3.14 (`py -3.14`) on PATH.
- The first `up` creates `e2e\.venv`, downloads the mail-server and Supabase images (a few GB) and Chromium is
  installed by `npm run install-browsers` in `e2e\browser` (once; `npm install` there first).

## Every time

From the repo root:

```bat
e2e\harness.cmd up          :: start everything and seed it (about 2.5 minutes once images are cached)
e2e\harness.cmd test        :: reset, then the backend and browser suites, with a summary
e2e\harness.cmd down        :: stop everything and delete all harness data
```

Your normal dev servers (API 8000, frontend 3000) can keep running.

| Command | Does |
|---|---|
| `up` / `down` / `status` | start / stop and delete / show what's running |
| `seed` / `reset` | write the test data / empty it and write it again |
| `restart api\|web\|gate\|all` | after a code change: restart the API, rebuild and restart the dashboard, or the SMTP gate (data and containers keep running) |
| `tick send\|read\|warm [--now ISO] [--advance 2d3h] [--due]` | one scheduler / inbox-reader / warmer pass at the test clock's time; `--due` jumps to the next due send |
| `mail-link <address>` | the unsubscribe link in that mailbox's latest email, as JSON (what the browser suite opens) |
| `lead-says <lead> [reply\|interested\|not_interested\|quoted\|out_of_office\|unsubscribe] [--sender ADDR]` | a seed lead answers the latest email `send1` (or `--sender`) sent them, then an inbox pass runs (Master Inbox) |
| `test [backend\|browser\|all] [-k EXPR]` | reset, run, print `passed / failed / skipped` per suite; reports in `e2e\.state\runs\<time>\` |

Exit codes: 0 ok · 1 a test failed · 2 Docker not running · 3 unsafe setting · 4 port in use · 5 a service didn't start ·
6 test clock asked to go backwards · 7 harness not running.

## What's running

| Service | Address | Version |
|---|---|---|
| Sending dashboard (built into `email-outreacher-master\.next-e2e`) | http://localhost:3100/config | Next.js 16.4.3 (unchanged) |
| API (the real backend, `ENVIRONMENT=e2e`) | http://127.0.0.1:8100/docs | |
| Sign-in (Supabase Auth, ES256 key) and database (Postgres 17 + Vault) | http://127.0.0.1:55421, 127.0.0.1:55422 | Supabase CLI 2.122.1 |
| Mail server, SMTPS / IMAPS (test CA, certificate-checked) | 127.0.0.1:3465 / 3993 | GreenMail 2.1.15 |
| Mail server admin API | http://127.0.0.1:8180 | |
| SMTP gate, SMTPS (refuses `@bounce.test` with 550 5.1.1 and `@later.test` with 451 4.2.0; relays the rest to the mail server) | 127.0.0.1:3466 | aiosmtpd 1.4.6 |

`up` prints the sign-in for `manager@coldbrew.test`; all test passwords are random per `up`. Test mailboxes:
`send1/2`, `warm1/2`, `spare1/2@coldbrew.test` and `lead1…10@leads.test` (connect with host `127.0.0.1`, SMTP 3465 SSL,
IMAP 3993 SSL; send through **3466** instead to test bounces at send time). Phase 1 leads: `ana/ben/cy@acme.test`
(one company), `freelancer1/2@gmail.com` (free mail: delivered only to the harness's mail server), `nobody@bounce.test`
and `slow@later.test` (refused by the SMTP gate). Each `lead1…10@leads.test` works at a company of its own.
Phase 2: `colleague@forward.test` receives Master Inbox forwards, and `prospector@coldbrew.test` is a Prospector
sign-in (refused everywhere on the sending dashboard).
Phase 3: `many01…40@many.test` are 40 extra leads for split and spintax tests. They are not in the shared seed:
`seed.add_many_leads(n)` (or the `many_leads(n)` helper) adds the first n when a test asks. They are GreenMail
mailboxes, so a harness made before Phase 3 needs one `down` + `up`.

## Writing tests

- **Backend** (`e2e\backend\`, pytest): fixtures in `conftest.py`: `api` (signed in as Management), `sales_api`,
  `clock` (forward-only test clock), and helpers `add_sender`, `make_campaign`, `enroll`, `send_rounds`, `query`,
  `execute`. Every test starts from clean data. Drop answers into mailboxes with `harness.mail.append_at` and the
  builders in `harness.fixtures` (`reply_from`, `bounce_for`, `unsubscribe_from`, `out_of_office_from`, `warmup_like`).
  Master Inbox (Phase 2): `lead_says(clock, key, kind)` answers the lead's latest email and runs an inbox pass;
  `start_campaign`, `inbox`, `inbox_leads`, `conversation_of`, `conversation`, `answer`, `forward`, `set_tag`,
  `received`; `prospector_api`. Reply builders also take `text=`, `html_only=`, `attachment=`, `quote=`, and there are
  `interested_reply`, `not_interested_reply`, `quoted_reply` and `long_reply` (over 100 kB).
  Spintax, variants and subsequences (Phase 3):
  - `many_leads`, `four_mailboxes`, `fast_rules()` (a one-minute gap) and `variants_step(...)`;
  - `campaign_with_subsequences(...)`, which adds the subsequences while the campaign is a draft, since they're locked
    once it runs;
  - `add_subsequence`, `subsequence_runs` and `sends_by_variant`;
  - `tick(clock)`: one send pass, campaign steps then subsequence emails, 16 minutes on so any mailbox gap has passed.
  A send tick's summary now includes `subsequences_sent`.
  Analytics (Phase 4):
  - `analytics_overview(api, days)`, `campaign_analytics(api, id, range)`, `analytics_tags(api, days)`, `totals_of`,
    `day_row` and `due_now(clock, campaign_id, key=None)`.
  - The API counts days by its real clock, but sends and answers carry the test clock's time. So a scenario starts
    with `pin_morning(clock)` (10:00 UTC tomorrow) and calls `align_days(clock)` before reading analytics. That moves
    whatever is dated after the real today back by whole days.
  - `backdate(days)` makes everything older, for range tests. In the browser suite, `harness("align-days")` does the
    same as `align_days`.
  Mailbox panel (Phase 5):
  - `mailbox_panel(api, sender_id)`, `capacity(api)` and `sender_id(api, address)`.
  - `set_usage(address, day, sent)` sets what a mailbox counted against its daily limit on a UTC day.
  - `seed_warmup(from, to, sent_at=…, landed_in=…, count=…)` writes warm-up records for statuses that would take days
    of warming.
  - `align_days` and `backdate` also move warm-up messages and daily usage (usage rows for the same day are added
    together).
  - Warm while sending (Phase 6): `PATCH /senders/{id}/warm-while-sending {"on": true}` (managers). A full warm-up
    day is hourly `run_warm` ticks 18:00–23:00 UTC (see `test_warm_while_sending._warm_day`).
  - Security and team (Phase 7):
    - `hooks`, a fixture: a local webhook receiver (`harness/hook_receiver.py`, an HTTP server in the test process).
      `hooks.url`, `hooks.requests`, and `hooks.fail_next = n` to answer the next n with a 500.
    - `run_hooks(now)` or `e2e\harness.cmd tick hooks`: one delivery pass. The harness API runs with
      `WEBHOOKS_ALLOW_HTTP=true`, so the receiver's http URL is accepted.
    - `sign_in_token(email)` (each call is a new session), `client_with_token(token, ws)`, and `key_client(key)` (an
      API key, as an outside tool sends it).
  - Failed sends: send through the SMTP gate to `slow@later.test` (a temporary 451). Each attempt is retried an hour
    later, and the engine stops a lead after its third failed attempt.
- **Browser** (`e2e\browser\tests\`, Playwright, Chromium): `helpers.ts` has `signIn`, `harness(...)` (runs the CLI,
  e.g. `harness("tick", "send", "--due")`), `connectedMailbox`, `resetHarness`. A failed test keeps a screenshot and a
  trace in the run's report folder: open one with `e2e\browser\node_modules\.bin\playwright show-trace <trace.zip>`.
- **Sleep**: `test` keeps Windows awake while it runs (a sleep stalls the mail and database connections for hours);
  closing a laptop's lid can still put it to sleep.
- **Time**: move the clock, never sleep. It only moves forward. Two things use the database's real clock instead
  (a mailbox's gap between sends, `created_at` stamps): for those, keep the clock at real time and make rows due with
  `execute(...)` (see `test_one_mailbox_waits_between_sends`).
- AI follow-ups are a fixed stand-in text (`harness.ticks.stand_in_text`), and the Master Inbox's reply tags come from
  a fixed stand-in tagger (`harness.ticks.stand_in_tagger`: "interested", "not interested", `[ai-unsure]`,
  `[ai-fails]`); no outside service is ever called.
- Speed check of the Master Inbox (10,000 conversations, then removed): `.venv\Scripts\python -m harness.perf_inbox`.
- Speed check of subsequence sending (1,000 due runs, then removed): `.venv\Scripts\python -m harness.perf_subsequences`.
- Speed check of analytics (100,000 sent emails, then removed): `.venv\Scripts\python -m harness.perf_analytics`.
- Demo data to look around by hand (resets the harness; local mail only): `.venv\Scripts\python -m harness.demo`.
- Speed check of the mailbox panel (100,000 sent emails and 20,000 warm-up messages, then removed):
  `.venv\Scripts\python -m harness.perf_mailbox`.

## When something fails

- `test` prints which suite failed; the report folder has `backend.log`, `backend-report.xml`, `browser.log` and the
  browser HTML report.
- Service logs: `e2e\.state\logs\` (`api.log`, `web.log`, `web-build.log`, `supabase-start.log`).
- `UNSAFE SETTING`: nothing was started; run `down`, then `up`, to regenerate the harness settings.
- `Port … is in use by …`: stop that program, or `down` an old harness.

## What it changes in the apps

Only two opt-in settings (unset, both apps behave exactly as before):

- Backend `MAIL_HOST_ALLOWLIST` (`config.py`, `services/mail_check.py`): lets a mailbox connection test reach the
  harness's own mail server; ignored unless `ENVIRONMENT=e2e`, and the API refuses to start with it set in production.
- Frontend `NEXT_DIST_DIR` (`next.config.ts`): the harness builds into `.next-e2e` so it never touches your `.next`.
