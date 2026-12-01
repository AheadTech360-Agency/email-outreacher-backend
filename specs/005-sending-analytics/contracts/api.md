# API Contract: Sending Analytics (Phase 4)

All endpoints are under `/api/v1` with read guards (`get_current_user`, `require_workspace_id`). Prospectors are refused by `limit_prospectors`. Everything is camelCase.

Counts only: the browser works out shares and shows "–" for a zero denominator (FR-005).

```ts
type Totals = {
  contacted: number; sent: number; delivered: number; bounced: number
  replied: number; interested: number; notInterested: number; outOfOffice: number; unsubscribed: number
  answeredFromInbox: number
}
type DayRow = { day: string /* YYYY-MM-DD, UTC */; sent: number; replied: number; interested: number; bounced: number; unsubscribed: number }
```

## GET `/analytics/overview?days=7|14|30` (US1)

**200**:

```json
{
  "range": { "days": 7, "from": "2026-11-22", "to": "2026-11-28" },
  "totals": Totals,
  "daily": [DayRow],
  "campaigns": [{ "id": "…", "name": "…", "status": "active", "channel": "email",
                  "sent": 0, "replied": 0, "interested": 0, "bounced": 0, "enrolled": 0, "finished": 0 }]
}
```

- `daily` has one row for each day in the range, oldest first, including days with no activity.
- `campaigns` lists every campaign of the workspace, sorted by `sent` descending, including ones with no activity in the range.
- The browser computes Complete % as `finished / enrolled`.
- **422**: `days` is not 7, 14 or 30.

## GET `/analytics/campaigns/{id}?range=7d|30d|all` (US2, US3)

**200**:

```json
{
  "campaign": { "id": "…", "name": "…", "status": "active", "channel": "email", "timezone": "America/New_York" },
  "range": { "key": "7d", "from": "…", "to": "…" },
  "totals": Totals & { "enrolled": 0, "queued": 0, "finished": 0 },
  "daily": [DayRow],
  "replyBreakdown": { "interested": 0, "notInterested": 0, "neutral": 0, "untagged": 0, "outOfOffice": 0 },
  "hours": [{ "hour": 0, "sent": 0 }],
  "steps": [{ "kind": "step", "order": 1, "label": "Email 1", "sent": 0, "delivered": 0, "bounced": 0, "replied": 0 }],
  "variants": [{ "step": 1, "rows": [{ "letter": "A", "paused": false, "sent": 0, "delivered": 0, "replied": 0, "interested": 0 }] }],
  "subsequences": [{ "id": "…", "name": "…", "started": 0, "active": 0, "completed": 0, "stopped": { "replied": 0 }, "sent": 0, "repliedAfter": 0 }],
  "mailboxes": [{ "id": "…", "email": "send1@…", "provider": "custom", "sent": 0, "bounced": 0, "replied": 0 }]
}
```

- `hours` always has 24 rows, in the campaign's time zone.
- `steps` contains campaign steps in order, then subsequences.
- `variants` only covers steps that have variants.
- LinkedIn and Instagram campaigns return `bounced`, `delivered`, `hours`, `variants` and `subsequences` as zeros or empty lists (spec edge case).
- **404**: the campaign isn't in the workspace. **422**: an unknown range.

## GET `/analytics/tags?days=7|14|30` (US4)

**200**:

```json
{
  "range": { "days": 30, "from": "…", "to": "…" },
  "overall": [{ "tag": "interested", "person": 0, "ai": 0, "total": 0 }],
  "byCampaign": [{ "campaignId": "…", "campaign": "…", "tags": [{ "tag": "interested", "person": 0, "ai": 0, "total": 0 }] }]
}
```

- The tags are, in this order: `interested`, `not_interested`, `neutral`, `out_of_office`, `unsubscribe`. All five are always present.
- A conversation is in the range when its latest answer (`last_inbound_at`) falls in it.

## Changed: GET `/campaigns` (US5)

Each campaign gains:

```json
"analytics": { "sent": 0, "replied": 0, "bounced": 0, "enrolled": 0, "finished": 0 },
"createdBy": "E2E Manager"
```

- `analytics` is all time, with FR-004 definitions.
- `createdBy` is the creator's name, or null for an ICP campaign.
- Existing fields are unchanged.

## Changed: the Master Inbox page

`/config/inbox?view=&tag=&campaignId=` sets the inbox's starting filters, so links from the Tags view open it filtered (FR-010). The API is unchanged.
