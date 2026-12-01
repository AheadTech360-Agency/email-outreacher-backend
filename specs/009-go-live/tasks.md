---
description: "Task list for Go-Live Runbook (Phase 8)"
---

# Tasks: Go-Live Runbook (Phase 8)

Paths are relative to `C:\Users\RT\Desktop\Coldbrew\`. `BE` = `email-outreacher-backend-master/`.

Nothing here turns on live sending, sends email, or spends money. No commits or pushes.

- [X] T001 Write `specs/009-go-live/runbook.md`: prerequisites (DNS, mailboxes), backup, migrations, environment variables (with what each does), deploy (API, worker with beat, exactly one), the check, one mailbox, warm-up, dry run, the switch (by the user), the first day, the kill switch, rollback.
- [X] T002 [P] Write `e2e/backend/test_golive_check.py`, then see it fail. Run the check in a subprocess with the harness environment, and check:
  - the 13 named checks;
  - Migrations PASS, Sessions PASS and Vault PASS;
  - Webhooks over http FAIL, and exit code 1;
  - no value of API_SECRET, SUPABASE_SERVICE_ROLE_KEY or the harness passwords in the output.
- [X] T003 Write `BE/scripts/golive_check.py` (the plan's checks table, read-only), and check that T002 passes.
- [X] T004 Link the runbook from `BE/README.md` ("Deploy (Railway)").
- [X] T005 Run the harness once more if anything outside the script changed (it shouldn't). Write the PHR, and report.
