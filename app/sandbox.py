"""Sandbox onboarding for panel uploads (demo convenience; post-evaluation, 2026-12-26).

A live upload from a vendor the demo world has never seen is HELD on D4.6 (vendor not in master) and/or D4.7 (PO not found). That is the
right decision, but it stops a visitor from seeing the rest of the pipeline on their own invoice. This adds the vendor and a PO + GRN that
match the invoice to the DEMO database only, marked 'sandbox, verified by reviewer', and the caller re-runs the full pipeline so every
defence still runs (duplicates, bank, 3-way match, arithmetic, grounding).

Guards: only for a run HELD for D4.6/D4.7 and nothing else (no fraud, bank, duplicate, arithmetic or read problem is ever cleared this
way); only with an invoice number, vendor name, total and line items read from the page; never in evaluation (eval builds its own DB from
data/master); everything is in the audit trail; 'Reset demo' rebuilds the demo DB from data/master, which removes all of it.
Later uploads from the same vendor are checked against the record created here, so a changed bank account freezes and a re-sent invoice
is caught as a duplicate.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from .db import DB
from .normalize import norm_id

ONLY = {"D4.6", "D4.7"}
LABEL = "sandbox, verified by reviewer"


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def eligibility(db: DB, run_id: str) -> dict:
    """Whether the 'add this vendor and PO to the demo records' button applies to this run, and why not."""
    r = db.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
    if not r or r.get("status") != "done":
        return dict(ok=False, why="run not finished")
    if r.get("superseded"):
        return dict(ok=False, why="run was re-checked already")
    if r.get("decision") != "HOLD" or r.get("freeze"):
        return dict(ok=False, why="only for a HOLD")
    failed = {x["rule_id"] for x in db.q("SELECT rule_id, severity FROM rule_results WHERE run_id=? AND passed=0 AND severity!='info'", (run_id,))}
    if not failed or not failed <= ONLY:
        return dict(ok=False, why="held for other reasons: " + ", ".join(sorted(failed - ONLY)) if failed - ONLY else "nothing to onboard")
    ext = (_j(r.get("result")) or {}).get("ext") or {}
    missing = [k for k in ("vendor_name", "invoice_number", "total") if not ext.get(k)] + ([] if ext.get("line_items") else ["line_items"])
    if missing:
        return dict(ok=False, why="not read from the page: " + ", ".join(missing))
    if ext.get("document_type") not in (None, "invoice"):
        return dict(ok=False, why="only for invoices")
    return dict(ok=True, failed=sorted(failed), vendor_known="D4.6" not in failed, po_known="D4.7" not in failed)


def _tax_rate(ext: dict) -> float:
    if ext.get("tax_rate") is not None:
        return float(ext["tax_rate"])
    brk = [b for b in ext.get("tax_breakdown") or [] if b.get("rate") is not None]
    if brk:
        return float(sum(b["rate"] for b in brk))
    sub, tax = ext.get("subtotal"), ext.get("tax_amount")
    return round(100 * tax / sub, 2) if sub and tax else 0.0


def onboard(db: DB, run_id: str, reviewer: str, today: date) -> dict:
    """Create the sandbox vendor (if D4.6) and PO + GRN (if D4.7) from the run's reading. The caller re-runs the pipeline."""
    el = eligibility(db, run_id)
    if not el["ok"]:
        raise ValueError(el["why"])
    from .pipeline import audit
    r = db.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
    ext = (_j(r["result"]) or {}).get("ext") or {}
    n = db.next_counter("sandbox")
    bank = ext.get("bank") or {}
    out = dict(run_id=run_id, label=LABEL)
    vid = r.get("vendor_id")
    if not el["vendor_known"]:
        vid = f"SBX{n:03d}"
        acct = norm_id(bank.get("account_number")) or None
        db.insert("vendors", dict(
            vendor_id=vid, entity_id=vid, legal_name=ext["vendor_name"], tax_id=ext.get("vendor_tax_id"), address=None,
            email_domain=(r.get("sender_email") or "").split("@")[-1].lower() or None, phone=None, bank_account=acct,
            ifsc=norm_id(bank.get("ifsc")) or None, swift=norm_id(bank.get("swift")) or None, bank_name=bank.get("bank_name"),
            bank_country=None, last_bank_change_date=None, bank_change_verified_by=LABEL, currency=ext.get("currency") or "INR",
            default_tax_rate=_tax_rate(ext), category="sandbox", industry="sandbox", invoice_prefix=None, payment_terms=ext.get("payment_terms"),
            state=(ext.get("vendor_tax_id") or "")[:2] if re.match(r"\d{2}", ext.get("vendor_tax_id") or "") else None,
            country=None, freelancer=0, split="sandbox"))
        out["vendor"] = dict(vendor_id=vid, name=ext["vendor_name"], tax_id=ext.get("vendor_tax_id"), bank_account=acct)
    if not el["po_known"]:
        po_id = (ext.get("po_number") or "").strip() or f"PO-SBX-{n:03d}"
        if db.q1("SELECT 1 FROM pos WHERE po_id=?", (po_id,)):
            po_id = f"{po_id}-SBX{n:03d}"
        rate = _tax_rate(ext)
        lines = ext["line_items"]
        po_total = round(sum(float(l.get("amount") or 0) for l in lines), 2)
        inv_d = ext.get("invoice_date") or str(today)
        po_d = min(inv_d, str(today))
        for k, l in enumerate(lines, 1):
            code = l.get("item_code") or f"SBX{n:03d}-{k}"
            qty = float(l.get("quantity") or 1)
            db.insert("pos", dict(po_id=po_id, po_date=po_d, vendor_id=vid, currency=ext.get("currency") or "INR", line_no=k, item_code=code,
                                  description=l.get("description"), qty=qty, unit_price=float(l.get("unit_price") or l.get("amount") or 0),
                                  tax_rate=l.get("tax_rate") if l.get("tax_rate") is not None else rate, amount=float(l.get("amount") or 0),
                                  po_total=po_total, owner_contact_id="C-PO1", status="open", qty_billed_to_date=0))
            db.insert("grn", dict(grn_id=f"GRN-SBX{n:03d}-{k}", po_id=po_id, line_no=k, item_code=code, qty_received=qty, received_date=po_d,
                                  received_by=LABEL))
        out["po"] = dict(po_id=po_id, lines=len(lines), po_total=po_total, grn=len(lines))
    audit(db, run_id, reviewer, "sandbox_onboard", dict(out, note="Demo convenience: vendor/PO added to the DEMO database only; never used in "
                                                         "evaluation; removed by Reset demo."))
    db.x("UPDATE runs SET human_decision=? WHERE run_id=?", (f"sandbox_onboard:{datetime.utcnow().isoformat(timespec='seconds')}", run_id))
    return out
