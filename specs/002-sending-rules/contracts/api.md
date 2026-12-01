# Contract: API changes (all under `/api/v1`, camelCase on the wire)

Every endpoint keeps today's guards (`X-Coldbrew-Secret` from the frontend's server, a signed-in person, workspace
access) unless stated. "Managers" = Management and admins.

## Campaigns

### `POST /campaigns`, `PUT /campaigns/{id}` — new fields in the body (all optional)

```json
{
  "name": "…", "channel": "email",
  "schedule": {"timezone": "America/Chicago",
               "hours": {"1": {"start": "08:00", "end": "18:00"}, "6": {"start": "10:00", "end": "14:00"}}},
  "steps": [ … unchanged … ],
  "rules": {
    "stopOnReply": true, "stopOnBounce": true, "stopOnUnsubscribe": true, "stopCompany": true,
    "sendPriority": "followups",            // or "new_first"
    "dailyLimit": null,                      // 1–10000 or null
    "minGapMinutes": null, "maxGapMinutes": null,   // 1–240, min ≤ max, or both null (workspace's)
    "unsubscribeLink": "all",                // "off" | "all" | "first"
    "unsubscribeText": "Unsubscribe",        // 1–60 chars
    "includeRecipientName": false
  },
  "mailboxes": {"tags": ["batch-nov"], "senderIds": ["…uuid…"]}   // both empty = every connected sending mailbox
}
```

- `POST` with `rules` omitted uses the create defaults (data-model §1); `PUT` with `rules` omitted keeps the stored ones.
- The old schedule shape (`start`, `end`, `days`) is still accepted.
- **Errors**: 422 invalid values (e.g. `minGapMinutes > maxGapMinutes`, a day with `start >= end`, no day on);
  **409 `"Pause it to edit steps, settings or mailboxes."`** when the campaign is `active` and anything other than
  `name` differs from what's stored (FR-031); 409 as today for removing an already-sent step.

### `CampaignOut` — new fields

`rules` (as above), `mailboxes` (as above), `mailboxCount` (connected mailboxes the campaign uses now),
`capacity`: `{"perMailboxPerDay": 151, "mailboxes": 16, "perDay": 2416, "dailyLimit": 300}`, `attentionCount`.

### `PATCH /campaigns/{id}/status` — unchanged, plus

409 `"No connected mailbox in this campaign. Add one or change its mailboxes first."` when starting with no connected
mailbox in its selection (FR-028).

### `POST /campaigns/{id}/enrollments` — new skip reasons

`"On the bounce list"`, `"No connected mailbox in this campaign"` (replaces "No connected mailbox to send from" when
the campaign has a selection; the old text stays for campaigns with none). Existing reasons unchanged.

### `GET /campaigns/{id}/attention` (new; anyone in the workspace)

```json
{"items": [
  {"kind": "mailbox_disconnected", "mailbox": "send1@…", "reason": "SMTP: the server refused the username or password…", "since": "…", "leads": 4},
  {"kind": "failed_send", "lead": {"id": "…", "name": "…", "email": "…"}, "step": 2, "reason": "…", "at": "…"},
  {"kind": "missing_variable", "lead": {…}, "step": 2, "variable": "company", "at": "…"},
  {"kind": "overdue", "lead": {…}, "step": 1, "dueSince": "…", "reason": "daily_limit" | "window_closed" | "mailbox_disconnected" | "no_capacity"}
], "count": 7}
```

## Mailboxes

- `SenderOut.tags: string[]`.
- `PATCH /senders/{id}/tags` (managers) body `{"tags": ["batch-nov", "agency-a"]}` → `SenderOut`. 422 for invalid tags.
- `GET /senders?tag=batch-nov` filters. `GET /sender-tags` → `["agency-a", "batch-nov"]` (the workspace's tags in use).

## Bounce list (new)

- `GET /bounces?q=&limit=&offset=` (anyone) → `{"items": [{"id", "keyType": "email"|"domain", "keyValue", "source":
  "send_refused"|"delivery_notice"|"manual", "detail", "campaign": {"id","name"}|null, "lead": {"id","name","email"}|null,
  "addedBy": {…}|null, "createdAt"}], "total"}`.
- `POST /bounces` (managers) `{"keyType": "email"|"domain", "keyValue": "…"}` → 201 entry; 409 if already listed.
- `DELETE /bounces/{id}` (managers) → 204.

## Blacklist = do-not-contact (existing `/exclusions`)

- `GET /exclusions` entries gain `source`, `campaign`, `lead` (null for old entries); reason may be `unsubscribed`.
- `POST /exclusions` accepts reason `unsubscribed` too; the sending dashboard sends `source: "manual"`.
- Unchanged otherwise (Coldbrew's Settings page keeps working).

## Unsubscribe (new; **no sign-in**, frontend server's secret still required)

- `POST /unsubscribe/{token}` → `200 {"ok": true}` for a valid token (first time or again: idempotent);
  `404 {"detail": "This link isn't valid."}` for anything else (same answer for tampered, unknown or deleted).
  Effects of the first valid call: an `unsubscribe` inbound event for the enrollment (trigger applies the campaign's
  rule), and a do-not-contact entry `(email, address, reason unsubscribed, source unsubscribe_link)`.
- Not listed in `background.LONG_RUNNING`; rate-limited by the existing response path only (no sign-in to abuse).
