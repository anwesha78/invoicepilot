"""Real email - ONLY to the test inbox. Pluggable transport: Brevo or Resend over HTTPS (works where SMTP ports are
blocked, e.g. Hugging Face Spaces), Gmail SMTP, or log (in-app outbox only; the outbox records every message regardless). Every contact maps to a plus-address on GMAIL_ADDRESS; any other
recipient is refused by the allow-list guard. Credentials come from .env and are never logged."""
from __future__ import annotations

import smtplib

import httpx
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


def transport() -> str:
    m = config.EMAIL_MODE
    if m == "auto":
        if config.BREVO_API_KEY:
            return "brevo"
        if config.RESEND_API_KEY:
            return "resend"
        if config.GMAIL_APP_PASSWORD:
            return "smtp"
        return "log"
    return m if m in ("brevo", "resend", "smtp", "log") else "log"


def send(to: str, subject: str, body: str, enabled: bool = True) -> tuple[str, str, str | None]:
    """Returns (status, transport, error). status: sent | logged | blocked | failed.
    The allow-list guard runs before any transport; errors never contain credentials."""
    if not allowed(to):
        return "blocked", "guard", f"recipient {to!r} is not on the test-inbox allow-list"
    t = transport()
    if not enabled or t == "log":
        return "logged", "outbox-only", None
    if t == "brevo":
        return _brevo(to, subject, body)
    if t == "resend":
        return _resend(to, subject, body)
    return _smtp(to, subject, body)


def _http(name, url, headers, payload):
    try:
        r = httpx.post(url, headers=headers, json=payload, timeout=20)
    except Exception as e:  # noqa: BLE001
        return "failed", name, type(e).__name__
    if r.status_code < 300:
        return "sent", name, None
    try:
        msg = str(r.json().get("message") or r.json().get("code") or "")[:160]
    except Exception:  # noqa: BLE001
        msg = ""
    return "failed", name, f"HTTP {r.status_code} {msg}".strip()


def _brevo(to, subject, body):
    if not config.BREVO_API_KEY:
        return "failed", "brevo", "BREVO_API_KEY not set"
    return _http("brevo-api", "https://api.brevo.com/v3/smtp/email",
                 {"api-key": config.BREVO_API_KEY, "accept": "application/json"},
                 {"sender": {"name": "InvoicePilot", "email": config.GMAIL_ADDRESS}, "to": [{"email": to}],
                  "subject": subject, "textContent": body})


def _resend(to, subject, body):
    if not config.RESEND_API_KEY:
        return "failed", "resend", "RESEND_API_KEY not set"
    return _http("resend-api", "https://api.resend.com/emails", {"Authorization": f"Bearer {config.RESEND_API_KEY}"},
                 {"from": config.RESEND_FROM, "to": [to], "subject": subject, "text": body})


def _smtp(to, subject, body):
    if not config.GMAIL_APP_PASSWORD:
        return "failed", "gmail-smtp", "GMAIL_APP_PASSWORD not set"
    msg = EmailMessage()
    msg["From"] = f"InvoicePilot <{config.GMAIL_ADDRESS}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    err = None
    for port in (587, 465):            # STARTTLS first; implicit TLS as fallback (some networks drop one of them)
        try:
            if port == 465:
                s = smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20)
            else:
                s = smtplib.SMTP("smtp.gmail.com", 587, timeout=20)
                s.ehlo()
                s.starttls(context=ssl.create_default_context())
                s.ehlo()
            with s:
                s.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
                s.send_message(msg)
            return "sent", f"gmail-smtp:{port}", None
        except smtplib.SMTPAuthenticationError as e:   # wrong app password: do not retry, never echo credentials
            return "failed", "gmail-smtp", f"SMTPAuthenticationError {e.smtp_code}"
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
    return "failed", "gmail-smtp", err
