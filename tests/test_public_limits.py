"""Public-demo upload limits (PUBLIC_MODE=1): 10 MB, 5 per visitor per hour, 50 per day overall; off locally.
Serving only: the pipeline is replaced by a stub, so nothing is read or decided here."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import api, config, limits


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "_start", lambda data, name, sender: "run-stub")
    clock = Clock()
    monkeypatch.setattr(limits, "limiter", limits.UploadLimiter(clock=clock))
    return TestClient(api.app), clock


def _up(c, size=1000, ip="203.0.113.7"):
    return c.post("/api/process", files={"file": ("x.pdf", b"%" * size, "application/pdf")}, headers={"X-Forwarded-For": ip})


def test_public_mode_limits(client, monkeypatch):
    c, clock = client
    monkeypatch.setattr(config, "PUBLIC_MODE", True)

    # size: over 10 MB is refused, says demos still work, and does not use up an upload
    r = _up(c, size=10 * 1024 * 1024 + 1)
    assert r.status_code == 413 and "10 MB" in r.json()["detail"] and "demo invoices still run" in r.json()["detail"]

    # 5 per visitor per hour; the 6th is refused with a clear message
    assert all(_up(c).status_code == 200 for _ in range(5))
    r = _up(c)
    assert r.status_code == 429 and "5 live uploads for this hour" in r.json()["detail"] and "demo invoices still run" in r.json()["detail"]
    assert _up(c, ip="198.51.100.1").status_code == 200          # another visitor is not affected
    clock.t += 3601                                                # an hour later the first visitor may upload again
    assert _up(c).status_code == 200

    # 50 per day overall, across visitors (7 used so far)
    for i in range(43):
        assert _up(c, ip=f"10.0.{i // 4}.{i}").status_code == 200
    r = _up(c, ip="192.0.2.99")
    assert r.status_code == 429 and "50 live uploads for today" in r.json()["detail"]

    # the limits are reported to the UI (demo replays go through /api/demo/run and are never counted)
    assert c.get("/api/config").json()["upload_limits"] == {"per_ip_per_hour": 5, "per_day": 50, "max_mb": 10}


def test_limits_off_locally(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(config, "PUBLIC_MODE", False)
    assert all(_up(c).status_code == 200 for _ in range(60))      # no rate limit
    assert _up(c, size=12 * 1024 * 1024).status_code == 200      # 25 MB local cap
    assert _up(c, size=25 * 1024 * 1024 + 1).status_code == 413


def test_limits_from_env(monkeypatch):
    """UPLOAD_LIMIT_PER_HOUR / UPLOAD_LIMIT_PER_DAY / UPLOAD_MAX_MB set the caps; bad values fall back to 5 / 50 / 10."""
    import importlib
    try:
        monkeypatch.setenv("UPLOAD_LIMIT_PER_HOUR", "2")
        monkeypatch.setenv("UPLOAD_LIMIT_PER_DAY", "3")
        monkeypatch.setenv("UPLOAD_MAX_MB", "4")
        monkeypatch.setattr(config, "PUBLIC_MODE", True)
        m = importlib.reload(limits)
        assert m.limiter.status() == dict(per_ip_per_hour=2, per_day=3, max_mb=4)
        with pytest.raises(m.LimitError) as e:
            m.check_size(4 * 1024 * 1024 + 1)
        assert e.value.status == 413 and "4 MB" in e.value.message
        lim = m.UploadLimiter(clock=Clock())
        lim.take("a"), lim.take("a")
        with pytest.raises(m.LimitError):
            lim.take("a")                       # 3rd this hour for one visitor
        lim.take("b")
        with pytest.raises(m.LimitError):
            lim.take("c")                       # 4th today overall

        for k in ("UPLOAD_LIMIT_PER_HOUR", "UPLOAD_LIMIT_PER_DAY", "UPLOAD_MAX_MB"):
            monkeypatch.setenv(k, "zero" if k.endswith("HOUR") else "0")
        m = importlib.reload(limits)
        assert m.limiter.status() == dict(per_ip_per_hour=5, per_day=50, max_mb=10)
    finally:
        monkeypatch.undo()
        importlib.reload(limits)
