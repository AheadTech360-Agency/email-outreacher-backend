# Data Model: Sending Analytics (Phase 4)

Phase 4 stores **nothing new**. Every number is derived from what Phases 1–3 record (research R1, R2).

## Migration `0050_eo_analytics_indexes` (after `0049`)

These are indexes only. The migration is reversible: the downgrade drops them with `if_exists`.

| Index | Table | Columns | Serves |
|---|---|---|---|
| `eo_step_runs_workspace_ran_idx` | `eo_step_runs` | `(workspace_id, ran_at)` | Sent, Bounced, Contacted, daily and hourly charts |
| `eo_inbound_events_workspace_received_idx` | `eo_inbound_events` | `(workspace_id, received_at)` | Replied, Out of office, Unsubscribed, daily replies |
| `eo_exclusions_sequence_created_idx` | `eo_exclusions` | `(sequence_id, created_at)` | Unsubscribed per campaign |

## Derived shapes (what the API returns)

### Totals (one scope, one range)

| Field | Meaning (spec FR-004) |
|---|---|
| `contacted` | distinct leads with a Sent run |
| `sent` | runs `sent` + `bounced` (campaign steps and subsequence emails) |
| `bounced` | runs `bounced` + `sent` runs a later bounce notice points at |
| `delivered` | `sent − bounced` |
| `replied` | distinct leads with a real reply |
| `interested`, `notInterested` | replied leads whose conversation's current tag is that tag |
| `outOfOffice` | distinct leads with an auto-reply |
| `unsubscribed` | distinct leads unsubscribed (exclusion with the lead, or an unsubscribe event) |
| `answeredFromInbox` | answers sent from the Master Inbox (not part of `sent`) |
| `enrolled`, `queued`, `finished` | campaign scope only (see FR-004) |

### Day row

| Field | Meaning |
|---|---|
| `day` | the UTC date |
| `sent` | emails sent that day |
| `replied` | real replies that day (events, not leads; a lead replying twice on two days counts on both) |
| `interested` | that day's replies whose conversation is now Interested |
| `bounced` | bounced that day |
| `unsubscribed` | unsubscribes that day |

### Hour row

| Field | Meaning |
|---|---|
| `hour` | 0–23, in the campaign's time zone |
| `sent` | emails sent in that hour |

### Step row (campaign)

| Field | Meaning |
|---|---|
| `kind` | `step` or `subsequence` |
| `order` | the step order, or the subsequence's position |
| `label` | "Email 1" or the subsequence's name |
| `sent`, `delivered`, `bounced`, `replied` | replies attributed by research R3 |

### Variant row (campaign, per step with variants)

| Field | Meaning |
|---|---|
| `letter` | A–E |
| `paused` | whether the variant is paused |
| `sent`, `delivered`, `replied`, `interested` | the variant's counts |

### Subsequence row

| Field | Meaning |
|---|---|
| `name` | the subsequence's name |
| `started`, `active`, `completed` | runs by status |
| `stopped` | stopped runs, broken down by `stop_reason` |
| `sent` | emails the subsequence sent |
| `repliedAfter` | leads who replied after the run started, the trigger excluded |

### Mailbox row

| Field | Meaning |
|---|---|
| `mailbox` | the sending mailbox |
| `provider` | its provider |
| `sent`, `bounced`, `replied` | replies by the mailbox that sent the attributed email |

### Tag row

| Field | Meaning |
|---|---|
| `tag` | the conversation's tag |
| `campaignId` | the campaign, or null for the overall row |
| `person`, `ai` | conversations by who set the tag |
| `total` | `person + ai` |

## Unchanged

Every Phase 1–3 table and column. The campaign list's existing `stats` keeps its lead-based fields; the new `analytics` block sits beside it (research R7).
