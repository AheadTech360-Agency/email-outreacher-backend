# API Contract: Mailbox Panel (Phase 5)

All endpoints are under `/api/v1`, with the read guards the sender endpoints already use (`get_current_user`, `require_workspace_id`). Every role can read. Nothing here writes; mailbox changes stay on the existing `PUT`/`PATCH`/`POST`/`DELETE /senders…` endpoints (managers only). Responses are camelCase and give counts only: the browser works out shares and shows "–" for a zero denominator. Days are UTC.

## GET `/senders` (changed, US3 and US4)

Each item gains two fields; nothing else changes:

```ts
fullToday: boolean            // sending pool: usage today >= dailyLimit
warmupStatus: "too_early" | "needs_review" | "ramping" | "ready" | null   // null for the sending pool
```

## GET `/senders/capacity` (new, US3)

Declared before `/senders/{id}` routes.

**200**:

```json
{ "day": "2026-11-30", "connected": 2, "total": 3, "sentToday": 30, "limit": 50, "left": 20, "cap": null }
```

- This covers the sending pool only.
- `cap` is the workspace daily cap, or null. With a cap, `left` is min(room under the limits, cap − sentToday). See data-model.md.
- When sending is paused for the workspace, `left` is 0.

## GET `/senders/{id}/panel` (new, US1, US2, US4, US5)

**200**:

```ts
{
  mailbox: {
    id: string; fromEmail: string; fromName: string | null; provider: string | null; label: string | null
    pool: "sending" | "warming"; status: "ok" | "failed" | "untested" | "paused"; tags: string[]
    lastCheckedAt: string | null; lastError: string | null
  }
  capacity:
    | { pool: "sending"; day: string; used: number; limit: number; left: number; full: boolean }
    | { pool: "warming"; day: string; sent: number; target: number }
  activity: {                       // campaign emails; Sent = sent + bounced runs (Phase 4)
    today: number; yesterday: number; last7: number; last30: number
    daily: { day: string; sent: number; bounced: number }[]   // 30 rows, oldest first, zero days included
  }
  outcomes: {                       // 30 days, today included
    sent: number; bounced: number; contacted: number; firstContacts: number
    replied: number; interested: number; outOfOffice: number; unsubscribed: number
  }
  failures: {
    count30d: number
    recent: { at: string; campaignId: string | null; campaignName: string | null; leadName: string | null; leadEmail: string | null; error: string }[]  // ≤ 5, newest first
  }
  campaigns: { id: string; name: string; status: string; sent30d: number; waiting: number }[]   // sent30d desc
  warmup: null | {                  // null for the sending pool
    sentToday: number; targetToday: number; dailyTarget: number; daysLeft: number
    received7d: number; inbox7d: number; spam7d: number; rescued7d: number; replied7d: number
    status: "too_early" | "needs_review" | "ramping" | "ready"
    failures30d: number; lastFailure: { at: string; error: string } | null
    daily: { day: string; sent: number; received: number }[]  // 30 rows
  }
}
```

- `campaignName` is "(deleted campaign)" when the campaign is gone.
- **404**: the mailbox doesn't exist, or belongs to another workspace (FR-017). The response is the same either way.
- **422**: the id isn't a UUID.

## Errors

| Status | When |
|---|---|
| 401 | not signed in |
| 403 | no workspace, or a prospector (existing guards) |
| 404 | mailbox not in the workspace |
| 422 | malformed id |
