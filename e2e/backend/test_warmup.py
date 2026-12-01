"""US4, FR-019: warming mailboxes trade warm-up email within their daily target, rescue it from spam, and reply to
their share. (That the inbox reader never mistakes warm-up mail for a lead's answer is in test_inbound.py.)

The warmer spreads a day's sends over the day's remaining ticks, so hourly ticks from 18:00 to 23:00 UTC always reach
the target exactly: in the last ticks the chance of sending becomes 1 (services.warmup.send_now)."""

from datetime import UTC, datetime, time, timedelta

from conftest import add_sender, query
from harness import mail
from harness.ticks import run_warm, run_warm_engage, run_warm_send

WARM1, WARM2 = "warm1@coldbrew.test", "warm2@coldbrew.test"


def _is_warmup(msg) -> bool:
    return msg["X-Coldbrew-Warmup"] is not None or any("warmup" in k.lower().replace("-", "") for k in msg.keys())


def _tomorrow_at(clock, at: time):
    return clock.set(datetime.combine((clock.now + timedelta(days=1)).date(), at, UTC))


def _sent_by(address: str) -> int:
    return query("select count(*) as n from outreach.eo_warmup_messages w join outreach.eo_sender_accounts a "
                 "on a.id = w.from_account_id where a.from_email = :e and w.status = 'sent'", e=address)[0]["n"]  # fmt: skip


def test_warming_mailboxes_trade_mail_within_their_daily_target(api, clock) -> None:
    for box in (WARM1, WARM2):
        add_sender(api, box, pool="warming", warmup_daily_target=3, warmup_reply_percent=0)
    _tomorrow_at(clock, time(18, 0))
    for _ in range(6):  # 18:00 … 23:00, hourly
        run_warm(clock.now, tick_minutes=60)
        clock.advance(hours=1)

    for sender, receiver in ((WARM1, WARM2), (WARM2, WARM1)):
        assert _sent_by(sender) == 3, sender
        received = [m for m in mail.messages(receiver) if _is_warmup(m) and sender in (m["From"] or "")]
        assert len(received) == 3, receiver
    # Every warm-up email was opened by the mailbox that got it.
    assert query("select count(*) as n from outreach.eo_warmup_messages where opened_at is null")[0]["n"] == 0


def test_warm_up_mail_in_spam_is_moved_to_the_inbox(api, clock) -> None:
    for box in (WARM1, WARM2):
        add_sender(api, box, pool="warming", warmup_daily_target=3, warmup_reply_percent=0)
    _tomorrow_at(clock, time(23, 0))  # last hour: each mailbox sends at once
    assert run_warm_send(clock.now, tick_minutes=60)["sent"] == 2

    moved = mail.move(WARM2, _is_warmup, "INBOX", "Junk")
    assert moved == 1
    engaged = run_warm_engage(clock.advance(minutes=5))
    assert engaged["rescued"] == 1 and engaged["opened"] == 2

    assert [m for m in mail.messages(WARM2, "Junk") if _is_warmup(m)] == []
    assert len([m for m in mail.messages(WARM2) if _is_warmup(m)]) == 1
    row = query("select w.landed_in, w.rescued_from_spam from outreach.eo_warmup_messages w join outreach.eo_sender_accounts a "
                "on a.id = w.to_account_id where a.from_email = :e", e=WARM2)[0]  # fmt: skip
    assert (row["landed_in"], row["rescued_from_spam"]) == ("spam", True)


def test_a_mailbox_replies_to_its_share_in_the_same_thread(api, clock) -> None:
    for box in (WARM1, WARM2):
        add_sender(api, box, pool="warming", warmup_daily_target=3, warmup_reply_percent=100)
    _tomorrow_at(clock, time(23, 0))
    run_warm_send(clock.now, tick_minutes=60)
    engaged = run_warm_engage(clock.advance(minutes=5))
    assert engaged["replied"] == 2  # each answered the one it got

    original = next(m for m in mail.messages(WARM2) if _is_warmup(m) and not (m["Subject"] or "").lower().startswith("re:"))
    reply = mail.wait_for(WARM1, lambda m: m["In-Reply-To"] == original["Message-ID"], what="the warm-up reply")
    assert reply["Subject"] == f"Re: {original['Subject']}"
