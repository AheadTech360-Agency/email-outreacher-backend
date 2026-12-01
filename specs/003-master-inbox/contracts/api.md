# API Contract: Master Inbox (Phase 2)

## Common rules

All routes are under `/api/v1`, on the protected router: a signed-in user plus `X-Workspace-Id`.

- **Errors**: FastAPI's `{"detail": "<sentence a person can act on>"}`.
  - 422 for a bad body.
  - 403 for a role refusal; messages come from `dependencies.py`.
  - 404 for a conversation that isn't in the workspace (FR-003).
- **Role guards**:
  - **R** (read): Sales, Management, admins.
  - **W** (`require_seller`): Sales, Management, admins.
  - **M** (`require_manager`): Management, admins.
  - Prospectors are refused by `limit_prospectors`, as today.
- **Response caching**: none. Responses are fresh; the harness runs `RESPONSE_CACHE_SECONDS=0`.

## Types

```ts
type Tag = "interested" | "not_interested" | "neutral" | "unsubscribe" | "out_of_office"

type ConversationRow = {
  id: string
  lead: { id: string; name: string; email: string; company: string }
  campaign: { id: string; name: string }
  mailbox: { id: string; email: string } | null      // null: removed
  tag: Tag | null
  tagSource: "auto" | "person" | null
  messageCount: number
  lastMessageAt: string                               // ISO 8601
  subject: string
  snippet: string                                     // start of the latest message
  latestKind: "sent" | "received" | "answer"
  latestType: "reply" | "auto_reply" | "unsubscribe" | "bounce" | null
  unread: boolean
  archived: boolean
  handled: boolean
}

type Message = {
  id: string
  kind: "sent" | "received" | "answer" | "forward"
  type: "reply" | "auto_reply" | "unsubscribe" | "bounce" | null   // received only
  step: number | null                                  // sent: step order
  from: string
  to: string
  at: string
  subject: string
  body: string                                         // full text, or the snippet when !fullTextKept
  quoted: string                                       // "" when none
  fullTextKept: boolean
  truncated: boolean
  attachments: boolean
  sentBy: { id: string; name: string } | null          // answer / forward
  note: string                                         // forward
  listed: boolean                                      // forward target on the do-not-contact list
}
```

## GET `/inbox/conversations` (R)

**Query parameters**:

| Parameter | Values | Default |
|---|---|---|
| `view` | `smart`, `nonwarmup`, `all` | `smart` |
| `unread` | bool | false |
| `archived` | bool | false; true means archived only |
| `campaignId` | uuid | none |
| `mailboxId` | uuid | none |
| `tag` | Tag | none |
| `q` | text, ≤ 200 characters | none |
| `limit` | 1–100 | 50 |
| `offset` | ≥ 0 | 0 |

**200**:

```json
{ "items": [ConversationRow], "total": 12, "counts": { "smart": 3, "unread": 5 } }
```

- Items are sorted newest `lastMessageAt` first, and filters combine with AND.
- `counts` ignore the filters; they feed the nav badge and the view tabs.
- `q` matches the lead's name, company and email, and the text of received and inbox messages.

## GET `/inbox/warmup` (R)

Used by the All view's warm-up section. It lists Coldbrew's own warm-up messages to or from the workspace's mailboxes, newest 50.

**200**:

```json
[{ "id": "…", "from": "warm1@…", "to": "warm2@…", "subject": "…", "sentAt": "…", "landedIn": "inbox" | "spam" | null }]
```

## GET `/inbox/conversations/{id}` (R)

**200**:

```json
{
  "conversation": ConversationRow,
  "header": { "mailbox": "send1@coldbrew.test" | null, "campaign": "Q4 dentists",
              "leadStatus": "Stopped: replied", "mailboxGone": false },
  "messages": [Message],
  "lists": { "doNotContact": false, "bounced": false },
  "can": { "answer": true, "answerReason": null, "removeFromBlacklist": false },
  "tagSetBy": "E2E Sales" | null
}
```

- `can.answerReason` is the sentence the answer box shows when `can.answer` is false.
- `tagSetBy` is the name of the person who set the tag, or null when the tag is automatic.

- `messages` are oldest first.
- `can.answer` is false when the mailbox is gone, can't send, or the lead is on a list; the UI shows why.
- `can.removeFromBlacklist` is true only for M and only when `lists.doNotContact` is true.
- The GET does **not** mark the conversation read. The page calls `POST …/read` when it opens the conversation (FR-006).

## POST `/inbox/conversations/{id}/read` (W)

Body `{ "read": true | false }`. **200** returns `ConversationRow`.

## POST `/inbox/conversations/{id}/archive` (W)

Body `{ "archived": true | false }`. **200** returns `ConversationRow`. Archiving also sets `handled`.

## PUT `/inbox/conversations/{id}/tag` (W)

Body `{ "tag": Tag }`. **200** returns `ConversationRow`, with `tagSource: "person"`. **422** for an unknown tag.

## POST `/inbox/conversations/{id}/answer` (W)

Body `{ "body": "plain text, 1–20000 chars" }`.

**201** returns `{ "message": Message, "conversation": ConversationRow }`. The conversation now has `handled: true`.

| Status | `detail` (exact wording may vary; tests match on key words) |
|---|---|
| 409 | "The mailbox this lead was emailed from has been removed." |
| 409 | "send1@… can't send right now (paused / failed connection test / no password saved). Fix it on Sending accounts." |
| 409 | "ana@acme.test is on the do-not-contact list (Unsubscribed, Master Inbox)." |
| 409 | "ana@acme.test is on the bounce list (5.1.1 …)." |
| 409 | "This conversation has no message from the lead to answer yet." |
| 502 | "send1@…'s mail server refused the answer: <server message>." |

In every refusal nothing is stored, and the browser keeps the text.

## POST `/inbox/conversations/{id}/forward` (W)

Body:

```json
{ "source": { "kind": "received" | "sent" | "answer", "id": "uuid" }, "to": "person@example.com", "note": "≤ 2000 chars" }
```

**201** returns `{ "message": Message }`, with `kind: "forward"`; `listed` is true when `to` is on the do-not-contact list.

| Status | Cause |
|---|---|
| 404 | The source isn't part of this conversation. |
| 409 | The mailbox is gone or can't send, with the same wording as answer. |
| 422 | `to` isn't one valid address. |
| 502 | SMTP refused. |

## POST `/inbox/conversations/{id}/unsubscribe` (W)

No body. **200**:

```json
{ "conversation": ConversationRow, "stopped": 2, "added": true }
```

- `stopped` is how many enrollments were stopped.
- `added` is false when the address was already on the list. The entry stays as it was (never downgraded).

## DELETE `/inbox/conversations/{id}/blacklist` (M)

**200** returns `{ "removed": 1 }`. It removes only the lead's email entries and leaves domain entries and the bounce list alone; stopped enrollments stay stopped. Sales get **403**.

## Unchanged endpoints

- `/own-sending/activity`, `/campaigns/*`, `/bounces`, `/exclusions`, `/unsubscribe/*`.
- Coldbrew's CheapSequencer Replies endpoints.
- `GET /exclusions` may now return `source: "master_inbox"`.
