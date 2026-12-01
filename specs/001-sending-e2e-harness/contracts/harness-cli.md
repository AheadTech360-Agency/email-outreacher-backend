# Contract: `e2e\harness.cmd`

One entry point on Windows. Every command prints plain text, exits `0` on success and non-zero on failure, and never
reads the developer's `.env` / `.env.local` (R8). Every command except `up`, `down` and `status` first runs the safety
gate and stops with exit code `3` if it fails.

| Command | Does | Exit codes |
|---|---|---|
| `up` | Checks Docker is running and ports are free; creates `e2e\.venv` if missing; generates certs and `harness.env`; starts GreenMail and the Supabase local stack; runs migrations (`DB_SCHEMA=outreach`) and creates Lead Intel tables; builds the frontend into `.next-e2e`; starts the harness API (8100) and frontend (3100); runs `seed`; prints every address. If already running: says so, changes nothing. | 0 ready · 2 Docker missing/not running · 4 port in use (names it) · 5 a service didn't become ready (names it) |
| `down` | Stops the API, frontend, GreenMail and Supabase local stack; deletes `e2e\.state\` (data, certs, settings) and `.next-e2e`. | 0 |
| `status` | One line per service: running/stopped and its address. | 0 all running · 1 otherwise |
| `seed` | Writes the seed set (data-model §4). Idempotent. | 0 · 3 safety |
| `reset` | Empties harness data (data-model §4) then seeds. | 0 · 3 safety |
| `tick send\|read\|warm [--now ISO8601] [--advance 2d3h] [--due]` | Runs one scheduler / inbox-reader / warmer pass at the given, advanced or next-due (`--due`) test time (R6, R7); prints its summary as JSON on the last line. Refuses a time earlier than the last one used. | 0 · 3 safety · 6 time went backwards |
| `test [backend\|browser\|all] [-k EXPR]` | Checks the harness is up, runs `reset`, then the chosen suites; writes `e2e\.state\runs\<ts>\`; prints pass/fail/skip per suite (FR-024). Default `all`. | 0 all passed · 1 a test failed · 3 safety · 7 harness not running |

Output of `test` (last lines, fixed format):

```text
backend : 42 passed, 0 failed, 1 skipped  (3m12s)
browser :  6 passed, 0 failed, 0 skipped  (4m40s)
report  : e2e\.state\runs\2026-11-25T14-03-11\
```

Safety-gate failure message format (User Story 1, scenario 3):

```text
UNSAFE SETTING: DATABASE_URL points to aws-1-ap-northeast-2.pooler.supabase.com, not the harness (127.0.0.1:55422). Nothing was started.
```
