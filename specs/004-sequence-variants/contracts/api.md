# API Contract: Spintax, Variants and Subsequences (Phase 3)

## Common rules

Everything is under `/api/v1` on the protected router, with the same conventions as Phases 1–2: camelCase, `{"detail": "<sentence>"}` errors, and 403 for a role refusal.

**Role guards**:
- **R**: everyone who opens the sending dashboard.
- **M** (`require_manager`): Management and admins.

## Variants: inside the campaign body (M)

`POST /campaigns` and `PUT /campaigns/{id}` take each step with two optional fields:

```ts
type VariantIn = { letter: "A" | "B" | "C" | "D" | "E"; subject: string; body: string; weight: number; paused: boolean }
type StepIn = {
  delayDays: number; action: "email"; threadMode: "new" | "reply"; subject: string; body: string,
  split?: "equal" | "percent",            // default "equal"
  variants?: VariantIn[]                   // omitted or one: a plain step (subject/body above)
}
```

**Rules:**
- 2–5 variants; letters A, B, C… in order without gaps; at least one unpaused.
- With `percent`, the unpaused and paused weights sum to 100. With `equal`, weights are ignored.
- Every variant's subject and body pass the variable check and the spintax check.
- `steps[i].subject`/`body` are ignored when variants are given (variant A is mirrored in).

**Errors:**

| Status | `detail` |
|---|---|
| 422 | "Email 2, variant B: a { is never closed." |
| 422 | "Email 1: the split adds up to 90%, not 100%." |
| 422 | "Email 1 needs at least one variant that isn't paused." |
| 409 | "Pause it to edit steps, settings or mailboxes…" (Phase 1 lock; any variant change counts) |
| 409 | "Email 1, variant B was already sent to some leads. Pause it instead of removing it." |
| 422 | "LinkedIn and Instagram campaigns can't have variants, spintax or subsequences." |

`CampaignOut.steps[]` gains `split` and `variants: VariantOut[]`. A plain step has `[]`.

```ts
type VariantOut = VariantIn & { id: string; sent: number }
```

### `PATCH /campaigns/{id}/steps/{order}/variants/{letter}` (M)

Body: `{ "paused": boolean }`. **200** returns the step's `VariantOut[]`. This works while the campaign runs (FR-010). **422** if it would leave no unpaused variant.

## Spintax check (R, used by the editor)

### `POST /campaigns/spintax`

Body: `{ "text": string, "seed"?: number }`.

**200**:
```json
{ "valid": true, "error": null, "versions": 12, "sample": "Hello {{firstName}}, quick idea" }
```
or, when invalid:
```json
{ "valid": false, "error": "A { is never closed (at 'Hi {Ana|Ben').", "versions": 0, "sample": "" }
```

- `versions` is capped at 10,000; the UI shows "10,000+" at the cap.
- `sample` keeps the `{{variables}}`. The existing enrollment preview (`POST /enrollments/{id}/preview`) fills them for a real lead, and now spins too, so it shows one real version.

## Subsequences (R to read, M to change)

```ts
type SubsequenceIn = {
  name: string
  trigger: "tag" | "no_reply" | "phrase"
  tag?: "interested" | "not_interested" | "neutral" | "out_of_office"   // trigger "tag"
  aiTags?: boolean                                                       // trigger "tag"; default false
  phrase?: string                                                        // trigger "phrase", 2–100 chars
  continueOnReply?: boolean                                              // default false
  steps: { delayDays: number; body: string }[]                           // 1–5
}
type SubsequenceOut = SubsequenceIn & {
  id: string; status: "active" | "paused"; position: number
  stats: { started: number; active: number; completed: number; stopped: number }
}
```

| Method and path | Guard | Does | Errors |
|---|---|---|---|
| `GET /campaigns/{id}/subsequences` | R | `SubsequenceOut[]` in position order | |
| `POST /campaigns/{id}/subsequences` | M | 201 `SubsequenceOut` | 422 invalid; 409 campaign active (lock); 409 more than 10; 422 social campaign |
| `PUT /campaigns/{id}/subsequences/{sid}` | M | `SubsequenceOut` | 409 campaign active |
| `PATCH /campaigns/{id}/subsequences/{sid}/status` | M | `{ "status": "active" \| "paused" }`; works while running | |
| `DELETE /campaigns/{id}/subsequences/{sid}` | M | 204 | 409 "It has started for some leads. Pause it instead." |

## Labels on what already exists

| Where | Field | Meaning |
|---|---|---|
| `GET /own-sending/activity` rows | `variant: string \| null` | Only when the step has more than one variant |
| `GET /own-sending/activity` rows | `subsequence: string \| null` | The subsequence's name |
| `GET /inbox/conversations/{id}` `messages[]` (kind `sent`) | `variant`, `subsequence` | Same as Activity; `step` is the subsequence step's order when `subsequence` is set |
| `GET /campaigns/{id}` `stats` | `variants: { [stepOrder]: { [letter]: sent } }` | For US4 |

## Unchanged

Everything else stays as it is: Phase 1–2 endpoints, Coldbrew's CheapSequencer pages, and LinkedIn and Instagram campaign behaviour.
