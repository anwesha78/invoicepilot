"""DEFENCE 1 - duplicates (7 layers) with a combined duplicate score.

score = 1 - prod(1 - w_i) over triggered layers. >= 0.90 and a 'certain' layer -> REJECT (link original payment);
>= 0.50 -> HOLD with side-by-side diff. Legit recurring invoices (contract on file + different billing period +
sequential number) are exempted from content-based layers 4 and 5.
"""
from __future__ import annotations

from rapidfuzz import fuzz

from .. import config
from ..hashing import phash_distance
from ..match import Ctx
from ..normalize import invoice_seq, norm_account, norm_id, norm_invoice_no, parse_date
from .base import F, P, RuleResult

D = "D1"


def _pool(ctx: Ctx, run_id: str) -> list[dict]:
    """Previously paid invoices + earlier processed runs (approved/partial/held/in review), excluding superseded."""
    paid = [dict(r, origin="paid") for r in ctx.db.q("SELECT * FROM paid_invoices")]
    runs = ctx.db.q("""SELECT run_id, vendor_id, invoice_no, invoice_date, po_id, total amount, sha256, phash, fingerprint,
                       billing_period, decision, currency FROM runs WHERE run_id<>? AND superseded=0 AND decision IS NOT NULL
                       AND decision<>'REJECTED'""", (run_id,))
    for r in runs:
        r["origin"] = "run"
        pay = ctx.db.q1("SELECT payment_id, status, scheduled_date FROM payments WHERE run_id=? ORDER BY created_at LIMIT 1", (r["run_id"],))
        r["payment_ref"] = pay["payment_id"] if pay else None
        r["paid_date"] = None
        r["pay_status"] = pay["status"] if pay else "in review"
    return paid + runs


def _lines_text(lines) -> str:
    return " | ".join(f"{l.get('item_code') or ''} {l.get('description', '')} {float(l.get('quantity') or 0):g}" for l in lines)


def recurring_exempt(ctx: Ctx, inv: dict, other: dict) -> dict | None:
    """Legit recurring: contract on file for vendor (+PO), different billing period, sequential invoice number."""
    v = ctx.vendor
    if not v:
        return None
    # a vendor can hold several recurring contracts: use the one on the invoice's PO (or, with no PO, the one on the prior invoice's PO)
    po = ctx.po_id or other.get("po_id")
    c = ctx.db.q1("SELECT * FROM contracts WHERE vendor_id=? AND po_id=?", (v["vendor_id"], po)) if po else None
    ext = inv["ext"]
    if not c:
        return None
    bp, obp = (ext.get("billing_period") or "").strip().lower(), (other.get("billing_period") or "").strip().lower()
    if not bp or bp == obp:
        return None
    hist = ctx.db.q("SELECT invoice_no FROM paid_invoices WHERE vendor_id=? AND po_id=?", (v["vendor_id"], c["po_id"]))
    seqs = [invoice_seq(h["invoice_no"]) for h in hist if invoice_seq(h["invoice_no"]) is not None]
    me = invoice_seq(ext.get("invoice_number"))
    if not seqs or me is None or me != max(seqs) + 1:
        return None
    return dict(contract=c["contract_id"], billing_period=ext.get("billing_period"), previous_period=other.get("billing_period"),
                sequence=f"{max(seqs)} -> {me}")


def check(ctx: Ctx, inv: dict) -> tuple[list[RuleResult], dict]:
    ext = inv["ext"]
    vid = ctx.vendor["vendor_id"] if ctx.vendor else None
    pool = _pool(ctx, inv["run_id"])
    ent = (ctx.vendor.get("entity_id") or vid) if ctx.vendor else None
    group = {v["vendor_id"] for v in ctx.vendors if ent and (v.get("entity_id") or v["vendor_id"]) == ent}
    same_v = [p for p in pool if vid and p["vendor_id"] in group]
    res: list[RuleResult] = []
    matches: dict[str, dict] = {}

    # 1 file hash
    hit = next((p for p in pool if p.get("sha256") and p["sha256"] == inv["sha256"]), None)
    if hit:
        res.append(F("D1.1", D, "File SHA-256", "reject", f"Identical file already received ({hit['invoice_no']}).",
                     dict(sha256=inv["sha256"][:16], original=hit["invoice_no"]), 1.0))
        matches["D1.1"] = hit
    else:
        res.append(P("D1.1", D, "File SHA-256", "No identical file seen before.", dict(sha256=inv["sha256"][:16])))

    # 2 perceptual hash (re-scans): close pHash AND same amount (template look-alikes have different amounts)
    best, bd = None, 64
    for p in pool:
        # a past run held with no readable total has no amount, so it cannot be a same-amount original (and float(None) would crash)
        if p.get("phash") and p.get("amount") is not None:
            dist = phash_distance(inv["phash"], p["phash"])
            if dist < bd:
                best, bd = p, dist
    total = ext.get("total") or 0
    # a true re-scan carries the SAME amount (to the cent); a near amount is D1.5's job; recurring fixed fees look identical by design
    if best and bd <= config.PHASH_MAX_DIST and total and abs(float(best["amount"]) - total) <= 0.011 and not recurring_exempt(ctx, inv, best):
        res.append(F("D1.2", D, "Perceptual page hash", "reject", f"Page looks like a re-scan of {best['invoice_no']} (pHash distance {bd}/64, same amount).",
                     dict(distance=bd, original=best["invoice_no"]), 0.95))
        matches["D1.2"] = best
    else:
        res.append(P("D1.2", D, "Perceptual page hash", f"No visually identical page (closest distance {bd}/64).", dict(closest=bd)))

    # 3 normalised invoice number (same vendor)
    nn = norm_invoice_no(ext.get("invoice_number"))
    hit = next((p for p in same_v if nn and norm_invoice_no(p["invoice_no"]) == nn), None)
    if hit:
        res.append(F("D1.3", D, "Normalised invoice no.", "reject",
                     f"Invoice no. '{ext.get('invoice_number')}' normalises to '{nn}', same as {hit['invoice_no']} from this vendor.",
                     dict(normalised=nn, original=hit["invoice_no"]), 1.0))
        matches["D1.3"] = hit
    else:
        res.append(P("D1.3", D, "Normalised invoice no.", f"'{nn or '-'}' not seen for this vendor.", dict(normalised=nn), na=not nn))

    # 4 content fingerprint (vendor + PO + lines + total)
    fp = inv["fingerprint"]
    hit = next((p for p in same_v if p.get("fingerprint") and p["fingerprint"] == fp), None)
    exempt = recurring_exempt(ctx, inv, hit) if hit else None
    if hit and not exempt:
        res.append(F("D1.4", D, "Content fingerprint", "reject",
                     f"Same vendor, PO, line items and total as {hit['invoice_no']} (renumbered duplicate).",
                     dict(fingerprint=fp[:12], original=hit["invoice_no"]), 0.95))
        matches["D1.4"] = hit
    elif hit and exempt:
        res.append(P("D1.4", D, "Content fingerprint", "Matches a prior invoice but is a legit recurring bill (contract, new period, next number).",
                     dict(recurring=exempt, original=hit["invoice_no"])))
    else:
        res.append(P("D1.4", D, "Content fingerprint", "No prior invoice with identical content.", dict(fingerprint=fp[:12])))

    # 5 near-match: same vendor + PO, amount +-1%, date +-30d, similar lines
    near = None
    idate = parse_date(ext.get("invoice_date"))
    ltxt = _lines_text(ext.get("line_items") or [])
    for p in same_v:
        if p.get("origin") == "run" and p.get("sha256") == inv["sha256"]:
            continue
        if ctx.po_id and p.get("po_id") and p["po_id"] != ctx.po_id:
            continue
        if not p.get("po_id") or not total or p.get("amount") is None:
            continue
        if abs(float(p["amount"]) - total) > config.NEAR_AMOUNT_PCT * total:
            continue
        pd = parse_date(p["invoice_date"])
        if not (idate and pd and abs((idate - pd).days) <= config.NEAR_DATE_DAYS):
            continue
        if p.get("fingerprint") == fp:
            continue  # already handled by layer 4
        if recurring_exempt(ctx, inv, p):
            continue
        near = p
        break
    if near:
        res.append(F("D1.5", D, "Near-match", "hold",
                     f"Similar to {near['invoice_no']}: same PO, amount within 1% ({near['amount']:,.2f} vs {total:,.2f}), dated {near['invoice_date']}.",
                     dict(original=near["invoice_no"], their_amount=near["amount"], our_amount=total, their_date=near["invoice_date"]), 0.6))
        matches["D1.5"] = near
    else:
        res.append(P("D1.5", D, "Near-match", "No near-identical invoice (amount +-1%, date +-30d, same PO).", dict(lines=ltxt[:80])))

    # 6 cross-vendor: bank account or tax ID registered to another vendor
    acct = norm_account((ext.get("bank") or {}).get("account_number"))
    tid = norm_id(ext.get("vendor_tax_id"))
    other = None
    siblings = [v for v in ctx.vendors if vid and v["vendor_id"] in group and v["vendor_id"] != vid]
    if siblings:
        sib = siblings[0]
        hit6 = next((p for p in same_v if p["vendor_id"] == sib["vendor_id"]), None)
        res_msg = f"Vendor record {vid} duplicates {sib['vendor_id']} ({sib['legal_name']}): same tax ID / bank account."
        if hit6:
            res_msg += f" Prior invoice {hit6['invoice_no']} was paid under {sib['vendor_id']}."
    for v in ctx.vendors:
        if vid and v["vendor_id"] in group:
            continue
        if acct and norm_account(v["bank_account"]) == acct:
            other = (v, "bank account")
            break
        if tid and norm_id(v["tax_id"]) == tid and vid:
            other = (v, "tax ID")
            break
    if siblings:
        # master-data hygiene: a duplicate vendor record is a signal (cleanup task), not a reason to hold every invoice;
        # an actual duplicate invoice across the sibling records is caught by D1.3/D1.4, which work on the entity group
        res.append(F("D1.6", D, "Cross-vendor", "signal", res_msg + " (invoices are de-duplicated across both records)",
                     dict(duplicate_record=vid, original_record=siblings[0]["vendor_id"]), 0.1))
    elif other or ctx.vendor_match.get("conflict"):
        v, what = other if other else (next(x for x in ctx.vendors if x["vendor_id"] == ctx.vendor_match["tax_match"]), "tax ID")
        res.append(F("D1.6", D, "Cross-vendor", "hold", f"Invoice {what} belongs to another vendor record: {v['legal_name']} ({v['vendor_id']}).",
                     dict(other_vendor=v["vendor_id"], field=what), 0.6))
    else:
        res.append(P("D1.6", D, "Cross-vendor", "Bank account and tax ID not registered to any other vendor."))

    # 7 in-flight: approved-not-yet-paid / in review with same number or fingerprint
    infl = None
    for r in ctx.db.q("""SELECT p.* FROM payments p LEFT JOIN runs r ON r.run_id=p.run_id
                         WHERE p.status IN ('ready','scheduled','frozen','exported') AND COALESCE(r.superseded,0)=0"""):
        if r["run_id"] == inv["run_id"]:
            continue
        if (vid and r["vendor_id"] in group) and ((nn and r.get("invoice_no_norm") == nn) or (r.get("fingerprint") == fp)):
            infl = r
            break
    if infl:
        res.append(F("D1.7", D, "In-flight queue", "reject", f"Same invoice is already queued for payment ({infl['payment_id']}, {infl['status']}).",
                     dict(payment=infl["payment_id"], status=infl["status"], original=infl["invoice_no"]), 1.0))
        matches["D1.7"] = dict(invoice_no=infl["invoice_no"], payment_ref=infl["payment_id"], paid_date=None,
                               amount=infl["amount"], pay_status=infl["status"], origin="inflight")
    else:
        res.append(P("D1.7", D, "In-flight queue", "Not in the approved-not-yet-paid queue."))

    # combined score
    score = 1.0
    for r in res:
        if not r.passed:
            score *= (1 - r.weight)
    score = round(1 - score, 3)
    certain = any(not r.passed and r.severity == "reject" for r in res)
    original = None
    for k in ("D1.1", "D1.3", "D1.4", "D1.7", "D1.2", "D1.5"):
        if k in matches:
            original = matches[k]
            break
    summary = dict(score=score, level=("certain" if score >= config.DUP_CERTAIN and certain else "medium" if score >= config.DUP_MEDIUM else "none"),
                   original=original)
    # severity of the combined outcome
    if summary["level"] == "medium":
        for r in res:
            if not r.passed and r.severity == "reject":
                r.severity = "hold"
    return res, summary
