# CheapSequencer reference (read-only walkthrough, 2026-11-25)

Source: a read-only look at app.cheapsequencer.com by a separate Claude session while the user was signed in
(PHR 004, 005). Nothing was saved there. "Not seen" means it wasn't on the screens that were read, not that the
feature is missing. Only text was read, so toggle states are unknown unless stated.

This is a **feature reference** for Coldbrew's own sending dashboard (`email-outreacher-master/app/config`,
backend own-sending). We match behaviour, not their look or branding.

## 1. Campaign settings

### Schedule configuration
- Timezone dropdown (seen: Central Time, GMT-06:00).
- Daily campaign limit, per campaign (seen 300/day). Helper text works out capacity from send delay, window and
  inbox count: "Your send delay allows about 151 per inbox per day over a 10h window (16 inboxes). Each inbox's own
  daily limit applies on top."
- Sending schedule: each weekday Mon–Sun has its own start/end time (all 8:00 AM–6:00 PM) and can be on or off.

### Campaign behavior
- Send delay (jitter): min 2m, max 5m. Randomizes the wait between two sends from the same inbox.
- Send priority: "Prioritize follow-ups (default)". Follow-ups are scheduled first; what is left of the limit goes to
  new leads. Only matters when more is due than the limit. Other option not seen (likely "new leads first").
- Toggle: include recipient name in the To field.
- Stop rules, three toggles: stop on reply, stop on bounce, stop on unsubscribe.
- Toggle: "Stop the rest of the company when a lead replies".
- Unsubscribe link: toggle; "Which emails" select (seen "Every email"); link text field. Applies to emails not yet sent.
- Editing is locked while Active: "Pause it to edit steps, settings, inboxes, or variables. You can still enrol leads
  and rename it while it runs." Header buttons: Pause, Save campaign.
- No text-only or tracking setting here. Plain text is per step. Opens/clicks are not tracked; no tracking domain.

## 2. Subsequences
- "Send a follow-up the moment a lead changes status, finishes the campaign, or replies with a phrase you choose.
  They reply in the same thread, from the same mailbox."
- Triggers: lead status change (e.g. interested), finished without reply, reply contains a chosen phrase.
- Contents of a subsequence: not seen.

## 3. Inboxes (email accounts)
- List columns: Mailbox, Inbox name (sender name), Status, Tags, Warmup status, Daily sending limit as used/limit.
  Buttons: Buy inboxes, Connect inbox, Filter. Row checkboxes (bulk actions likely, not seen).
- Side panel: email, name · provider, status badges. Tabs: Overview, Warmup, Deliverability (last two not seen).
- Overview, "Capacity today — resets at 00:00 UTC": Warmup x/30, Campaigns x/18, Total x/48 (separate limits, summed).
- Sending activity: today, yesterday, 7 days, 30 days, 30-day chart. Failed-send note ("3 failed send attempts in the
  last 30 days").
- Campaign outcomes (30 days): sent, first contacts, replies %, interested, out of office, bounces %, unsubscribes %.
- Warmup page per inbox: daily warmup limit, warmup status, warmup score.
- Signature per account (`{{sender_signature}}`); field not seen. Ramp-up, SMTP/IMAP form: not seen.
- Campaign → Email accounts tab: "Add by tag" (match any selected tag; inboxes tagged later join automatically) plus
  individually selected inboxes. Columns: Email, Tags, Status, Outbound/day.

## 4. Blacklist and bounce list
- Blacklist / do-not-contact: entries are an email address or a domain, with Reason (e.g. Unsubscribe), Source
  (e.g. "Unsubscribe link", "Reply classification") and Created. Added automatically from one-click unsubscribes and
  replies classified as unsubscribe; also by hand. "Remove from blacklist" from the inbox thread.
- Bounce list (separate): "Campaigns never send to or enroll them." Columns: Email, Lead link, Source ("Campaign
  bounce"), Campaign, Added. Added automatically on bounce; manual add possible. CSV import: not seen.

## 5. Master inbox
- Views: Smart, Non-warmup, All. Filters: unread only, archived.
- Row: sender, message count, tag badge, date, subject, snippet. Tags: Interested, Not interested, Neutral,
  Unsubscribe, Out of office.
- Thread header: mailbox · campaign. Actions: Unsubscribe, Mark unread, Archive, Forward (per message),
  Remove from blacklist, Reply. Assign / changing a tag: not seen.

## 6. Analytics
- Dashboard: tabs Dashboard / Campaigns / Tags; ranges 7/14/30 days (UTC). Summary: Contacted, Sent, Replies
  (% of contacted), Interested (% of replies), Bounced (% of sent). Chart: replies per day (replies, interested).
  Campaigns table: Campaign, Status, Sent, Replies, Interested, Bounced, Complete %.
- Campaigns list: Campaign, Status, Steps, Inboxes, Daily limit, Sends, Replies, Bounce rate, Complete %, Created by.
- Campaign analytics (7d / 30d / all time): tiles Enrolled, Contacted, Sent, Delivered, Bounced %, Unsubscribed,
  Replied %, Interested %, Not interested %, Out of office, Queued. Daily stacked bars of those outcomes. Email
  outcomes share. Delivery split per step and variant. Reply breakdown (OOO not counted as replies). Variant
  comparison. Sends by hour of day (campaign timezone). By step (expand to variants). By sending mailbox (+ provider).
- Campaign leads tab: Lead, Lead status, Campaign status, Progress ("0 of 5 sent / Next: Step 1"), Next send,
  Last sent, Security gateway. Statuses: New, Bounced, Unsubscribed, Failed (+ reason, e.g. mailbox not connected).
- "Needs attention" tab exists; contents not seen.

## 7. Sequence editor
- Steps list: Initial email, Wait N days, Follow-up #1, … Summary like "5 emails · ~15-day span". Delays in days.
- Per step: description, Variables, Preview template, threading (reply to previous / new thread; follow-up subject
  `Re: {{email_1_subject}}`), Plain text toggle (strips formatting).
- Spintax `{Hi|Hello}`. `{{sender_signature}}` appended by default if left out.
- A/B variants per step (A, B, …) with delivery split; editor UI not seen.

## 8. Settings
- Nav: Profile, Security, Workspace, Custom fields, Team, API, Webhooks, Billing.
- Security: change password; active sessions (device, browser, OS, IP, last active) with sign out and "sign out all
  other sessions". 2FA not seen.
- Workspace: name; "WarmUp filter code" (unique code to recognise warm-up mail; old codes stay valid); role; delete
  workspace; multiple workspaces switched from the sidebar.
- Team, API keys, Webhooks, Custom fields: pages exist, contents not seen.

## Observed in the user's account (2026-11-25)
- All 16 inboxes Paused, warmup "Needs Review"; some leads Failed with "sending mailbox isn't connected".
- Opening Master Inbox auto-selected the first thread (it may have been marked read).
