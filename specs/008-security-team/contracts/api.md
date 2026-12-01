# API Contract: Security and Team (Phase 7)

Under `/api/v1`, camelCase. The guards are those of the protected router unless noted.

## Sessions (everyone, own sessions only)

- `GET /me/sessions` → `[{id, device, ip, startedAt, lastUsedAt, current}]`, newest use first.
- `DELETE /me/sessions/{id}` → 204. 404 when it isn't one of the caller's sessions. 409 for the current session (use
  sign-out instead).
- `POST /me/sessions/sign-out-others` → `{"signedOut": n}`.
- Every protected request with a token whose session no longer exists → **401** `"You were signed out. Sign in again."`

## Team

- `GET /team` (everyone in the workspace) → `[{id, name, email, role, status, lastActiveAt}]` for the current workspace's members, plus admins.
- Changes use the existing admin-only `POST /users`, `PATCH /users/{id}` and `DELETE /users/{id}`.

## Webhooks (admins)

- `GET /webhooks` → `[{id, url, events, status, createdAt, createdBy, lastDelivery: {status, code, at} | null}]`.
- `POST /webhooks` `{url, events}` → `{…endpoint, secret}`. The secret is shown this once. **422** for an invalid URL
  or no events.
- `PATCH /webhooks/{id}` `{url?, events?, status?}` → the endpoint.
- `POST /webhooks/{id}/rotate` → `{…endpoint, secret}`.
- `POST /webhooks/{id}/test` → queues a `test` delivery and returns its id.
- `DELETE /webhooks/{id}` → 204.
- `GET /webhooks/{id}/deliveries` → the last 30 days, newest first, max 100:
  `[{id, event, status, attempts, lastCode, lastError, createdAt, deliveredAt, nextTryAt}]`.
- Non-admins get **403**.

## API keys (admins)

- `GET /api-keys` → `[{id, name, prefix, createdAt, createdBy, lastUsedAt, revokedAt}]`.
- `POST /api-keys` `{name}` → `{…key row, key}`. The key is shown this once.
- `DELETE /api-keys/{id}` → 204 (revokes it).

## External read API (API key only)

Reached through the dashboard's proxy at `/api/v1/external/...`, with `Authorization: Bearer cbk_…`.

- `GET /external/campaigns` → `[{id, name, status, channel, createdAt, analytics: {sent, replied, bounced, enrolled, finished}}]`
- `GET /external/campaigns/{id}/analytics?range=7d|30d|all` → the same shape as `/analytics/campaigns/{id}`.
- `GET /external/mailboxes` → `{capacity: <as /senders/capacity>, mailboxes: [{id, fromEmail, pool, status, dailyLimit, sentToday}]}`
- `GET /external/campaigns/{id}/leads` → `[{email, name, status, stopReason, nextRunAt}]`

Errors:
- **401**: no key, an unknown key or a revoked key.
- **404**: another workspace's campaign.
- **405**: any method other than GET.
- **429**: over 60 requests a minute.
