# Contract: the only changes to the two apps

Everything else this feature adds lives in the new `e2e/` folder. These two changes are the whole footprint in the
apps; with their settings unset, both apps behave exactly as today (FR-025).

## 1. Backend: `MAIL_HOST_ALLOWLIST` (R4)

**Files**: `email-outreacher-backend-master/config.py`, `services/mail_check.py`, `.env.example` (documented, empty).

```python
# config.py (Settings)
# Test harness only: host names the mailbox connection test may reach although they resolve to a private address.
# Honoured only when ENVIRONMENT=e2e; startup fails if set while ENVIRONMENT=production.
mail_host_allowlist: str = ""

@property
def mail_host_allow(self) -> set[str]:
    if self.environment != "e2e":
        return set()
    return {h.strip().lower() for h in self.mail_host_allowlist.split(",") if h.strip()}

# plus a model validator: environment == "production" and mail_host_allowlist.strip() -> ValueError
```

```python
# services/mail_check.py
def public_host(host: str) -> str | None:
    if host.strip().lower() in get_settings().mail_host_allow:
        return None
    ...  # unchanged
```

**Behaviour contract** (new unit tests in `tests/test_mail_check_allowlist.py`):

| `ENVIRONMENT` | `MAIL_HOST_ALLOWLIST` | `public_host("localhost")` |
|---|---|---|
| development | empty | refused (as today) |
| development | `localhost` | **refused** (ignored outside e2e) |
| e2e | `localhost` | allowed |
| e2e | `localhost` | `public_host("10.0.0.5")` still refused |
| production | `localhost` | **startup error** |

## 2. Frontend: `NEXT_DIST_DIR` (R9)

**File**: `email-outreacher-master/next.config.ts`.

```ts
const nextConfig: NextConfig = {
  // The E2E harness builds into its own folder so it never touches the dev server's .next (specs/001-sending-e2e-harness).
  distDir: process.env.NEXT_DIST_DIR || ".next",
  ...
}
```

Unset → `.next`, Next.js's default: no behaviour change. Also add `/.next-e2e/` to the frontend `.gitignore`, and
`".next-e2e/**"` to the `globalIgnores` in `eslint.config.mjs` (added during implementation: without it `npm run lint`
would lint the harness's build output).

`tsconfig.json` is also changed, **by Next.js itself** on the harness's first `next build`: it adds
`".next-e2e/types/**/*.ts"` and `".next-e2e/dev/types/**/*.ts"` to `include` and reformats the arrays. Harmless (those
folders exist only while the harness is up), and Next.js would re-add it on every harness build, so it's kept.

## Not changed

No migrations, no API endpoints, no dashboard screens, no Celery tasks, no dependency changes in either app's
`requirements.txt` / `package.json`.
