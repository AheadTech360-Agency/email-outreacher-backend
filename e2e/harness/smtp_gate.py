"""The SMTP gate (specs/002-sending-rules research R14): a mail server that refuses chosen recipients at send time.

GreenMail accepts every recipient, so it can't show what happens when a receiving server says no. Mailboxes that a
bounce test uses send through this gate instead (127.0.0.1:3466, SMTPS with the harness's test certificate, AUTH with
the harness mailbox password). It answers, at RCPT time:

    …@bounce.test   550 5.1.1  (permanent: the address doesn't exist)
    …@later.test    451 4.2.0  (temporary: try again later)

and relays everything else, unchanged, to GreenMail's local SMTP (127.0.0.1:3025). It never relays anywhere else.

Run by the harness (`up` starts it, `down` stops it):  python -m harness.smtp_gate
"""

import asyncio
import os
import smtplib
import ssl
import sys
import time
import warnings

from aiosmtpd.controller import Controller

# aiosmtpd warns that AUTH doesn't require STARTTLS; here the whole connection is already TLS (implicit, SMTPS).
warnings.filterwarnings("ignore", message="Requiring AUTH while not requiring TLS")
from aiosmtpd.smtp import AuthResult, LoginPassword

from harness.settings import PORTS, STATE

GATE_HOST = "127.0.0.1"
RELAY = ("127.0.0.1", PORTS["smtp"])  # GreenMail, and only GreenMail
REFUSE = {
    "@bounce.test": "550 5.1.1 The email account that you tried to reach does not exist",
    "@later.test": "451 4.2.0 Try again later",
}


def refusal(address: str) -> str | None:
    """The gate's answer for a recipient it refuses, or None to accept it."""
    a = address.strip().lower()
    return next((answer for suffix, answer in REFUSE.items() if a.endswith(suffix)), None)


class Gate:
    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):  # noqa: N802 - aiosmtpd's hook name
        if answer := refusal(address):
            return answer
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):  # noqa: N802
        content = envelope.original_content or envelope.content

        def relay() -> None:
            with smtplib.SMTP(*RELAY, timeout=20) as smtp:
                smtp.sendmail(envelope.mail_from, envelope.rcpt_tos, content)

        try:
            await asyncio.to_thread(relay)
        except Exception as exc:  # noqa: BLE001 - tell the client, like a real server would
            return f"451 4.3.0 Relay to the harness mail server failed ({exc.__class__.__name__})"
        return "250 2.0.0 Message accepted"


def _authenticator(password: str):
    def check(server, session, envelope, mechanism, auth_data) -> AuthResult:
        ok = isinstance(auth_data, LoginPassword) and auth_data.password.decode(errors="replace") == password
        return AuthResult(success=ok, handled=False)

    return check


def tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(STATE / "certs" / "server.pem", STATE / "certs" / "server-key.pem")
    return ctx


def controller(password: str) -> Controller:
    # Implicit TLS (SMTPS), like GreenMail's 3465. The connection is already encrypted, so AUTH doesn't wait for STARTTLS.
    return Controller(Gate(), hostname=GATE_HOST, port=PORTS["smtp_gate"], ssl_context=tls_context(),
                      authenticator=_authenticator(password), auth_required=True, auth_require_tls=False,
                      server_hostname="localhost", ready_timeout=15)  # fmt: skip


def main() -> int:
    password = os.environ.get("HARNESS_MAILBOX_PASSWORD")
    if not password:
        print("HARNESS_MAILBOX_PASSWORD isn't set: start the gate through e2e\\harness.cmd up.", file=sys.stderr)
        return 2
    gate = controller(password)
    gate.start()
    print(f"SMTP gate on {GATE_HOST}:{PORTS['smtp_gate']}, relaying to {RELAY[0]}:{RELAY[1]}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        gate.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
