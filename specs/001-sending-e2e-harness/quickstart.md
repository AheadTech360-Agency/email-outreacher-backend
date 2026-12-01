# Quickstart: Sending Dashboard E2E Harness (Windows)

For developers working on Coldbrew's sending dashboard. Nothing here touches your real `.env`, your real Supabase
project or any real inbox.

## Once

1. Install and start **Docker Desktop** (WSL 2 backend).
2. Have Node.js 22 and Python 3.14 (`py -3.14`) on PATH. Both are already on this machine.
3. The first `up` downloads the mail server and Supabase images (a few GB). Later starts take under 3 minutes.

## Every time

From the repo root (`C:\Users\RT\Desktop\Coldbrew`):

```bat
e2e\harness.cmd up          :: start everything, seed test data
e2e\harness.cmd test        :: run backend + browser suites
e2e\harness.cmd down        :: stop everything and delete test data
```

Your normal dev servers (API on 8000, frontend on 3000) can keep running: the harness uses 8100 and 3100.

## Look around while it's running

| What | Where |
|---|---|
| Sending dashboard (harness) | http://localhost:3100/config, sign in as `manager@coldbrew.test` (password printed by `up`) |
| Harness API docs | http://localhost:8100/docs |
| Mail server admin | http://localhost:8180 |

## Run one thing

```bat
e2e\harness.cmd test backend -k bounce     :: only backend tests matching "bounce"
e2e\harness.cmd test browser               :: only the browser suite
e2e\harness.cmd tick send --advance 2d     :: one scheduler pass, two days later
e2e\harness.cmd tick send --due            :: one scheduler pass at the next due send
e2e\harness.cmd reset                      :: clean data, re-seed
```

## When something fails

- The last lines of `test` say which suite failed and where the report is (`e2e\.state\runs\<time>\`).
- Browser failures keep a screenshot and a trace: open the trace with
  `e2e\browser\node_modules\.bin\playwright show-trace <file>`.
- `UNSAFE SETTING: …` means a setting pointed outside the harness. Nothing was started. Run `e2e\harness.cmd down`
  then `up` to regenerate the harness settings.
- `port 3100 in use`: something else is on that port. Stop it, or run `down` if an old harness is still up.
