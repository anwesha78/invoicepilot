"""Real email via Gmail SMTP - ONLY to the test inbox. Every contact maps to a plus-address on GMAIL_ADDRESS; any other
recipient is refused by the allow-list guard. Credentials come from .env and are never logged."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from . import config


def _parts():
    addr = (config.GMAIL_ADDRESS or "").strip().lower()
    if "@" not in addr:
        return None, None
    local, domain = addr.split("@", 1)
    return local.split("+", 1)[0], domain


def address_for(alias: str) -> str:
    local, domain = _parts()
    if not local:
        return f"{alias}@outbox.invalid"
    return f"{local}+{alias}@{domain}"


def allowed(to: str) -> bool:
    local, domain = _parts()
    if not local or "@" not in (to or ""):
        return False
    l2, d2 = to.strip().lower().split("@", 1)
    return d2 == domain and l2.split("+", 1)[0] == local


def send(to: str, subject: str, body: str, enabled: bool = True) -> tuple[str, str, str | None]:
    """Returns (status, transport, error). status: sent | logged | blocked | failed."""
    if not allowed(to):
        return "blocked", "guard", f"recipient {to!r} is not on the test-inbox allow-list"
    if not enabled or config.EMAIL_MODE != "smtp" or not config.GMAIL_APP_PASSWORD:
        return "logged", "outbox-only", None
    msg = EmailMessage()
    msg["From"] = f"InvoicePilot <{config.GMAIL_ADDRESS}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20) as s:
            s.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
            s.send_message(msg)
        return "sent", "gmail-smtp", None
    except Exception as e:  # never include credentials in the error
        return "failed", "gmail-smtp", type(e).__name__
