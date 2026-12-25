"""Resolve + act. Runs only AFTER every check and the decision. Uses trusted internal data only (vendor master, PO, GRN, contacts).

Creates: payment-ready records, GL entries, PO billing, watches (auto-release on GRN / credit note), notifications (real email to the
test inbox only, via mailer's allow-list) and tasks. Also: follow-ups on a simulated clock, human actions, reset-demo.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
from datetime import date, datetime, timedelta

from . import config, mailer
from .corrections import discount_terms, due_from_terms
from .db import DB, init_db, snapshot_copy
from .fmt import money as fmoney, regroup
from .explain import _clean as tidy
from .normalize import money, parse_date


# ------------------------------------------------------------------------------------------ clock
def now(db: DB) -> datetime:
    r = db.q1("SELECT offset_hours FROM sim_clock WHERE id=1")
    return datetime.utcnow() + timedelta(hours=(r or {}).get("offset_hours") or 0)


def advance_clock(db: DB, hours: float) -> datetime:
    db.x("UPDATE sim_clock SET offset_hours=COALESCE(offset_hours,0)+? WHERE id=1", (hours,))
    return now(db)


def _ts(db):
    return now(db).isoformat(timespec="seconds")


# ------------------------------------------------------------------------------------------ people
def contact(db: DB, role: str | None = None, vendor_id: str | None = None, contact_id: str | None = None) -> dict:
    if contact_id:
        c = db.q1("SELECT * FROM contacts WHERE contact_id=?", (contact_id,))
        if c:
            return c
    if vendor_id:
        c = db.q1("SELECT * FROM contacts WHERE role='vendor' AND vendor_id=?", (vendor_id,))
        if c:
            return c
        v = db.q1("SELECT legal_name, phone FROM vendors WHERE vendor_id=?", (vendor_id,)) or {}
        return dict(contact_id=None, role="vendor", name=f"Accounts team, {v.get('legal_name', vendor_id)}", alias=f"vendor.{vendor_id.lower()}",
                    phone=v.get("phone"), vendor_id=vendor_id)
    c = db.q1("SELECT * FROM contacts WHERE role=? ORDER BY contact_id", (role,))
    return c or dict(contact_id=None, role=role, name=role, alias=role.replace("_", ""), phone=None)


def po_owner(db: DB, po_id: str | None) -> dict:
    r = db.q1("SELECT owner_contact_id FROM pos WHERE po_id=? LIMIT 1", (po_id,)) if po_id else None
    return contact(db, role="po_owner", contact_id=(r or {}).get("owner_contact_id"))


# ------------------------------------------------------------------------------------------ outbox
def notify(db: DB, run_id, kind, who: dict, subject, body, opts=None, needs_ack=False, followup_of=None) -> dict:
    nid = f"N-{db.next_counter('notif'):05d}"
    to = mailer.address_for(who["alias"])
    token = secrets.token_urlsafe(12) if needs_ack else None
    if needs_ack:
        body += f"\n\nAcknowledge: {config.PUBLIC_BASE_URL.rstrip('/')}/api/ack/{nid}/{token}"
    body += f"\n\n-- InvoicePilot (automated; run {run_id}). Test inbox only."
    status, transport, err = mailer.send(to, subject, body, enabled=bool(opts and opts.send_email))
    ts = _ts(db)
    row = dict(notif_id=nid, run_id=run_id, kind=kind, to_role=who.get("role"), to_name=who.get("name"), to_email=to, subject=subject, body=body,
               status=status, transport=transport, error=err, created_at=ts, sent_at=ts if status == "sent" else None, ack_token=token,
               followup_of=followup_of, needs_ack=int(needs_ack))
    db.insert("notifications", row)
    return dict(notif_id=nid, kind=kind, to=who.get("name"), to_email=to, subject=subject, status=status)


def task(db: DB, run_id, type_, title, who: dict, due_hours=24, script=None, data=None) -> dict:
    tid = f"T-{db.next_counter('task'):05d}"
    n = now(db)
    db.insert("tasks", dict(task_id=tid, run_id=run_id, type=type_, title=title, assignee_role=who.get("role"), assignee_name=who.get("name"),
                            phone=who.get("phone"), script=script, status="open", created_at=n.isoformat(timespec="seconds"),
                            due_at=(n + timedelta(hours=due_hours)).isoformat(timespec="seconds"), data=data or {}))
    return dict(task_id=tid, type=type_, title=title, assignee=who.get("name"))


def _audit(db, run_id, actor, event, data):
    db.insert("audit_log", dict(ts=_ts(db), run_id=run_id, actor=actor, event=event, data=data))


# ------------------------------------------------------------------------------------------ money
def _schedule(ext: dict, vendor: dict, amount: float, today: date) -> tuple[str, float, str]:
    terms = ext.get("payment_terms") or (vendor or {}).get("payment_terms") or "Net 30"
    inv_d = parse_date(ext.get("invoice_date")) or today
    disc = discount_terms(terms)
    if disc:
        pct, days = disc
        last = inv_d + timedelta(days=days)
        if last >= today:
            return last.isoformat(), money(amount * pct / 100), f"early-payment discount {pct:g}% if paid by {last} ({terms})"
    due = parse_date(ext.get("due_date") or due_from_terms(ext.get("invoice_date"), terms)) or (today + timedelta(days=30))
    return max(due, today).isoformat(), 0.0, f"due date per terms '{terms}'"


def _gl(db, run_id, ext, vendor, net, tax, memo):
    cur = ext.get("currency") or "INR"
    cat = (vendor or {}).get("category") or "goods"
    exp = config.GL["expense_services"] if "serv" in cat.lower() else config.GL["expense_goods"]
    taxacct = config.GL["input_gst"] if cur == "INR" else config.GL["input_vat"]
    rows = [(exp, money(net), 0.0)]
    if tax > 0.005:
        rows.append((taxacct, money(tax), 0.0))
    rows.append((config.GL["ap"], 0.0, money(net + tax)))
    for acct, dr, cr in rows:
        db.insert("gl_entries", dict(run_id=run_id, account=acct, debit=dr, credit=cr, currency=cur, memo=memo))
    return [dict(account=a, debit=d, credit=c) for a, d, c in rows]


def _payment(db, run_id, vendor, ext, amount, today, status="ready", kind="invoice", note="", inv=None):
    pid = f"PAY-{db.next_counter('payment'):05d}"
    when, disc, why = _schedule(ext, vendor, amount, today)
    bank = ext.get("bank") or {}
    db.insert("payments", dict(payment_id=pid, run_id=run_id, vendor_id=(vendor or {}).get("vendor_id"), vendor_name=(vendor or {}).get("legal_name"),
                               invoice_no=ext.get("invoice_number") or (inv or {}).get("internal_ref"),
                               account=(vendor or {}).get("bank_account") if status != "frozen" else bank.get("account_number"),
                               ifsc=(vendor or {}).get("ifsc"), swift=(vendor or {}).get("swift"), amount=money(amount - disc), currency=ext.get("currency"),
                               discount=disc, scheduled_date=when, status=status, kind=kind, created_at=_ts(db), note=(note + " " + why).strip(),
                               fingerprint=(inv or {}).get("fingerprint"), invoice_no_norm=(inv or {}).get("invoice_no_norm")))
    return dict(payment_id=pid, amount=money(amount - disc), discount=disc, scheduled_date=when, status=status, account_source="vendor master (verified)")


def _po_consumed(db, po_id) -> float:
    lines = db.q("SELECT line_no, qty, unit_price, qty_billed_to_date FROM pos WHERE po_id=?", (po_id,))
    total = sum(float(l["qty"]) * float(l["unit_price"]) for l in lines) or 1.0
    billed = sum(float(l["qty_billed_to_date"] or 0) * float(l["unit_price"]) for l in lines)
    rt = db.q1("SELECT COALESCE(SUM(amount),0) a FROM po_billing WHERE po_id=?", (po_id,))["a"]
    return min(999.0, 100 * (billed + rt) / total)


# ------------------------------------------------------------------------------------------ main entry
def resolve(db: DB, run_id, ctx, inv, dec, s1, s2, s3, opts) -> dict:
    ext, v = inv["ext"], ctx.vendor
    today = opts.today
    vid = v["vendor_id"] if v else None
    cur = ext.get("currency") or ""
    inv["invoice_no_norm"] = (db.q1("SELECT invoice_no_norm FROM runs WHERE run_id=?", (run_id,)) or {}).get("invoice_no_norm")
    ref = ext.get("invoice_number") or inv.get("internal_ref") or run_id
    out = dict(payments=[], gl=[], watches=[], notifications=[], tasks=[], po_update=None)
    D, K = dec["decision"], dec["kind"]

    if D == "APPROVED" and K == "CREDIT_NOTE":
        amt = abs(ext.get("total") or 0)
        db.insert("credit_notes", dict(vendor_id=vid, run_id=run_id, amount=amt, created_at=_ts(db)))
        out["credit_note"] = dict(amount=amt)
        out["released"] = release_on_credit_note(db, vid, amt, opts)
        db.insert("digest", dict(run_id=run_id, created_at=_ts(db)))
    elif D in ("APPROVED", "PARTIAL"):
        if s3.get("applicable"):
            net, tax = s3["payable_net"], s3["payable_tax"]
        else:
            tax = ext.get("tax_amount") or 0.0
            net = (ext.get("total") or 0) - tax
        p = _payment(db, run_id, v, ext, net + tax, today, inv=inv,
                     note="PO inferred by PO finder." if ctx.po_source == "inferred" else "")
        out["payments"].append(p)
        out["gl"] = _gl(db, run_id, ext, v, net, tax, f"{v['legal_name'] if v else ''} {ref}")
        if ctx.po_id:
            for ln in s3.get("lines") or []:
                if ln.get("po_line") and ln.get("payable_qty", 0) > 0:
                    db.insert("po_billing", dict(run_id=run_id, po_id=ctx.po_id, line_no=ln["po_line"], qty=ln["payable_qty"], amount=ln["payable_net"],
                                                 created_at=_ts(db)))
            out["po_update"] = dict(po_id=ctx.po_id, consumed_pct=round(_po_consumed(db, ctx.po_id), 1))
        db.insert("digest", dict(run_id=run_id, created_at=_ts(db)))
        if D == "PARTIAL":
            _partial_actions(db, run_id, ctx, ext, s3, ref, cur, opts, out)
    elif D == "REJECTED" and K == "DUPLICATE":
        o = s1.get("original") or {}
        paid = f"was paid on {o.get('paid_date')} (payment ref {o.get('payment_ref')})" if o.get("paid_date") else f"is already in our payment run ({o.get('pay_status', 'queued')})"
        if vid:
            out["notifications"].append(notify(db, run_id, "duplicate_vendor_reply", contact(db, vendor_id=vid),
                f"Invoice {ref}: already paid / already received",
                f"Dear {v['legal_name']},\n\nWe received invoice {ref} for {fmoney(ext.get('total') or 0, cur)}. It duplicates invoice "
                f"{o.get('invoice_no')} which {paid}. We have not processed it again.\n\nIf this is a genuinely new charge, please reply with a new invoice "
                f"number and the reason.\n\nAccounts Payable", opts))
        out["notifications"].append(notify(db, run_id, "duplicate_ap_sidebyside", contact(db, "ap"), f"[Duplicate blocked] {ref} vs {o.get('invoice_no')}",
            _sidebyside(ext, o, s1), opts))
    elif D == "REJECTED" and K == "NOT_INVOICE":
        # the type D0.2 decided on (title or reader), not the reader's raw guess: the task used to say "not an invoice (invoice)"
        m = re.search(r"NOT_INVOICE \(([^)]+)\)", dec.get("reason") or "")
        kind = m.group(1) if m else (ext.get("document_type") or "other").replace("_", " ")
        out["tasks"].append(task(db, run_id, "not_invoice", f"Document is not an invoice ({kind}); file or route", contact(db, "ap"), 72))
    if dec.get("freeze"):
        _freeze_actions(db, run_id, ctx, inv, ext, s2, ref, cur, today, opts, out)
    elif D == "HOLD":
        _review_actions(db, run_id, ctx, inv, ext, s1, dec, ref, cur, opts, out)
    if inv.get("missing_unfillable") and vid and D != "REJECTED":
        miss = ", ".join(m["field"].replace("_", " ") for m in inv["missing_unfillable"])
        out["notifications"].append(notify(db, run_id, "vendor_request", contact(db, vendor_id=vid), f"Information needed for your invoice {ref}",
            f"Dear {v['legal_name']},\n\nYour invoice ({fmoney(ext.get('total') or 0, cur)}"
            f"{', internal reference ' + inv['internal_ref'] if inv.get('internal_ref') else ''}) is missing: {miss}.\n"
            f"Please reply with a corrected copy so we can complete payment.\n\nAccounts Payable", opts))
    _audit(db, run_id, "system", "resolved", dict(decision=D, payments=[p["payment_id"] for p in out["payments"]],
                                                   notifications=[n["notif_id"] for n in out["notifications"]], tasks=[t["task_id"] for t in out["tasks"]]))
    return out


def _sidebyside(ext, o, s1) -> str:
    rows = [("Invoice no.", ext.get("invoice_number"), o.get("invoice_no")), ("Date", ext.get("invoice_date"), o.get("invoice_date")),
            ("PO", ext.get("po_number"), o.get("po_id")), ("Amount", fmoney(ext.get("total"), ext.get("currency")), fmoney(o.get("amount"), ext.get("currency"))), ("Paid", "-", o.get("paid_date") or o.get("pay_status"))]
    t = "\n".join(f"  {a:<12} {str(b):<28} {str(c)}" for a, b, c in rows)
    return f"Side-by-side (new | original):\n{t}\n\nDuplicate score {s1.get('score', 0):.2f} ({s1.get('level')}). Layers fired: " + \
        ", ".join(s1.get("fired", [])) + "\nOpen the run in InvoicePilot to review."


def _partial_actions(db, run_id, ctx, ext, s3, ref, cur, opts, out):
    v = ctx.vendor
    for w in s3.get("watches") or []:
        wid = f"W-{db.next_counter('watch'):05d}"
        db.insert("watches", dict(watch_id=wid, run_id=run_id, po_id=ctx.po_id, line_no=w.get("po_line"), item_code=w.get("item_code"), kind=w["kind"],
                                  qty_needed=w.get("qty_needed"), held_amount=w["held_net"],
                                  held_tax=money(w["held_net"] * (s3["held_tax"] / s3["held_net"]) if s3["held_net"] else 0), currency=cur,
                                  status="open", created_at=_ts(db), note=w.get("reason")))
        out["watches"].append(dict(watch_id=wid, kind=w["kind"], held=w["held_net"], reason=w.get("reason")))
    cn = [w for w in out["watches"] if w["kind"] == "credit_note"]
    grn = [w for w in out["watches"] if w["kind"] == "grn"]
    if cn and v:
        amt = sum(w["held"] for w in cn)
        lines = "\n".join(f"  - {regroup(w['reason'], cur)}: {fmoney(w['held'], cur)}" for w in cn)
        out["notifications"].append(notify(db, run_id, "credit_note_request", contact(db, vendor_id=v["vendor_id"]), f"Credit note request: invoice {ref}",
            f"Dear {v['legal_name']},\n\nWe are paying the agreed part of invoice {ref} now. The following exceeds PO {ctx.po_id}:\n{lines}\n\n"
            f"Please issue a credit note for {fmoney(amt, cur)} (plus tax). The held amount will be released automatically once it is received.\n\nAccounts Payable", opts))
    if grn:
        lines = "\n".join(f"  - PO {ctx.po_id} line {w.get('watch_id')}: {regroup(w['reason'], cur)}" for w in grn)
        out["notifications"].append(notify(db, run_id, "warehouse_check", contact(db, "warehouse"), f"GRN check: PO {ctx.po_id} / invoice {ref}",
            f"Invoice {ref} bills more than has been received:\n{lines}\n\nIf the goods have arrived, please post the GRN; the held amount will be released "
            f"automatically.", opts))
    if ctx.po_id:
        pct = _po_consumed(db, ctx.po_id)
        out["notifications"].append(notify(db, run_id, "po_owner_note", po_owner(db, ctx.po_id), f"PO {ctx.po_id} is {pct:.0f}% consumed",
            f"Invoice {ref} from {v['legal_name'] if v else 'vendor'} was partly paid. PO {ctx.po_id} is now {pct:.0f}% consumed. Held: "
            f"{fmoney(s3['held_net'] + s3['held_tax'], cur)} ({len(cn)} credit-note, {len(grn)} GRN watches).", opts))


def _freeze_actions(db, run_id, ctx, inv, ext, s2, ref, cur, today, opts, out):
    v = ctx.vendor
    bank = ext.get("bank") or {}
    acct = bank.get("account_number") or "-"
    masked = ("x" * max(len(acct) - 4, 0) + acct[-4:]) if acct != "-" else "-"
    vname = v["legal_name"] if v else ext.get("vendor_name") or "Unknown vendor"
    if v:
        out["payments"].append(_payment(db, run_id, v, ext, ext.get("total") or 0, today, status="frozen", note="FROZEN pending bank verification.", inv=inv))
    out["notifications"].append(notify(db, run_id, "fraud_alert", contact(db, "finance_controller"), f"URGENT: payment frozen, bank details mismatch - {vname} {ref}",
        f"Invoice {ref} from {vname} ({fmoney(ext.get('total') or 0, cur)}) shows bank account {masked}"
        f"{' / ' + bank['ifsc'] if bank.get('ifsc') else ''}, which does not match the vendor master"
        f"{' (master ends ' + v['bank_account'][-4:] + ')' if v and v.get('bank_account') else ''}.\nRisk score {s2.get('risk', 0):.2f}. Payment is FROZEN.\n"
        f"Verify by phone using the number on file only - never a number from the invoice or email. Please acknowledge.", opts, needs_ack=True))
    if v:
        vc = contact(db, vendor_id=v["vendor_id"])
        out["notifications"].append(notify(db, run_id, "vendor_bank_verification", vc, f"Please confirm your bank details - invoice {ref}",
            f"Dear {v['legal_name']},\n\nInvoice {ref} lists bank details that differ from our records. For your protection we will not pay to new details "
            f"until confirmed. Our team will call you on your registered number. Please do not reply with bank details by email.\n\nAccounts Payable", opts))
        if ctx.po_id:
            out["notifications"].append(notify(db, run_id, "po_owner_fraud_notice", po_owner(db, ctx.po_id), f"FYI: payment on PO {ctx.po_id} frozen",
                f"Payment of invoice {ref} ({vname}) on PO {ctx.po_id} is frozen while a bank-detail change is verified. No action needed unless the vendor contacts you.", opts))
        out["tasks"].append(task(db, run_id, "callback", f"Call {vname} on the registered number to verify bank details", contact(db, "finance_controller"), 24,
            script=f"Call {v.get('phone')} (vendor master - NOT the invoice). Ask for the accounts contact. Ask them to read the account number and IFSC/SWIFT they "
                   f"expect payment to. Do NOT read out the new details. Compare with: account ending {acct[-4:]}. If they confirm a change, ask for a signed "
                   f"letter on letterhead, then click 'Confirm & release'. If they deny it, click 'Reject - fraud'.",
            data=dict(vendor_id=v["vendor_id"], new_account=acct, new_ifsc=bank.get("ifsc"), new_swift=bank.get("swift"))))


def _review_actions(db, run_id, ctx, inv, ext, s1, dec, ref, cur, opts, out):
    if s1.get("level") == "medium":
        o = s1.get("original") or {}
        out["notifications"].append(notify(db, run_id, "duplicate_ap_sidebyside", contact(db, "ap"), f"[Possible duplicate] {ref} vs {o.get('invoice_no')}",
                                           _sidebyside(ext, o, s1), opts))
    t = "scan_review" if inv.get("readers", {}).get("mode") == "scan" or (inv.get("quality") or {}).get("kind") not in (None, "digital") else "review"
    out["tasks"].append(task(db, run_id, t, f"Review {ref}: {tidy(dec['reason'], cur)[:160]}", contact(db, "ap"), 24, data=dict(failed=dec["failed"])))


def unreadable(db: DB, run_id, vendor, error, opts) -> dict:
    out = dict(notifications=[], tasks=[])
    why = "password-protected" if "password" in (error or "").lower() or "encrypt" in (error or "").lower() else "corrupt or unreadable"
    if vendor:
        out["notifications"].append(notify(db, run_id, "vendor_request", contact(db, vendor_id=vendor["vendor_id"]), "We could not open your invoice",
            f"Dear {vendor['legal_name']},\n\nThe file you sent is {why} and could not be processed ({error}). Please resend it as an unprotected PDF.\n\n"
            f"Accounts Payable", opts))
    out["tasks"].append(task(db, run_id, "unreadable", f"Unreadable file ({why}); vendor {'asked to resend' if vendor else 'unknown - identify sender'}",
                             contact(db, "ap"), 72))
    return out


# ------------------------------------------------------------------------------------------ watches
def _release_watch(db, w, how, opts) -> dict:
    r = db.q1("SELECT * FROM runs WHERE run_id=?", (w["run_id"],))
    res = json.loads(r["result"]) if r and r.get("result") else {}
    ext = res.get("ext") or {}
    vendor = db.q1("SELECT * FROM vendors WHERE vendor_id=?", (r["vendor_id"],)) if r else None
    amt = (w["held_amount"] or 0) + (w["held_tax"] or 0)
    p = _payment(db, w["run_id"], vendor, ext, amt, date.today(), kind="release", note=f"Released: {how} (watch {w['watch_id']}).")
    if w["po_id"] and w["line_no"] is not None and w["kind"] == "grn":
        db.insert("po_billing", dict(run_id=w["run_id"], po_id=w["po_id"], line_no=w["line_no"], qty=w["qty_needed"], amount=w["held_amount"], created_at=_ts(db)))
    db.x("UPDATE watches SET status='released', resolved_at=? WHERE watch_id=?", (_ts(db), w["watch_id"]))
    _audit(db, w["run_id"], "system", "watch_released", dict(watch=w["watch_id"], how=how, payment=p["payment_id"]))
    notify(db, w["run_id"], "release_notice", contact(db, "ap"), f"Held amount released: {w['watch_id']}",
           f"{how}. Released {fmoney(amt, w['currency'])} from run {w['run_id']} (payment {p['payment_id']}).", opts)
    return dict(watch_id=w["watch_id"], payment=p)


def record_grn(db: DB, po_id: str, line_no: int, qty: float, opts=None) -> list[dict]:
    gid = f"GRN-RT-{db.next_counter('grn'):05d}"
    item = (db.q1("SELECT item_code FROM pos WHERE po_id=? AND line_no=?", (po_id, line_no)) or {}).get("item_code")
    db.insert("grn", dict(grn_id=gid, po_id=po_id, line_no=line_no, item_code=item, qty_received=qty, received_date=date.today().isoformat(), received_by="warehouse"))
    out, left = [], qty
    for w in db.q("SELECT * FROM watches WHERE status='open' AND kind='grn' AND po_id=? AND line_no=? ORDER BY created_at", (po_id, line_no)):
        if left + 1e-6 >= (w["qty_needed"] or 0):
            left -= w["qty_needed"] or 0
            out.append(_release_watch(db, w, f"GRN {gid} received {qty:g}", opts))
    return out


def release_on_credit_note(db: DB, vendor_id, amount: float, opts=None) -> list[dict]:
    out, left = [], amount
    for w in db.q("""SELECT w.* FROM watches w JOIN runs r ON r.run_id=w.run_id WHERE w.status='open' AND w.kind='credit_note' AND r.vendor_id=?
                     ORDER BY w.created_at""", (vendor_id,)):
        need = (w["held_amount"] or 0) + (w["held_tax"] or 0)
        if left + 0.01 >= need:
            left -= need
            db.x("UPDATE watches SET status='closed', resolved_at=?, note=COALESCE(note,'')||' | settled by credit note' WHERE watch_id=?", (_ts(db), w["watch_id"]))
            out.append(dict(watch_id=w["watch_id"], settled=need))
    return out


# ------------------------------------------------------------------------------------------ human actions
def confirm_bank_change(db: DB, run_id: str, confirmed_by: str, opts=None) -> dict:
    """One-click master update + release, ONLY after a human verified by phone."""
    t = db.q1("SELECT * FROM tasks WHERE run_id=? AND type='callback' ORDER BY created_at DESC", (run_id,))
    if not t:
        raise ValueError("no callback task for this run")
    d = json.loads(t["data"]) if isinstance(t["data"], str) else t["data"]
    v = db.q1("SELECT * FROM vendors WHERE vendor_id=?", (d["vendor_id"],))
    db.insert("vendor_bank_changes", dict(vendor_id=v["vendor_id"], old_account=v["bank_account"], new_account=d["new_account"], old_ifsc=v["ifsc"],
                                          new_ifsc=d.get("new_ifsc"), run_id=run_id, confirmed_by=confirmed_by, created_at=_ts(db)))
    db.x("UPDATE vendors SET bank_account=?, ifsc=COALESCE(?, ifsc), swift=COALESCE(?, swift), last_bank_change_date=?, bank_change_verified_by=? WHERE vendor_id=?",
         (d["new_account"], d.get("new_ifsc"), d.get("new_swift"), date.today().isoformat(), confirmed_by, v["vendor_id"]))
    db.x("UPDATE payments SET status='ready', account=?, note=note||' | bank change verified by '||? WHERE run_id=? AND status='frozen'",
         (d["new_account"], confirmed_by, run_id))
    db.x("UPDATE tasks SET status='done', resolved_at=? WHERE task_id=?", (_ts(db), t["task_id"]))
    db.x("UPDATE notifications SET resolved_at=? WHERE run_id=? AND kind='fraud_alert'", (_ts(db), run_id))
    db.x("UPDATE runs SET human_decision='bank_change_confirmed' WHERE run_id=?", (run_id,))
    _audit(db, run_id, confirmed_by, "bank_change_confirmed", dict(vendor=v["vendor_id"], new_account_last4=d["new_account"][-4:]))
    return dict(ok=True, vendor_id=v["vendor_id"], released=True)


def reject_fraud(db: DB, run_id: str, by: str) -> dict:
    db.x("UPDATE payments SET status='cancelled', note=note||' | rejected as fraud' WHERE run_id=? AND status='frozen'", (run_id,))
    db.x("UPDATE tasks SET status='done', resolved_at=? WHERE run_id=? AND type='callback'", (_ts(db), run_id))
    db.x("UPDATE notifications SET resolved_at=? WHERE run_id=? AND kind='fraud_alert'", (_ts(db), run_id))
    db.x("UPDATE runs SET human_decision='rejected_fraud', decision='REJECTED' WHERE run_id=?", (run_id,))
    _audit(db, run_id, by, "rejected_fraud", {})
    return dict(ok=True)


def review_action(db: DB, run_id: str, action: str, reviewer: str, seconds: float, edits: dict | None = None, opts=None) -> dict:
    """Human review: approve / edit / reject. Reviewer time recorded. 'edit' re-runs the checks via the API layer."""
    assert action in ("approve", "edit", "reject")
    db.insert("reviews", dict(run_id=run_id, action=action, edits=edits or {}, seconds=seconds, reviewer=reviewer, created_at=_ts(db)))
    r = db.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
    out = dict(ok=True, action=action)
    if action == "approve":
        if r["freeze"]:
            raise ValueError("frozen payments are released only via bank verification")
        res = json.loads(r["result"] or "{}")
        ext = res.get("ext") or {}
        v = db.q1("SELECT * FROM vendors WHERE vendor_id=?", (r["vendor_id"],))
        if not v:
            raise ValueError("cannot approve without a known vendor")
        out["payment"] = _payment(db, run_id, v, ext, r["total"] or 0, date.today(), note=f"Approved by {reviewer} after review.")
        db.x("UPDATE runs SET human_decision='approved' WHERE run_id=?", (run_id,))
    elif action == "reject":
        db.x("UPDATE runs SET human_decision='rejected' WHERE run_id=?", (run_id,))
    db.x("UPDATE tasks SET status='done', resolved_at=? WHERE run_id=? AND status='open' AND type IN ('review','scan_review')", (_ts(db), run_id))
    _audit(db, run_id, reviewer, f"review_{action}", dict(seconds=seconds, edits=edits))
    return out


def ack(db: DB, notif_id: str, token: str) -> bool:
    n = db.q1("SELECT * FROM notifications WHERE notif_id=?", (notif_id,))
    if not n or not n["ack_token"] or not secrets.compare_digest(n["ack_token"], token):
        return False
    db.x("UPDATE notifications SET acked_at=? WHERE notif_id=?", (_ts(db), notif_id))
    _audit(db, n["run_id"], n["to_name"], "acknowledged", dict(notif=notif_id))
    return True


# ------------------------------------------------------------------------------------------ follow-ups (simulated clock)
def run_followups(db: DB, opts=None) -> list[dict]:
    n = now(db)
    out = []
    for x in db.q("SELECT * FROM notifications WHERE kind IN ('vendor_request','credit_note_request') AND resolved_at IS NULL AND followup_of IS NULL"):
        if datetime.fromisoformat(x["created_at"]) + timedelta(days=config.VENDOR_REMINDER_DAYS) <= n and \
                not db.q1("SELECT 1 FROM notifications WHERE followup_of=?", (x["notif_id"],)):
            who = dict(role=x["to_role"], name=x["to_name"], alias=x["to_email"].split("+", 1)[1].split("@")[0])
            out.append(notify(db, x["run_id"], "vendor_reminder", who, "Reminder: " + x["subject"],
                              f"This is a reminder of our message sent {x['created_at'][:10]}:\n\n" + x["body"].split("\n\n-- InvoicePilot")[0], opts,
                              followup_of=x["notif_id"]))
    for x in db.q("SELECT * FROM notifications WHERE kind='fraud_alert' AND acked_at IS NULL AND resolved_at IS NULL"):
        if datetime.fromisoformat(x["created_at"]) + timedelta(hours=config.FRAUD_ESCALATE_HOURS) <= n and \
                not db.q1("SELECT 1 FROM notifications WHERE followup_of=?", (x["notif_id"],)):
            out.append(notify(db, x["run_id"], "fraud_escalation", contact(db, "finance_head"), "ESCALATION (unacknowledged 24h): " + x["subject"],
                              f"The fraud alert below was not acknowledged by {x['to_name']} within {config.FRAUD_ESCALATE_HOURS} h. Payment remains frozen.\n\n"
                              + x["body"].split("\n\nAcknowledge:")[0], opts, needs_ack=True, followup_of=x["notif_id"]))
            db.x("UPDATE tasks SET escalated_at=? WHERE run_id=? AND type='callback'", (_ts(db), x["run_id"]))
    return out


def send_digest(db: DB, opts=None) -> dict | None:
    rows = db.q("""SELECT d.id, r.run_id, r.vendor_name, r.invoice_no, r.currency, r.payable, r.decision FROM digest d JOIN runs r ON r.run_id=d.run_id
                   WHERE d.sent=0 ORDER BY d.id""")
    if not rows:
        return None
    lines = "\n".join(f"  {r['run_id']}  {r['decision']:<9} {(r['vendor_name'] or '')[:38]:<38} {r['invoice_no'] or '':<18} {fmoney(r['payable'] or 0, r['currency']):>16}"
                      for r in rows)
    n = notify(db, None, "ap_digest", contact(db, "ap"), f"AP daily digest: {len(rows)} invoice(s) payment-ready",
               f"Processed straight-through or partly paid today:\n\n{lines}\n\nPayment file: Export in InvoicePilot (CSV/JSON).", opts)
    db.x(f"UPDATE digest SET sent=1 WHERE id IN ({','.join(str(r['id']) for r in rows)})")
    return n


# ------------------------------------------------------------------------------------------ demo reset
def reset_demo() -> dict:
    """Restore a clean snapshot so demo results are deterministic (separate DB from eval)."""
    snap = config.RUNTIME / "demo_clean.db"
    config.RUNTIME.mkdir(parents=True, exist_ok=True)
    init_db(snap)
    snapshot_copy(snap, config.DEMO_DB)
    if config.UPLOADS.exists():
        shutil.rmtree(config.UPLOADS)
    config.UPLOADS.mkdir(parents=True, exist_ok=True)
    return dict(ok=True, db=str(config.DEMO_DB))
