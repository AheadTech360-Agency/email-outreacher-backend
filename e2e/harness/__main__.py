"""e2e\\harness.cmd: the harness's command line (contracts/harness-cli.md).

    up       start everything and seed it          down    stop everything and delete its data
    status   what's running                        seed    write the seed set (idempotent)
    restart  api | web | gate | all, after a code change (data and containers keep running)
    reset    empty the data, then seed             tick    one send / read / warm pass at the test clock's time
    test     reset, then run the suites
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime

from harness import certs, fixtures, safety, services, settings
from harness.settings import FRONTEND, PORTS, STATE

EXIT_FAILED = 1
EXIT_BACKWARDS = 6
EXIT_NOT_RUNNING = 7


def _activated() -> dict[str, str]:
    """Load the harness settings into this process and check them (exit 3 if unsafe)."""
    try:
        values = settings.load()
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(EXIT_NOT_RUNNING) from exc
    safety.require(values)
    os.chdir(settings.E2E_DIR)
    settings.activate(values)
    return values


def cmd_status(_: argparse.Namespace) -> int:
    rows = services.status()
    for name, (ok, where) in rows.items():
        print(f"{name:12}: {'running' if ok else 'stopped':8} {where}")
    return 0 if all(ok for ok, _ in rows.values()) else EXIT_FAILED


def cmd_up(_: argparse.Namespace) -> int:
    rows = services.status()
    if all(ok for ok, _ in rows.values()):
        print("The harness is already running. Nothing changed.")
        cmd_status(_)
        return 0
    if any(ok for ok, _ in rows.values()):
        running = ", ".join(name for name, (ok, _) in rows.items() if ok)
        print(f"Part of the harness is running ({running}). Run e2e\\harness.cmd down, then up.", file=sys.stderr)
        return EXIT_FAILED

    services.docker_ready()
    services.ports_free(sorted(PORTS.values()))
    STATE.mkdir(parents=True, exist_ok=True)

    print("Starting the sign-in service and database (the first time downloads its images: a few minutes) ...")
    services.ensure_signing_key()
    services.supabase_start()
    supabase = services.supabase_status()
    if not supabase:
        services.fail(services.EXIT_NOT_READY, "The Supabase local stack started but doesn't report its status.")

    values = settings.build(supabase, certs.paths(STATE).bundle)
    certs.ensure_certs(STATE, values["HARNESS_KEYSTORE_PASSWORD"])
    settings.write_env(values)
    safety.require(values)
    os.chdir(settings.E2E_DIR)
    settings.activate(values)

    print("Starting the mail server ...")
    services.greenmail_start(fixtures.greenmail_users(values["HARNESS_MAILBOX_PASSWORD"]), values["HARNESS_KEYSTORE_PASSWORD"])
    from harness import mail

    def mail_ready() -> bool:
        try:
            with mail.connect(fixtures.MAILBOXES[0].address):
                return True
        except Exception:  # noqa: BLE001 - not up yet
            return False

    services.wait_ready("The mail server", mail_ready, 90)
    services.gate_start(values)

    print("Creating the database tables and test data ...")
    from harness import db, seed

    db.migrate()
    db.create_lead_intel_tables()
    seeded = seed.seed()

    print("Starting the API ...")
    services.api_start(values)
    print("Building and starting the dashboard (a minute or two) ...")
    services.web_build(values)
    services.web_start(values)

    print()
    cmd_status(_)
    print(f"\nSign in at http://localhost:{PORTS['web']}/config as {fixtures.MANAGER.email}"
          f" / {values['HARNESS_ACCOUNT_PASSWORD']}  (workspace {seeded['workspace_id']})")  # fmt: skip
    return 0


def cmd_down(_: argparse.Namespace) -> int:
    print("Stopping the dashboard and API ...")
    services.stop_own("web")
    services.stop_own("api")
    print("Stopping the mail server ...")
    services.stop_own("gate")
    services.greenmail_stop()
    print("Stopping the sign-in service and database (their data is deleted) ...")
    services.supabase_stop()
    shutil.rmtree(STATE, ignore_errors=True)
    shutil.rmtree(FRONTEND / ".next-e2e", ignore_errors=True)
    print("The harness is stopped and its data deleted.")
    return 0


def cmd_restart(args: argparse.Namespace) -> int:
    """Restart the harness's own processes after a code change: the API (backend code), the dashboard (frontend code,
    rebuilt) or the SMTP gate. Supabase and GreenMail keep running, and so does the data."""
    values = _activated()
    names = ["gate", "api", "web"] if args.what == "all" else [args.what]
    for name in names:
        print(f"Restarting the {'dashboard' if name == 'web' else 'SMTP gate' if name == 'gate' else 'API'} ...", flush=True)
        services.stop_own(name)
        services.wait_ready(f"The old {name} process to stop", lambda n=name: not services.port_in_use(
            PORTS["web" if n == "web" else "api" if n == "api" else "smtp_gate"]), 30)  # fmt: skip
        if name == "api":
            services.api_start(values)
        elif name == "gate":
            services.gate_start(values)
        else:
            services.web_build(values)
            services.web_start(values)
    cmd_status(args)
    return 0


def cmd_seed(_: argparse.Namespace) -> int:
    _activated()
    from harness import seed

    print(json.dumps(seed.seed()))
    return 0


def cmd_reset(_: argparse.Namespace) -> int:
    _activated()
    from harness import db, mail, seed
    from harness.clock import TestClock

    db.reset()
    mail.purge_all()
    TestClock().reset()
    print(json.dumps(seed.seed()))
    return 0


def _next_due():
    """The earliest next send of any active enrollment (harness database), or None."""
    import asyncio

    async def run():
        from sqlalchemy import text

        from database import get_engine

        try:
            async with get_engine().connect() as conn:
                return (await conn.execute(text(
                    "select min(next_run_at) from outreach.eo_enrollments where status = 'active' and next_run_at is not null"
                ))).scalar()  # fmt: skip
        finally:
            await get_engine().dispose()

    return asyncio.run(run())


def cmd_tick(args: argparse.Namespace) -> int:
    _activated()
    from harness import ticks
    from harness.clock import ClockWentBackwards, TestClock, parse_advance

    clock = TestClock()
    try:
        if args.now:
            when = clock.set(datetime.fromisoformat(args.now))
        elif args.advance:
            when = clock.set(clock.now + parse_advance(args.advance))
        elif args.due:
            due = _next_due()
            when = clock.set(max(clock.now, due)) if due else clock.catch_up()
        else:
            when = clock.catch_up()
    except ClockWentBackwards as exc:
        print(exc, file=sys.stderr)
        return EXIT_BACKWARDS
    summary = ticks.RUNNERS[args.kind](when)
    print(json.dumps(summary, default=str))
    return 0


def cmd_mail_link(args: argparse.Namespace) -> int:
    """The unsubscribe link in a mailbox's latest email (specs/002-sending-rules), as JSON on the last line: what the
    browser suite opens, the way a lead would from their inbox."""
    import re

    _activated()
    from harness import mail

    for msg in reversed(mail.messages(args.address)):
        if found := re.search(r"(https?://\S+/unsubscribe/[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", msg.get_content()):
            print(json.dumps({"url": found.group(1), "subject": msg["Subject"]}))
            return 0
    print(f"No email with an unsubscribe link in {args.address}.", file=sys.stderr)
    return EXIT_FAILED


def cmd_lead_says(args: argparse.Namespace) -> int:
    """A lead answers the latest email they got from a sending mailbox (specs/003-master-inbox): the message lands in
    that mailbox at the test clock's time and an inbox pass runs, as for the backend suite's lead_says. Prints the read
    pass's summary as JSON on the last line. kind: reply, interested, not_interested, quoted, out_of_office, unsubscribe."""
    _activated()
    from harness import fixtures, mail, ticks
    from harness.clock import TestClock

    builders = {"reply": fixtures.reply_from, "interested": fixtures.interested_reply, "not_interested": fixtures.not_interested_reply,
                "quoted": fixtures.quoted_reply, "out_of_office": fixtures.out_of_office_from, "unsubscribe": fixtures.unsubscribe_from}
    lead = fixtures.LEADS.get(args.lead)
    if lead is None or not lead.email:
        print(f"No seed lead {args.lead!r} with an email.", file=sys.stderr)
        return EXIT_FAILED
    got = [m for m in mail.messages(lead.email) if args.sender in (m["From"] or "")]
    if not got:
        print(f"{lead.email} has no email from {args.sender} to answer.", file=sys.stderr)
        return EXIT_FAILED
    clock = TestClock()
    clock.catch_up()
    now = clock.advance(minutes=1)  # an answer comes after the email it answers (a Date header only has whole seconds)
    subject = got[-1]["Subject"].removeprefix("Re: ")
    msg = builders[args.kind](lead.email, args.sender, subject, mail.message_id(got[-1]), now)
    mail.append_at(args.sender, "INBOX", msg, now)
    print(json.dumps(ticks.run_read(clock.advance(minutes=5)), default=str))
    return 0


def cmd_align_days(_: argparse.Namespace) -> int:
    """Analytics tests (specs/005-sending-analytics): move what the test clock stamped on a later UTC day back to the
    real today, where the API's day ranges look. Prints {"moved_days": n}."""
    _activated()
    from harness import db
    from harness.clock import TestClock

    clock = TestClock()
    clock.catch_up()
    print(json.dumps({"moved_days": db.align_days(clock.now.date())}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="e2e\\harness.cmd", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("up").set_defaults(func=cmd_up)
    sub.add_parser("down").set_defaults(func=cmd_down)
    sub.add_parser("status").set_defaults(func=cmd_status)
    restart = sub.add_parser("restart", help="restart the API, dashboard or SMTP gate after a code change")
    restart.add_argument("what", choices=["api", "web", "gate", "all"])
    restart.set_defaults(func=cmd_restart)
    sub.add_parser("seed").set_defaults(func=cmd_seed)
    sub.add_parser("reset").set_defaults(func=cmd_reset)
    tick = sub.add_parser("tick")
    tick.add_argument("kind", choices=["send", "read", "warm", "hooks"])
    when = tick.add_mutually_exclusive_group()
    when.add_argument("--now", help="ISO 8601 time with a timezone, e.g. 2026-11-26T10:00:00+00:00")
    when.add_argument("--advance", help="how far to move the clock first, e.g. 2d, 3h, 2d3h")
    when.add_argument("--due", action="store_true", help="move the clock to the next due send first (if it's later)")
    tick.set_defaults(func=cmd_tick)
    link = sub.add_parser("mail-link", help="the unsubscribe link in a mailbox's latest email")
    link.add_argument("address")
    link.set_defaults(func=cmd_mail_link)
    says = sub.add_parser("lead-says", help="a seed lead answers the latest email a sending mailbox sent them, then the inbox is read")
    says.add_argument("lead", help="seed lead key, e.g. lead1")
    says.add_argument("kind", nargs="?", default="reply",
                      choices=["reply", "interested", "not_interested", "quoted", "out_of_office", "unsubscribe"])
    says.add_argument("--sender", default="send1@coldbrew.test")
    says.set_defaults(func=cmd_lead_says)
    sub.add_parser("align-days", help="move what the test clock stamped on a later day back to today (analytics tests)").set_defaults(func=cmd_align_days)
    try:
        from harness import runner  # the `test` command (US6)

        runner.add_parser(sub)
    except ImportError:
        pass
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
