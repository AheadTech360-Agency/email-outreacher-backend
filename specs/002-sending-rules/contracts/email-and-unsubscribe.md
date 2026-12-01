# Contract: what an email looks like, and the unsubscribe pages

## Email (plain text, as today)

```text
From: Ava Brooks <send1@coldbrew.test>
To: Mia Lopez <lead1@leads.test>            ← name only when includeRecipientName is on and a name is known
Subject: Quick idea for Glow Med Spa
Message-ID: <…@coldbrew.test>
List-Unsubscribe: <https://APP/unsubscribe/TOKEN/one-click>, <mailto:send1@coldbrew.test?subject=unsubscribe>
List-Unsubscribe-Post: List-Unsubscribe=One-Click          ← only when the link is on for this email

Hi Mia, …

Ava Brooks
Growth, Coldbrew E2E

Unsubscribe: https://APP/unsubscribe/TOKEN                 ← only when the link is on for this email
```

- Link on for an email when `unsubscribeLink = all`, or `first` and it's step 1.
- With the link off, `List-Unsubscribe` is the mailto only (today's header) and there's no `List-Unsubscribe-Post`.
- `APP` = `APP_URL`, else the first `AUTHORIZED_URLS` entry (the frontend's public address).
- `TOKEN` = `base64url(enrollment id) "." base64url(HMAC-SHA256(key, enrollment id))[:22]` (research R9).

## Pages (frontend, public: added to `AuthGate`'s public paths)

| Request | Who | Result |
|---|---|---|
| `GET /unsubscribe/{token}` | the lead's browser, or a link scanner | Page: "Unsubscribe from these emails?" with an **Unsubscribe** button. Nothing recorded. |
| `POST /unsubscribe/{token}/one-click` (form body `List-Unsubscribe=One-Click`, or the page's button) | mail provider, or the page | Calls `POST /api/v1/unsubscribe/{token}` server-side. Valid → 200 and, for the page, "You're unsubscribed. You won't get more emails from us." Invalid → 404 / "This link isn't valid." |

- No sign-in, no cookies needed, works on the main app address (not the sending dashboard's).
- The page shows no lead name, email, company or campaign (FR-015).
- Allowed by `proxy.ts` because it's on the app's own authorized address and isn't an `/api/` call.
