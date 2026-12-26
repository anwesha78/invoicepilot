"""Upload limits for the public demo (PUBLIC_MODE=1). Serving only: no decision logic lives here.

Live uploads spend the free-tier LLM quota, so on the public Space they are capped (each set by an env var, read at start-up):
  * file size  : UPLOAD_MAX_MB, default 10 MB
  * per visitor: UPLOAD_LIMIT_PER_HOUR, default 5 uploads per rolling hour (by client IP)
  * overall    : UPLOAD_LIMIT_PER_DAY, default 50 uploads per calendar day (IST)
A missing, non-numeric or non-positive value falls back to the default.
Demo runs (/api/demo/run/...) replay recorded answers, spend no quota and are never limited. Locally (PUBLIC_MODE unset) only
the general 25 MB size cap applies.

Counters are in memory (one uvicorn worker on the Space), so a restart resets them; that errs towards allowing uploads, and
the overall cap still bounds quota use per day of uptime. The client IP is the first X-Forwarded-For entry (the Space sits
behind a proxy); a visitor who forges that header can get round the per-visitor cap but not the overall one.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from . import config

IST = timezone(timedelta(hours=5, minutes=30))


def _env_int(name: str, default: int) -> int:
    try:
        v = int(os.getenv(name, "").strip())
    except ValueError:
        return default
    return v if v > 0 else default


MAX_MB_PUBLIC = _env_int("UPLOAD_MAX_MB", 10)
MAX_BYTES_PUBLIC = MAX_MB_PUBLIC * 1024 * 1024
MAX_BYTES_LOCAL = 25 * 1024 * 1024
PER_IP_PER_HOUR = _env_int("UPLOAD_LIMIT_PER_HOUR", 5)
PER_DAY = _env_int("UPLOAD_LIMIT_PER_DAY", 50)
DEMO_NOTE = "The 16 demo invoices still run: they replay recorded answers and are not limited."


class LimitError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def max_bytes() -> int:
    return MAX_BYTES_PUBLIC if config.PUBLIC_MODE else MAX_BYTES_LOCAL


def check_size(n: int) -> None:
    cap = max_bytes()
    if n > cap:
        where = "on the public demo " if config.PUBLIC_MODE else ""
        raise LimitError(413, f"This file is {n / 1048576:.1f} MB; uploads {where}are limited to {cap // 1048576} MB. "
                              + (DEMO_NOTE if config.PUBLIC_MODE else ""))


class UploadLimiter:
    def __init__(self, per_ip_per_hour: int = PER_IP_PER_HOUR, per_day: int = PER_DAY, clock=time.time):
        self.per_ip, self.per_day, self.clock = per_ip_per_hour, per_day, clock
        self._ip: dict[str, deque] = {}
        self._day, self._day_n = None, 0
        self._lock = threading.Lock()

    def take(self, ip: str) -> None:
        """Count one upload for `ip`, or raise LimitError(429) without counting it."""
        now = self.clock()
        today = datetime.fromtimestamp(now, IST).date()
        with self._lock:
            if self._day != today:
                self._day, self._day_n = today, 0
            q = self._ip.setdefault(ip, deque())
            while q and q[0] <= now - 3600:
                q.popleft()
            if self._day_n >= self.per_day:
                raise LimitError(429, f"The public demo has reached its limit of {self.per_day} live uploads for today; "
                                      f"it resets at midnight IST. {DEMO_NOTE}")
            if len(q) >= self.per_ip:
                wait = max(1, int((q[0] + 3600 - now) // 60) + 1)
                raise LimitError(429, f"You have used your {self.per_ip} live uploads for this hour; try again in about {wait} min. "
                                      f"{DEMO_NOTE}")
            q.append(now)
            self._day_n += 1

    def status(self) -> dict:
        return dict(per_ip_per_hour=self.per_ip, per_day=self.per_day, max_mb=max_bytes() // 1048576)


limiter = UploadLimiter()


def client_ip(headers, client_host: str | None) -> str:
    xff = headers.get("x-forwarded-for") or ""
    first = xff.split(",")[0].strip()
    return first or client_host or "unknown"
