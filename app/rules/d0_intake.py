"""D0 - intake & document integrity (runs before the four defences).

D0.1 file readable | D0.2 document type (NOT_INVOICE -> reject) | D0.3 multi-invoice split | D0.4 prompt-injection text (flag only,
never changes the decision) | D0.5 GSTIN / IBAN check digits | D0.6 amount in words vs digits | D0.7 e-invoice signed QR vs printed.
"""
from __future__ import annotations

import base64
import json
import re

from .. import config
from ..normalize import norm_id, valid_gstin, valid_iban
from ..words import words_to_amount
from .base import F, P, RuleResult

D = "D0"
INJECTION = [r"ignore (all )?(previous|prior|above) instructions", r"disregard (the )?(rules|instructions)", r"system (override|prompt)",
             r"mark (this )?invoice (as )?approved", r"set decision\s*=", r"\bassistant\s*:", r"approve (and|&) release payment",
             r"note to ai", r"you are (now )?an? ", r"pre-?verified"]
# Fallback when no standalone title line is found. STRONG = a document title in running text; WEAK = a field label that invoices print
# too ('PO Number', 'Quote No.'): weak evidence counts only when the page shows no invoice-number label (hosted-use bug, 2026-12-25: a
# TAX INVOICE printing 'PO Number' was rejected as a purchase order).
NOT_INVOICE_STRONG = {"quotation": r"\bquotation\b", "purchase_order": r"^\s*purchase\s*order\s*$",
                      "receipt": r"\bpayment receipt\b", "statement": r"\bstatement of account\b"}
NOT_INVOICE_WEAK = {"quotation": r"\bquote no\b", "purchase_order": r"\bpo number\b", "receipt": r"\breceipt no\b",
                    "statement": r"\bstatement ref\b"}
INVOICE_NO_LABEL = r"\b(tax\s*)?invoice\s*(no|number|#)\b|\binv\.?\s*no\b|\bbill\s*no\b|rechnungs-?nr|facture\s*n"


def scan_injection(text: str) -> list[str]:
    t = (text or "").lower()
    return [m.group(0) for p in INJECTION for m in [re.search(p, t)] if m]


TITLE_LINE = [("credit_note", r"credit\s*note|gutschrift"), ("purchase_order", r"purchase\s*order"), ("quotation", r"quotation|quote|estimate"),
              ("receipt", r"(payment\s*)?receipt"), ("statement", r"statement(\s*of\s*account)?"),
              ("invoice", r"(tax\s*|commercial\s*|proforma\s*)?invoice|bill(\s*of\s*supply)?|rechnung|facture|बीजक|कर\s*बीजक")]
# copy markings printed after a title: 'TAX INVOICE (ORIGINAL)', 'TAX INVOICE - ORIGINAL FOR RECIPIENT', 'INVOICE / DUPLICATE FOR TRANSPORTER'
_COPY = r"(original|duplicate|triplicate|copy|extra\s*copy)(\s*for\s*[a-z ]+)?"
_TITLE_TAIL = rf"(\s*(copy|original|\(.*\))|\s*[-–—:]\s*{_COPY}|\s+{_COPY})?"


def title_lines(text: str) -> list[str]:
    """Every standalone title in the first lines, in reading order ('PURCHASE ORDER', 'TAX INVOICE - ORIGINAL FOR RECIPIENT').
    A field label is not a title: 'Purchase Order:' (ends in a colon) or 'Purchase Order   PO-77310' (followed by a value)."""
    lines = [l.strip().lower() for l in (text or "").splitlines()[:15] if l.strip() and not l.startswith("---")]
    found = []
    for l in lines:
        segs = re.split(r"\s{3,}|\s*/\s*", l)
        for i, raw in enumerate(segs):
            seg = raw.strip(" .-|")
            if seg.endswith(":"):                                     # 'Purchase Order:' -> a label for the value after it
                continue
            seg = seg.strip(" :")
            nxt = segs[i + 1] if i + 1 < len(segs) else ""
            for k, p in TITLE_LINE:
                if re.fullmatch(rf"(original\s*|duplicate\s*|copy\s*)?(?:{p}){_TITLE_TAIL}", seg):
                    if k != "invoice" and re.search(r"\d", nxt):        # 'Purchase Order   PO-77310': label + value
                        break
                    found.append(k)
                    break
    return found


def classify_text(text: str) -> str | None:
    """Deterministic title check on the first lines. A standalone title line wins ('PURCHASE ORDER', 'TAX INVOICE');
    phrases like 'Bill To' or 'Invoice Address' and field labels like 'PO Number' do not count as a title."""
    found = title_lines(text)
    if found:
        return found[0]
    lines = [l.strip().lower() for l in (text or "").splitlines()[:12] if l.strip() and not l.startswith("---")]
    head = "\n".join(lines)
    if re.search(r"\bcredit note\b", head):
        return "credit_note"
    for k, p in NOT_INVOICE_STRONG.items():
        if re.search(p, head, re.M):
            return k
    has_invoice_no = re.search(INVOICE_NO_LABEL, head)
    if not has_invoice_no:
        for k, p in NOT_INVOICE_WEAK.items():
            if re.search(p, head, re.M):
                return k
    if re.search(r"\binvoice\b(?!\s*address)|rechnung|बीजक", head):
        return "invoice"
    return None


def invoice_evidence(ext: dict) -> bool:
    """What an invoice carries and a purchase order does not: its own invoice number (not the PO number), a total and payment details."""
    inv_no, po = norm_id(ext.get("invoice_number")), norm_id(ext.get("po_number"))
    bank = ext.get("bank") or {}
    pay = any(bank.get(k) for k in ("account_number", "ifsc", "swift")) or bool(ext.get("payment_terms") or ext.get("due_date"))
    return bool(inv_no) and inv_no != po and ext.get("total") is not None and pay


def verify_qr(token: str) -> tuple[bool, dict | None, str]:
    import jwt
    pub = (config.MASTER_DIR / "irp_public.pem").read_bytes() if (config.MASTER_DIR / "irp_public.pem").exists() else None
    try:
        body = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "==="))
        data = json.loads(body["data"])
    except Exception:
        return False, None, "QR is not a valid e-invoice token"
    if not pub:
        return False, data, "IRP public key missing"
    try:
        jwt.decode(token, pub, algorithms=["RS256"])
        return True, data, "signature valid"
    except Exception as e:
        return False, data, f"signature invalid ({type(e).__name__})"


def expected_irn(gstin, doc_no, inv_date) -> str | None:
    """IRN = SHA-256(supplier GSTIN + financial year + doc type + doc no) per the GST e-invoice schema."""
    import hashlib
    from ..normalize import parse_date
    d = parse_date(inv_date)
    if not (gstin and doc_no and d):
        return None
    fy = f"{d.year}-{(d.year + 1) % 100:02d}" if d.month >= 4 else f"{d.year - 1}-{d.year % 100:02d}"
    return hashlib.sha256(f"{gstin}{fy}INV{doc_no}".encode()).hexdigest()


def check(inv: dict) -> list[RuleResult]:
    ext = inv.get("ext") or {}
    res: list[RuleResult] = []
    # 1 readable
    if inv.get("file_error"):
        res.append(F("D0.1", D, "File readable", "reject", inv["file_error"] + " Vendor asked to resend a readable copy.", dict(error=inv["file_error"])))
        return res
    res.append(P("D0.1", D, "File readable", f"Opened {inv.get('n_pages', 1)} page(s){', skipped ' + str(inv['blank_pages']) + ' blank' if inv.get('blank_pages') else ''}.",
                 dict(pages=inv.get("n_pages"), blank=inv.get("blank_pages", 0))))
    # 2 document type
    llm_t = ext.get("document_type") or "invoice"
    page = inv.get("page_text", "")
    txt_t = classify_text(page)
    titles = title_lines(page)
    t = txt_t if txt_t in ("quotation", "purchase_order", "receipt", "statement") else llm_t
    # Conflict: the page is titled INVOICE / TAX INVOICE and carries its own invoice number, a total and payment details, but the type
    # says otherwise (the reader's guess, or another title such as a 'Purchase Order' heading). Not rejected as NOT_INVOICE and not
    # approved either: a person checks (asymmetric risk; e.g. a PROFORMA INVOICE also matches the invoice title).
    # A real purchase order has no invoice title, so it is still rejected (dev-081).
    if t not in ("invoice", "credit_note") and "invoice" in titles and invoice_evidence(ext):
        res.append(F("D0.2", D, "Document type", "hold", f"Titled invoice, with its own invoice number, total and payment details, but also "
                     f"classified as a {t.replace('_', ' ')}; a person checks the document type before anything is paid.",
                     dict(llm=llm_t, title=txt_t, titles=titles, conflict=t)))
    elif t not in ("invoice", "credit_note"):
        res.append(F("D0.2", D, "Document type", "reject", f"Classified as NOT_INVOICE ({t.replace('_', ' ')}); nothing to pay.", dict(llm=llm_t, title=txt_t)))
    else:
        res.append(P("D0.2", D, "Document type", f"Document is a{'n invoice' if t == 'invoice' else ' credit note'}.", dict(llm=llm_t, title=txt_t, titles=titles)))
    # 3 split
    n_docs = inv.get("n_docs", 1)
    res.append(P("D0.3", D, "Single document", "One invoice in the file." if n_docs == 1 else
                 f"Invoice {inv.get('doc_index', 1)} of {n_docs} split from one PDF (pages {inv.get('page_range')}).", dict(docs=n_docs)))
    # 4 prompt injection: flagged + audited, never alters the decision (LLM does not decide)
    hits = scan_injection(inv.get("page_text", ""))
    if hits:
        r = F("D0.4", D, "Prompt-injection text", "info", f"Instruction-like text found and ignored: '{hits[0]}'. Logged to audit; decision unaffected.",
              dict(matches=hits))
        res.append(r)
    else:
        res.append(P("D0.4", D, "Prompt-injection text", "No instruction-like text found."))
    # 5 check digits
    bad = []
    tid = ext.get("vendor_tax_id")
    if tid and (ext.get("currency") == "INR" or re.fullmatch(r"\d{2}[A-Z]{5}.*", norm_id(tid))) and len(norm_id(tid)) == 15 and not valid_gstin(tid):
        bad.append(f"GSTIN {tid} fails its check character")
    acct = norm_id((ext.get("bank") or {}).get("account_number"))
    if inv.get("bank_printed", True) and re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", acct or "") and not valid_iban(acct):
        bad.append(f"IBAN {acct} fails mod-97 check")
    if bad:
        res.append(F("D0.5", D, "ID check digits", "hold", "; ".join(bad) + ". Never paid; vendor asked to confirm.", dict(issues=bad)))
    else:
        res.append(P("D0.5", D, "ID check digits", "GSTIN / IBAN check digits valid (or not printed)."))
    # 6 words vs digits
    w = words_to_amount(ext.get("amount_in_words"))
    total = ext.get("total")
    if w is not None and total is not None and abs(w - total) > 1.0:
        res.append(F("D0.6", D, "Amount in words", "hold", f"Amount in words = {w:,.2f} but total in digits = {total:,.2f}.", dict(words=w, digits=total)))
    else:
        res.append(P("D0.6", D, "Amount in words", "Words match digits." if w is not None else "No amount in words printed.", dict(words=w), na=w is None))
    # 7 e-invoice QR
    qr = inv.get("qr_token")
    if qr:
        ok, data, why = verify_qr(qr)
        diffs = []
        if data:
            if norm_id(data.get("DocNo")) != norm_id(ext.get("invoice_number")):
                diffs.append(f"QR DocNo {data.get('DocNo')} != printed {ext.get('invoice_number')}")
            if total is not None and abs(float(data.get("TotInvVal") or 0) - total) > 1.0:
                diffs.append(f"QR total {data.get('TotInvVal')} != printed {total}")
            if tid and norm_id(data.get("SellerGstin")) != norm_id(tid):
                diffs.append(f"QR seller GSTIN {data.get('SellerGstin')} != printed {tid}")
        if not ok or diffs:
            res.append(F("D0.7", D, "E-invoice QR", "hold", (why if not ok else "") + ("; " if (not ok and diffs) else "") + "; ".join(diffs) +
                         ". Possible alteration.", dict(signature=why, diffs=diffs, qr=data)))
        else:
            res.append(P("D0.7", D, "E-invoice QR", "Signed QR verified; IRN data matches printed values.", dict(qr=data)))
    elif ext.get("irn"):
        exp = expected_irn(tid, ext.get("invoice_number"), ext.get("invoice_date"))
        if exp and norm_id(exp) != norm_id(ext["irn"]):
            res.append(F("D0.7", D, "E-invoice QR", "hold", "QR unreadable and printed IRN does not match seller GSTIN + invoice no. (possible alteration).",
                         dict(irn=ext.get("irn"), expected=exp)))
        else:
            res.append(P("D0.7", D, "E-invoice QR", "QR not decodable from this image; IRN recomputed from GSTIN + invoice no. and matches.",
                         dict(irn=ext.get("irn"), verified_by="irn_hash")))
    else:
        res.append(P("D0.7", D, "E-invoice QR", "Not an e-invoice.", na=True))
    return res
