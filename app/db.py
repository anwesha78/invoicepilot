"""SQLite storage: master data (seeded from CSV) + runtime tables. One file per environment (demo / eval)."""
from __future__ import annotations

import csv
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .config import MASTER_DIR

SCHEMA = """
CREATE TABLE vendors(vendor_id TEXT PRIMARY KEY, entity_id TEXT, legal_name TEXT, tax_id TEXT, address TEXT, email_domain TEXT, phone TEXT,
  bank_account TEXT, ifsc TEXT, swift TEXT, bank_name TEXT, bank_country TEXT, last_bank_change_date TEXT, bank_change_verified_by TEXT,
  currency TEXT, default_tax_rate REAL, category TEXT, industry TEXT, invoice_prefix TEXT, payment_terms TEXT, state TEXT, country TEXT,
  freelancer INTEGER, split TEXT);
CREATE TABLE pos(po_id TEXT, po_date TEXT, vendor_id TEXT, currency TEXT, line_no INTEGER, item_code TEXT, description TEXT,
  qty REAL, unit_price REAL, tax_rate REAL, amount REAL, po_total REAL, owner_contact_id TEXT, status TEXT, qty_billed_to_date REAL,
  PRIMARY KEY(po_id, line_no));
CREATE TABLE po_amendments(amendment_id TEXT PRIMARY KEY, po_id TEXT, line_no INTEGER, field TEXT, old_value REAL, new_value REAL,
  approved_by TEXT, approved_date TEXT, reason TEXT);
CREATE TABLE grn(grn_id TEXT PRIMARY KEY, po_id TEXT, line_no INTEGER, item_code TEXT, qty_received REAL, received_date TEXT, received_by TEXT);
CREATE TABLE paid_invoices(id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id TEXT, invoice_no TEXT, invoice_date TEXT, po_id TEXT, amount REAL,
  currency TEXT, payment_ref TEXT, paid_date TEXT, bank_account TEXT, sha256 TEXT, phash TEXT, fingerprint TEXT, billing_period TEXT);
CREATE TABLE contracts(contract_id TEXT PRIMARY KEY, vendor_id TEXT, po_id TEXT, description TEXT, billing_cycle TEXT, amount REAL,
  start_date TEXT, end_date TEXT, invoice_prefix TEXT);
CREATE TABLE contacts(contact_id TEXT PRIMARY KEY, role TEXT, name TEXT, alias TEXT, phone TEXT, vendor_id TEXT);
CREATE TABLE employees(employee_id TEXT PRIMARY KEY, name TEXT, bank_account TEXT, ifsc TEXT);

CREATE TABLE runs(run_id TEXT PRIMARY KEY, created_at TEXT, filename TEXT, stored_path TEXT, view_pdf TEXT, sha256 TEXT, phash TEXT,
  sender_email TEXT, demo_case TEXT, input_type TEXT, status TEXT, decision TEXT, freeze INTEGER DEFAULT 0, reason TEXT,
  vendor_id TEXT, vendor_name TEXT, invoice_no TEXT, invoice_no_norm TEXT, internal_ref TEXT, po_id TEXT, po_inferred INTEGER DEFAULT 0,
  currency TEXT, total REAL, payable REAL, held REAL, fingerprint TEXT, invoice_date TEXT, billing_period TEXT,
  timings TEXT, cost_usd REAL, llm_cached INTEGER, result TEXT, superseded INTEGER DEFAULT 0, human_decision TEXT);
CREATE TABLE run_events(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, stage TEXT, status TEXT, ms REAL, data TEXT);
CREATE TABLE rule_results(run_id TEXT, rule_id TEXT, defence TEXT, name TEXT, passed INTEGER, severity TEXT, message TEXT, evidence TEXT);
CREATE TABLE payments(payment_id TEXT PRIMARY KEY, run_id TEXT, vendor_id TEXT, vendor_name TEXT, invoice_no TEXT, account TEXT,
  ifsc TEXT, swift TEXT, amount REAL, currency TEXT, discount REAL, scheduled_date TEXT, status TEXT, kind TEXT, created_at TEXT, note TEXT,
  fingerprint TEXT, invoice_no_norm TEXT);
CREATE TABLE gl_entries(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, account TEXT, debit REAL, credit REAL, currency TEXT, memo TEXT);
CREATE TABLE po_billing(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, po_id TEXT, line_no INTEGER, qty REAL, amount REAL, created_at TEXT);
CREATE TABLE watches(watch_id TEXT PRIMARY KEY, run_id TEXT, po_id TEXT, line_no INTEGER, item_code TEXT, kind TEXT, qty_needed REAL,
  held_amount REAL, held_tax REAL, currency TEXT, status TEXT, created_at TEXT, resolved_at TEXT, note TEXT);
CREATE TABLE credit_notes(id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id TEXT, run_id TEXT, watch_id TEXT, amount REAL, created_at TEXT);
CREATE TABLE notifications(notif_id TEXT PRIMARY KEY, run_id TEXT, kind TEXT, to_role TEXT, to_name TEXT, to_email TEXT, subject TEXT,
  body TEXT, status TEXT, transport TEXT, error TEXT, created_at TEXT, sent_at TEXT, acked_at TEXT, resolved_at TEXT, ack_token TEXT,
  followup_of TEXT, needs_ack INTEGER DEFAULT 0);
CREATE TABLE tasks(task_id TEXT PRIMARY KEY, run_id TEXT, type TEXT, title TEXT, assignee_role TEXT, assignee_name TEXT, phone TEXT,
  script TEXT, status TEXT, created_at TEXT, due_at TEXT, resolved_at TEXT, escalated_at TEXT, data TEXT);
CREATE TABLE reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, action TEXT, edits TEXT, seconds REAL, reviewer TEXT, created_at TEXT);
CREATE TABLE audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, run_id TEXT, actor TEXT, event TEXT, data TEXT);
CREATE TABLE vendor_bank_changes(id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id TEXT, old_account TEXT, new_account TEXT, old_ifsc TEXT,
  new_ifsc TEXT, run_id TEXT, confirmed_by TEXT, created_at TEXT);
CREATE TABLE sim_clock(id INTEGER PRIMARY KEY CHECK(id=1), offset_hours REAL);
CREATE TABLE digest(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, created_at TEXT, sent INTEGER DEFAULT 0);
CREATE TABLE counters(name TEXT PRIMARY KEY, value INTEGER);
INSERT INTO sim_clock VALUES(1, 0);
"""

NUMERIC = {"default_tax_rate", "qty", "unit_price", "tax_rate", "amount", "po_total", "qty_billed_to_date", "old_value", "new_value",
           "qty_received", "line_no", "freelancer"}

_locks: dict[str, threading.Lock] = {}


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        _locks.setdefault(self.path, threading.Lock())

    @property
    def lock(self):
        return _locks[self.path]

    def conn(self):
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        # switching to WAL needs a moment with no other connection; right after a demo reset (a fresh DB file) a parallel
        # request can hold it, and the busy timeout does not cover this pragma. WAL is persistent, so retry briefly, then go on.
        for i in range(20):
            try:
                c.execute("PRAGMA journal_mode=WAL")
                break
            except sqlite3.OperationalError:
                time.sleep(0.05 * (i + 1))
        return c

    @contextmanager
    def tx(self):
        with self.lock:
            c = self.conn()
            try:
                yield c
                c.commit()
            finally:
                c.close()

    def q(self, sql, args=()) -> list[dict]:
        c = self.conn()
        try:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    def q1(self, sql, args=()) -> dict | None:
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.tx() as c:
            c.execute(sql, args)

    def insert(self, table: str, row: dict):
        row = {k: (json.dumps(v, default=str) if isinstance(v, (dict, list)) else v) for k, v in row.items()}
        cols = ",".join(row)
        with self.tx() as c:
            c.execute(f"INSERT INTO {table}({cols}) VALUES({','.join('?' * len(row))})", list(row.values()))

    def next_counter(self, name: str) -> int:
        with self.tx() as c:
            r = c.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()
            v = (r[0] if r else 0) + 1
            c.execute("INSERT OR REPLACE INTO counters VALUES(?,?)", (name, v))
            return v


def init_db(path: Path | str, master_dir: Path = MASTER_DIR, extra_dirs: list[Path] | None = None) -> DB:
    """Load data/master; then append rows from each extra_dirs folder (an eval split's own master_extra/: dev extension, test v2)."""
    p = Path(path)
    for suf in ("", "-wal", "-shm", "-journal"):
        Path(str(p) + suf).unlink(missing_ok=True)
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p))
    c.executescript(SCHEMA)
    for table in ("vendors", "pos", "po_amendments", "grn", "paid_invoices", "contracts", "contacts", "employees"):
        for d in [master_dir] + list(extra_dirs or []):
            if not (d / f"{table}.csv").exists():
                continue
            with open(d / f"{table}.csv") as f:
                rows = list(csv.DictReader(f))
            if not rows:
                continue
            cols = list(rows[0].keys())
            vals = [[(float(r[k]) if (k in NUMERIC and r[k] != "") else r[k]) for k in cols] for r in rows]
            c.executemany(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
    c.commit()
    c.close()
    return DB(p)


def snapshot_copy(src: Path | str, dst: Path | str) -> DB:
    """Fast clean copy of an initialised DB (used by eval: fresh state per case)."""
    s = sqlite3.connect(str(src))
    for suf in ("", "-wal", "-shm"):
        Path(str(dst) + suf).unlink(missing_ok=True)
    d = sqlite3.connect(str(dst))
    s.backup(d)
    s.close()
    d.close()
    return DB(dst)
