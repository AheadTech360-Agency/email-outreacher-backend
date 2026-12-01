# Email Contract: Answers and Forwards from the Master Inbox

These are the emails that reach a mailbox. Harness tests read them back from GreenMail and assert every line marked **MUST**.

## Answer (to the lead)

| Header / part | Rule |
|---|---|
| Envelope + `From` | **MUST** be the enrollment's mailbox: `From: <from_name or persona name> <send1@…>`, sent through *that* mailbox's SMTP login. Never another mailbox, even if it's paused and others aren't. |
| `To` | the lead's address, with the lead's name when known (as Phase 1 `to_name`) |
| `Subject` | **MUST** be `reply_subject(<lead's latest message subject>)`: `Re: <subject>`, with no doubled `Re:` |
| `In-Reply-To` | **MUST** equal the Message-ID of the lead's latest received message in the conversation |
| `References` | **MUST** contain the campaign's first Message-ID (`enrollment.thread_message_id`) and end with the lead's latest Message-ID |
| `Message-ID` | new, `@<mailbox domain>`; stored in `eo_inbox_messages.message_id` |
| `List-Unsubscribe` | mailto only (as every Coldbrew email). **No** `List-Unsubscribe-Post`, no unsubscribe link in the body |
| Body | plain text: the person's text, a blank line, then the mailbox persona's signature (when set). No tracking pixel or link rewriting (tracking stays off) |

### When the lead answers back

The answer's Message-ID is in the lead's `In-Reply-To` and `References`. `_match` finds it in `eo_inbox_messages`, so the new reply joins the same conversation, and the stop trigger and tagging apply as for any reply.

## Forward (to any address)

| Header / part | Rule |
|---|---|
| `From` | **MUST** be the conversation's mailbox |
| `To` | the given address |
| `Subject` | `Fwd: <original subject>` |
| `In-Reply-To` / `References` | none: a forward is a new thread |
| Body | the note (if any) and a blank line, then the block below |

The forwarded block:

```
---------- Forwarded message ----------
From: Ana Diaz <ana@acme.test>
Date: Thu, 26 Nov 2026 10:04:00 +0000
Subject: Re: Quick question
To: send1@coldbrew.test

<full text; for messages recorded before this feature, the snippet and "(Full text wasn't kept.)">
```

Forwards are not marked or tracked, and they count toward the mailbox's daily usage.
