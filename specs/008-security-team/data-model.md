# Data Model: Security and Team (Phase 7)

Migration `0053_eo_security_team` adds three tables. Sessions and team use existing records.

## New

### eo_webhook_endpoints
| Column | Type | Notes |
|---|---|---|
| id | uuid pk | |
| workspace_id | uuid fk eo_workspaces, cascade | |
| url | text | https, unless the harness allows http |
| events | text[] | subset of reply, interested, bounce, unsubscribe, out_of_office; at least one |
| status | text | active \| paused |
| secret_id | uuid | Vault secret (`coldbrew/webhook/{id}`) |
| created_by | uuid fk eo_users, set null | |
| created_at, updated_at | timestamptz | |

### eo_webhook_deliveries
| Column | Type | Notes |
|---|---|---|
| id | uuid pk | also the `X-Coldbrew-Delivery` header |
| endpoint_id | uuid fk endpoints, cascade | |
| workspace_id | uuid | |
| event | text | |
| payload | jsonb | the body sent |
| status | text | pending \| delivered \| failed |
| attempts | smallint | 0–6 |
| next_try_at | timestamptz | null once done |
| last_code | int null | HTTP status, null on a network error |
| last_error | text null | |
| created_at, delivered_at | timestamptz | |

Index: `(status, next_try_at)` for the delivery pass, and `(endpoint_id, created_at desc)` for the list. Rows older
than 30 days are not shown. They're kept until a later cleanup.

### eo_api_keys
| Column | Type | Notes |
|---|---|---|
| id | uuid pk | |
| workspace_id | uuid fk, cascade | |
| name | text | 1–80 characters |
| prefix | text | first 8 characters of the key, shown in lists |
| key_hash | text unique | sha256 hex of the whole key; the key itself is never stored |
| created_by | uuid fk eo_users, set null | |
| created_at | timestamptz | |
| last_used_at | timestamptz null | |
| revoked_at | timestamptz null | |

## Existing, read or changed

- `auth.sessions` (Supabase Auth): read and deleted for the signed-in person's own rows only.
- `eo_users` and `eo_workspace_members`: read for the Team list. Changed only through the existing admin endpoints.
- `vault.secrets`: webhook secrets (new prefix).

## Webhook payload

```json
{
  "id": "<delivery id>",
  "event": "reply | interested | bounce | unsubscribe | out_of_office",
  "occurredAt": "2026-11-30T10:00:00Z",
  "workspaceId": "…",
  "lead": {"email": "…", "name": "…"},
  "campaign": {"id": "…", "name": "…"},
  "mailbox": "send1@…",
  "conversationUrl": "<dashboard>/inbox?…" or null
}
```

The `X-Coldbrew-Signature` header is `t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`.
