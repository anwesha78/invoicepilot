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
# Field labels that invoices print too ('PO Number', 'Quote No.'). They never decide the type on their own (hosted-use bugs 2026-12-25/26:
# TAX INVOICEs printing 'PO Number' were rejected as purchase orders).
NOT_INVOICE_WEAK = {"quotation": r"\bquote no\b", "purchase_order": r"\bpo number\b", "receipt": r"\breceipt no\b",
                    "statement": r"\bstatement ref\b"}
INVOICE_NO_LABEL = (r"\b(tax\s*)?invoice\s*((no|number|num|ref|id)\b|#)|\binv\.?\s*(no|#)|\bbill\s*(no|number)\b|rechnungs-?n|facture\s*n|"
                    r"\binvoice\s*:\s*[a-z0-9]")
NOT_INVOICE = ("quotation", "purchase_order", "receipt", "statement", "delivery_challan", "other")
def scan_injection(text: str) -> list[str]:
    t = (text or "").lower()
    return [m.group(0) for p in INJECTION for m in [re.search(p, t)] if m]


# Title kinds, most specific first. 'proforma' and 'debit_note' are titles only (the reader's types are unchanged, so recorded answers
# still replay): neither is a payable tax invoice, so both are held for a person.
TITLE_LINE = [("credit_note", r"credit\s*note|gutschrift"), ("debit_note", r"debit\s*note"),
              ("proforma", r"pro\s*-?\s*forma(\s*(tax\s*)?invoice)?"),
              ("purchase_order", r"purchase\s*order"), ("quotation", r"quotation|quote|estimate"),
              ("receipt", r"(payment\s*|cash\s*)?receipt"), ("statement", r"statement(\s*of\s*accounts?)?"),
              ("delivery_challan", r"delivery\s*(challan|note)|challan|packing\s*(list|slip)"),
              ("invoice", r"(tax\s*|commercial\s*|gst\s*|retail\s*|sales\s*|service\s*|e-?\s*)?invoice(\s*cum\s*[a-z ]+)?|"
                          r"bill(\s*of\s*supply)?|rechnung|facture|बीजक|कर\s*बीजक")]
# copy markings printed after a title: 'TAX INVOICE (ORIGINAL)', 'TAX INVOICE - ORIGINAL FOR RECIPIENT', 'INVOICE / DUPLICATE FOR TRANSPORTER'
_COPY = r"(original|duplicate|triplicate|copy|extra\s*copy)(\s*for\s*[a-z ]+)?"
_TITLE_TAIL = rf"(\s*(copy|original|\(.*\))|\s*[-–—:]\s*{_COPY}|\s+{_COPY})?"
# after a title word these make it a field label, not a title: 'Invoice No', 'Invoice Date', 'Bill To', 'Purchase Order Ref'
_LABEL_NEXT = r"\s*(no\b|number|num\b|#|date|ref|id\b|to\b|address|amount|value|total|details|period|terms|:|\d)"
# before a title word these make it running text: 'quote this PO number on your invoice', 'against the purchase order'
_PROSE_PREV = r"(your|this|the|our|per|against|of|on|an|a|with|for|to|and|or|any|each|in)\s+$"
TOP_LINES = 15


def _segments(text: str) -> list[list[str]]:
    """The top lines, each split into column segments (layout text keeps column gaps as 3+ spaces)."""
    rows = [l for l in (text or "").splitlines() if l.strip() and not l.startswith("---")][:TOP_LINES]
    return [[s.strip(" .-|") for s in re.split(r"\s{3,}|\s*/\s*|\s*\|\s*", l) if s.strip(" .-|")] for l in rows]


def title_lines(text: str) -> list[str]:
    """Every document title in the top lines, in reading order. A title is a column segment that is exactly a title
    ('PURCHASE ORDER', 'TAX INVOICE - ORIGINAL FOR RECIPIENT') or one that ends in a title in capitals after other words
    ('Shree Ganesh Office Supplies LLP TAX INVOICE': the title sharing the seller's line when no column gap survives).
    A field label is not a title: 'Purchase Order:' (ends in a colon), 'Purchase Order   PO-77310' (followed by a value),
    'Invoice No', 'Bill To'; nor is running text ('quote this PO number on your invoice')."""
    found = []
    for segs in _segments(text):
        for i, raw in enumerate(segs):
            if raw.endswith(":"):                                      # 'Purchase Order:' -> a label for the value after it
                continue
            seg = raw.strip(" :").lower()
            nxt = segs[i + 1] if i + 1 < len(segs) else ""
            for k, p in TITLE_LINE:
                whole = re.fullmatch(rf"(original\s*|duplicate\s*|copy\s*)?(?:{p}){_TITLE_TAIL}", seg)
                # title in capitals at the end of a segment that starts with other words (no column gap between seller and title)
                m = None if whole else re.search(rf"(?:^|\s)((?:{p}){_TITLE_TAIL})$", seg)
                tail_ok = bool(m) and raw[m.start(1):].isupper() and not re.search(_PROSE_PREV, seg[:m.start(1)])
                if whole or tail_ok:
                    if k not in ("invoice", "proforma") and re.search(r"\d", nxt) and re.match(r"[A-Za-z]{0,6}[-/ ]?\d", nxt):
                        break                                          # 'Purchase Order   PO-77310': label + value
                    found.append(k)
                    break
    return found


def invoice_label(text: str) -> bool:
    head = "\n".join(l.lower() for l in (text or "").splitlines()[:TOP_LINES + 10])
    return bool(re.search(INVOICE_NO_LABEL, head))


def classify_text(text: str) -> str | None:
    """Type from the page alone: the first title wins; without a title an invoice-number label means invoice; a not-invoice
    field label ('PO Number') counts only when the page has no invoice title and no invoice-number label."""
    found = title_lines(text)
    if found:
        return found[0]
    if invoice_label(text):
        return "invoice"
    head = "\n".join(l.strip().lower() for l in (text or "").splitlines()[:12] if l.strip() and not l.startswith("---"))
    if re.search(r"\bcredit note\b", head):
        return "credit_note"
    for k, p in NOT_INVOICE_WEAK.items():
        if re.search(p, head, re.M):
            return k
    if re.search(r"\binvoice\b(?!\s*(address|to\b))|rechnung|बीजक", head):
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
        if inv.get("file_error_hold"):      # readable in principle but not safely openable here: a person, never a reject
            res.append(F("D0.1", D, "File readable", "hold", inv["file_error"], dict(error=inv["file_error"], hold=True)))
        else:
            res.append(F("D0.1", D, "File readable", "reject", inv["file_error"] + " Vendor asked to resend a readable copy.", dict(error=inv["file_error"])))
        return res
    res.append(P("D0.1", D, "File readable", f"Opened {inv.get('n_pages', 1)} page(s){', skipped ' + str(inv['blank_pages']) + ' blank' if inv.get('blank_pages') else ''}.",
                 dict(pages=inv.get("n_pages"), blank=inv.get("blank_pages", 0))))
    # 2 document type. Asymmetric risk: a wrong REJECT of a real invoice is worse than a HOLD, so NOT_INVOICE needs the reader and the
    # page to agree; any conflict goes to a person. Titles come from the layout text (column gaps kept) and the grounding text.
    llm_t = ext.get("document_type") or "invoice"
    page = inv.get("page_text", "")
    layout = inv.get("title_text") or ""
    titles = title_lines(layout) or title_lines(page)
    inv_title = "invoice" in titles
    inv_label = invoice_label(layout) or invoice_label(page)
    not_titles = [k for k in titles if k in NOT_INVOICE]
    ev = dict(llm=llm_t, title=titles[0] if titles else None, titles=titles, invoice_label=inv_label)
    name = lambda k: k.replace("_", " ")  # noqa: E731
    if "proforma" in titles:
        res.append(F("D0.2", D, "Document type", "hold", "Titled PROFORMA invoice: a proforma is a quote or advance request, not a payable tax "
                     "invoice; a person checks whether a final invoice exists before anything is paid.", dict(ev, conflict="proforma")))
    elif "debit_note" in titles:
        res.append(F("D0.2", D, "Document type", "hold", "Titled DEBIT NOTE: an adjustment to an earlier invoice, not handled automatically; "
                     "a person checks it against the original invoice.", dict(ev, conflict="debit_note")))
    elif llm_t == "credit_note":
        # after the proforma / debit-note titles: a reader that calls a DEBIT NOTE a credit note would book a request for more money as a
        # vendor credit (hosted suite H09)
        res.append(P("D0.2", D, "Document type", "Document is a credit note.", ev))
    elif not_titles and not inv_title and not inv_label and (llm_t in NOT_INVOICE or not invoice_evidence(ext)):
        # page titled e.g. PURCHASE ORDER, no invoice title or invoice-number label anywhere, and the reader agrees (or found no
        # invoice number of its own and no payment details: dev-081's worst case, a PO read as an 'invoice' with invoice no = PO no)
        res.append(F("D0.2", D, "Document type", "reject", f"Classified as NOT_INVOICE ({name(not_titles[0])}); nothing to pay. The page is "
                     f"titled {name(not_titles[0]).upper()}, has no invoice title or invoice number, and the reader agrees.", ev))
    elif llm_t in NOT_INVOICE or not_titles:
        what = not_titles[0] if not_titles else llm_t
        page_says = ("is titled as an invoice" if inv_title else "carries an invoice-number label" if inv_label else
                     f"is titled {name(what).upper()}" if not_titles else "has no document title")
        also = f" (and also a {name(not_titles[0]).upper()} title)" if not_titles and (inv_title or inv_label) else ""
        res.append(F("D0.2", D, "Document type", "hold", f"Document type unclear: the reader says {name(llm_t)}, but the page {page_says}{also}; "
                     f"a person checks the document type before anything is paid (never rejected on a conflict).", dict(ev, conflict=what)))
    else:
        res.append(P("D0.2", D, "Document type", "Document is an invoice" + (" (titled " + ("invoice" if inv_title else "with an invoice number")
                     + " on the page)." if (inv_title or inv_label) else "."), ev))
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
