# API Contract: Warm While Sending (Phase 6)

All endpoints are under `/api/v1`, with the existing sender guards. Fields are camelCase.

## PATCH `/senders/{id}/warm-while-sending` (new; Management and admins)

- **Body**: `{ "on": true }`.
- **200**: the `Sender`.
- Turning it on sets the ramp start when the mailbox has none.
- **403**: other roles. **404**: not in the workspace. **409**: the mailbox is in the warming pool (it warms anyway).

## POST `/senders`, PUT `/senders/{id}` (changed)

- **Body**: gains optional `warmWhileSending: boolean`.
- **Create**: omitted means off.
- **Edit**: omitted means unchanged.

## GET `/senders` (changed)

Each item gains `warmWhileSending: boolean`. For any mailbox that takes part in warm-up (warming, or sending with the
switch on), `warmupTargetToday` and `warmupStatus` are filled. Otherwise they are `0` and `null`, as before.

## GET `/senders/capacity` (changed)

Adds `warmupSentToday: number` and `warmupTarget: number`. Both are summed over connected sending mailboxes with the
switch on, and are 0 when there are none.

## GET `/senders/{id}/panel` (changed)

- A sending mailbox's `capacity` gains `warmup: { sent: number; target: number } | null`. It is null when the switch is
  off.
- `warmup` (the Warm-up tab) is filled for a sending mailbox with the switch on.
