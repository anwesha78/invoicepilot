"""Mailer allow-list guard + resolve flows (offline: EMAIL_MODE forced to log, temp DB)."""
import json
from datetime import date, datetime, timedelta

import pytest

from app import config, mailer, resolve
from app.db import init_db


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GMAIL_ADDRESS", "tester@gmail.com")
    monkeypatch.setattr(config, "EMAIL_MODE", "log")
    return init_db(tmp_path / "t.db")


class O:
    send_email = False
    today = date(2026, 12, 21)


def test_plus_address_and_guard(db):
    a = mailer.address_for("controller")
    assert a == "tester+controller@gmail.com"
    assert mailer.allowed(a) and mailer.allowed("tester@gmail.com")
    assert mailer.allowed("tester+vendor.t01@gmail.com")
    for bad in ["ceo@realcompany.com", "tester@evil.com", "someone+tester@gmail.com", "", "no-at-sign"]:
        assert not mailer.allowed(bad)
        assert mailer.send(bad, "s", "b")[0] == "blocked"


def test_send_logged_not_smtp_in_log_mode(db):
    st, transport, err = mailer.send(mailer.address_for("ap"), "s", "b", enabled=True)
    assert (st, transport, err) == ("logged", "outbox-only", None)


def test_notify_goes_to_outbox_with_ack(db):
    n = resolve.notify(db, "R1", "fraud_alert", resolve.contact(db, "finance_controller"), "subj", "body", O(), needs_ack=True)
    row = db.q1("SELECT * FROM notifications WHERE notif_id=?", (n["notif_id"],))
    assert row["to_email"].startswith("tester+controller@") and row["needs_ack"] == 1 and row["ack_token"]
    assert not resolve.ack(db, n["notif_id"], "wrong")
    assert resolve.ack(db, n["notif_id"], row["ack_token"])


def test_vendor_contact_is_master_not_invoice(db):
    v = db.q1("SELECT vendor_id FROM vendors LIMIT 1")["vendor_id"]
    c = resolve.contact(db, vendor_id=v)
    assert c["alias"].startswith("vendor.") and c["role"] == "vendor"


def test_fraud_escalates_after_24h_and_vendor_reminder_after_3d(db):
    resolve.notify(db, "R2", "fraud_alert", resolve.contact(db, "finance_controller"), "s", "b", O(), needs_ack=True)
    v = db.q1("SELECT vendor_id FROM vendors LIMIT 1")["vendor_id"]
    resolve.notify(db, "R3", "vendor_request", resolve.contact(db, vendor_id=v), "need info", "b", O())
    assert resolve.run_followups(db, O()) == []
    resolve.advance_clock(db, 25)
    out = resolve.run_followups(db, O())
    assert [x["kind"] for x in out] == ["fraud_escalation"]
    resolve.advance_clock(db, 48)
    out = resolve.run_followups(db, O())
    assert [x["kind"] for x in out] == ["vendor_reminder"]
    assert resolve.run_followups(db, O()) == []      # no repeat


def test_schedule_uses_discount_terms():
    when, disc, why = resolve._schedule(dict(invoice_date="2026-12-15", payment_terms="2/10 Net 30"), {}, 1000.0, date(2026, 12, 21))
    assert when == "2026-12-25" and disc == 20.0
    when, disc, _ = resolve._schedule(dict(invoice_date="2026-11-01", payment_terms="2/10 Net 30"), {}, 1000.0, date(2026, 12, 21))
    assert disc == 0.0 and when == "2026-12-21"     # overdue -> pay today, no discount


def test_grn_watch_auto_release(db):
    po = db.q1("SELECT po_id, line_no FROM pos LIMIT 1")
    v = db.q1("SELECT vendor_id FROM pos WHERE po_id=?", (po["po_id"],))
    db.insert("runs", dict(run_id="R9", vendor_id=v["vendor_id"], result=json.dumps(dict(ext=dict(currency="INR", invoice_date="2026-12-20")))))
    db.insert("watches", dict(watch_id="W1", run_id="R9", po_id=po["po_id"], line_no=po["line_no"], kind="grn", qty_needed=5, held_amount=500,
                              held_tax=90, currency="INR", status="open", created_at=datetime.utcnow().isoformat()))
    assert resolve.record_grn(db, po["po_id"], po["line_no"], 3) == []
    out = resolve.record_grn(db, po["po_id"], po["line_no"], 5)
    assert out and db.q1("SELECT status FROM watches WHERE watch_id='W1'")["status"] == "released"
    assert db.q1("SELECT amount FROM payments WHERE kind='release'")["amount"] == 590
