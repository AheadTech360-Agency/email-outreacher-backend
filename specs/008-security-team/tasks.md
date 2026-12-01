---
description: "Task list for Security and Team (Phase 7)"
---

# Tasks: Security and Team (Phase 7)

**Input**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/api.md](./contracts/api.md), [quickstart.md](./quickstart.md)

**Tests**: required. Each story's backend tests come first, are seen failing, and assert exact outcomes.

Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`, `FE` = `email-outreacher-master/`.

## Ground rules

- Only the caller's own sessions. Secrets are shown once and never readable after.
- Keys only read. Webhooks never block sending or reading.
- No new packages. CheapSequencer stays untouched. No commits or pushes.
- Short runs; never edit backend code during a harness run; restart after changes.

---

## Phase 1: Setup & Foundational

- [X] T001 [P] Write `e2e/backend/test_migration_0053.py` (the three tables exist, downgrade 0052 / upgrade keeps data), then see it fail.
- [X] T002 Write `BE/migrations/versions/0053_eo_security_team.py` and the models (`WebhookEndpoint`, `WebhookDelivery`, `ApiKey`) in `BE/models.py`. Check that T001 passes.
- [X] T003 [P] Write `BE/tests/test_webhook_signing.py` (sign then verify round-trip with `services.webhooks.verify`; retry waits 1m, 5m, 30m, 2h, 6h and then failed at the 6th attempt; the URL rule: https ok, http refused unless allowed, localhost and private IPs refused) and `BE/tests/test_api_key_format.py` (`cbk_` prefix, 8-character prefix stored, sha256 hash, verify). See them fail.
- [X] T004 Write `BE/services/webhooks_out.py` (`sign`, `next_wait`, `check_url`, `emit`, `deliver_due`) and `BE/services/api_keys.py` (`new_key`, `hash_key`, `find`). Add `WEBHOOKS_ALLOW_HTTP` to `BE/config.py`. Check that T003 passes.
- [X] T005 Add to the harness:
  - `e2e/harness/hook_receiver.py`: a threaded HTTP server on a free port, recording requests to `.state/hooks.jsonl`, failing the first N on request;
  - its start and stop in `up`/`down`;
  - `hooks-url` and `tick hooks [--advance]` in `__main__.py`, and `run_hooks` in `ticks.py`;
  - `WEBHOOKS_ALLOW_HTTP=1` in the harness API environment;
  - `conftest.py` helpers: `hooks_received()`, `hooks_fail_next(n)`, `hooks_reset()`.

## Phase 2: US1 - Sessions (P1) 🎯

- [X] T006 [US1] Write `e2e/backend/test_sessions.py`, then see it fail:
  - two password sign-ins of `manager@` give 2 sessions;
  - `GET /me/sessions` from A shows 2, with A current, device and IP filled;
  - `DELETE` B, and B's next request gets 401 "signed out" while A still works;
  - 3 sessions and sign-out-others leave 1, and the others get 401;
  - `DELETE` of another person's session gives 404;
  - deleting the current one gives 409.
- [X] T007 [US1] `BE/services/auth.py`: add `TokenClaims.session_id`. `BE/dependencies.py`: in `get_current_user`, after the cache, refuse when the token's session no longer exists (a permission error counts as unknown, logged). `BE/services/sessions.py`: list, end one and end the others (own rows). `BE/routers/security.py`: the `/me/sessions` routes. Mount it in `BE/main.py`. Restart, and check that T006 passes.

## Phase 3: US2 - Webhooks (P1)

- [X] T008 [US2] Write `e2e/backend/test_webhooks_out.py`, then see it fail:
  - **Roles**: Sales and Management are refused (403).
  - **Create**: the admin adds the receiver's URL for reply and unsubscribe, and gets the secret once. `GET /webhooks` never shows it, and the database holds only a Vault id.
  - **Events**: a campaign sends to lead1–lead3. lead1 replies, lead2 unsubscribes, lead3 is tagged Interested (not subscribed). After `run_hooks`, the receiver has exactly 2 messages (reply, unsubscribe) with the right lead, campaign and mailbox, and the signatures verify.
  - **Retries**: the receiver fails 2 times, then `run_hooks` advancing 1 m and 5 m delivers on attempt 3. The deliveries list shows the attempts and codes.
  - **Pause**: paused means none are sent.
  - **Rotate**: the new secret signs the next message.
  - **Test**: a test event arrives.
  - **Bad URL**: `http://10.0.0.1` is refused with 422 when http isn't allowed (unit-level, see T003).
- [X] T009 [US2] Add `emit(...)` calls:
  - `BE/services/own_sending.py` `read_inboxes`: reply, bounce, unsubscribe, auto_reply → out_of_office;
  - `BE/services/inbox.py`: `set_tag` and the AI tag path when the tag becomes interested, and `unsubscribe`;
  - `BE/routers/unsubscribe.py`: unsubscribe.

  Add the webhook prefix to `BE/services/vault.py`. Add the `/webhooks` routes in `BE/routers/security.py`. Add the `own-webhooks` beat task (`BE/celery_app.py`, `tasks.py`, `jobs.py`). Restart, and check that T008 passes.

## Phase 4: US3 - API keys (P2)

- [X] T010 [US3] Write `e2e/backend/test_api_keys.py`, then see it fail:
  - **Admin**: creates a key (shown once). The list shows the prefix and never the key, and the database holds only the hash.
  - **Reads**: `/external/campaigns` equals the dashboard's `/campaigns` analytics totals for the same campaign. Analytics and mailboxes match too.
  - **No changes**: POST, PATCH and DELETE to `/external/...` give 405. The key on a protected route gives 401.
  - **Scope**: another workspace's campaign gives 404.
  - **Revoked**: 401.
  - **Rate**: the 61st request in a minute gives 429.
  - **Roles**: Sales can't create a key (403).
- [X] T011 [US3] Add `require_api_key` in `BE/dependencies.py`, `BE/routers/external.py` (GET only), and the `/api-keys` routes in `BE/routers/security.py`. Mount `external` in `BE/main.py`. Restart, and check that T010 passes.

## Phase 5: US4 - Team (P2)

- [X] T012 [US4] Write `e2e/backend/test_team.py`, then see it fail:
  - `GET /team` for Sales lists the workspace's members (manager, sales) with role and status;
  - the admin adds Pat as Sales in the workspace (`POST /users`), and Pat is in `/team`;
  - the admin changes Pat to Management, then deactivates Pat, and `/team` follows;
  - Management's `POST /users` gives 403;
  - the admin's own role change gives 409.
- [X] T013 [US4] Add `GET /team` in `BE/routers/security.py`. Restart, and check that T012 passes.

## Phase 6: Dashboard

- [X] T014 [P] Write `e2e/browser/tests/security-team.spec.ts`:
  - **Security**: two sessions; sign out the other, and that browser context is sent to sign-in.
  - **Team**: the admin adds a Sales person. A manager sees no controls.
  - **Webhooks**: the admin adds an endpoint and sees the secret once, then sees deliveries.
  - **API**: the admin creates a key, sees it once, then sees the prefix only.
- [X] T015 Build the FE parts:
  - `lib/config-api.ts`: types and calls;
  - `components/config/security/{sessions,team,api-keys,webhooks}.tsx`;
  - tabs in `app/config/settings/page.tsx`.

  The admin-only tabs are hidden from others. Run `restart web`, and check that T014 passes.

## Phase 7: Polish

- [X] T016 [P] Backend unit `pytest` (baseline plus new), and FE `node --test`, `tsc` and `eslint`.
- [X] T017 [P] Review the changed files (CheapSequencer untouched; list the sign-in touches).
- [X] T018 [P] Update `e2e/README.md` (receiver, `tick hooks`) and `quickstart.md`.
- [X] T019 Run the affected harness files, then one full `test all`. Record it in `research.md`. Ask the user to keep the lid open.
- [X] T020 Write the implementation PHR, and report SC-001…SC-005 with an ADR suggestion for the per-request session check.

## Dependencies

- T001 → T002. T003 → T004. T005 before T008.
- US1 (T006 → T007) is independent of US2–US4.
- US2 needs T004 and T005. US3 needs T004.
- `BE/routers/security.py` is edited in this order: T007, T009, T011, T013.
- `BE/dependencies.py`: T007, then T011.
- FE after the backend stories. T019 then T020 last.
