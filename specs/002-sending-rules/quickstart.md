# Quickstart: Sending Rules (Phase 1)

For developers building or checking this feature on Windows. Everything runs in the Phase 0 harness
([e2e/README.md](../../e2e/README.md)); nothing touches the real database, mailboxes or Supabase project.

## Build loop (tests first, FR-033)

```bat
e2e\harness.cmd up                              :: harness with migration 0046 applied
e2e\harness.cmd test backend -k stop_rules      :: write a story's tests, watch them fail ...
e2e\harness.cmd test backend -k stop_rules      :: ... build it, watch them pass
e2e\harness.cmd test                            :: everything, Phase 0 suites included
```

After changing code, restart what serves it: `e2e\harness.cmd restart api` (backend), `restart web` (frontend, rebuilt) or `restart all`; data and containers keep running. A full `e2e\harness.cmd down` then `up` is only needed for a new mail-server mailbox
(`up` refuses to run over a partly running harness, and rebuilds `.next-e2e` each time). Tick-driven tests run the
engine in the test process itself, so backend engine changes are picked up by `test` without a restart; only the API
process (dashboard and API calls) needs one. 

## Try it by hand

1. `e2e\harness.cmd up`, then sign in at http://localhost:3100/config as `manager@coldbrew.test` (password printed).
2. **Sending accounts**: add `send1@coldbrew.test` (host `127.0.0.1`, SMTP 3465 SSL, IMAP 3993 SSL), give it the tag
   `batch-a`. For bounce tests use SMTP port **3466** (the harness's refusing gate).
3. **Campaigns → New**: in Settings pick tag `batch-a`, set Monday–Friday hours, a daily limit of 5, priority
   "Prioritize follow-ups", unsubscribe link on, company stop on. Add the seed leads, Start.
4. `e2e\harness.cmd tick send --due` sends the next one; open the lead's mail in GreenMail
   (http://127.0.0.1:8180) or with any IMAP client: the email ends with the unsubscribe link.
5. Open the link (http://localhost:3100/unsubscribe/…), click **Unsubscribe**; the lead shows as unsubscribed in the
   campaign and on **Lists → Blacklist** (source "Unsubscribe link"); Coldbrew's own Settings page shows it too.
6. Enroll `someone@bounce.test` into a campaign that sends through port 3466 and tick: it's on **Lists → Bounce list**.

## Lead fixtures added for this feature

| Address | For |
|---|---|
| `ana@acme.test`, `ben@acme.test`, `cy@acme.test` | company stop (same company domain) |
| `freelancer1@gmail.com`, `freelancer2@gmail.com` | free-mail domains are not a company (delivered only to GreenMail) |
| `nobody@bounce.test` | the gate answers 550 5.1.1 at send time |
| `slow@later.test` | the gate answers 451 4.2.0 (temporary) |
