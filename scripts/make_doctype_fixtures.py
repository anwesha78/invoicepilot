"""Regression fixtures for the D0.2 document-type bug found in hosted use (2026-12-25): a born-digital TAX INVOICE that prints a PO
number was rejected as a purchase order. Writes text-layer PDFs to tests/fixtures/ (reportlab, dev dependency):

  doctype_tax_invoice_po_label.pdf      'Purchase Order:  PO-77310' header field ABOVE the 'TAX INVOICE' title (path A)
  doctype_tax_invoice_qualified.pdf     title 'TAX INVOICE - ORIGINAL FOR RECIPIENT' + a 'PO Number' field (path B)
  doctype_real_purchase_order.pdf       a real purchase order (title PURCHASE ORDER, PO number, totals): must stay NOT_INVOICE

The vendor (Sri Ganesh Office Solutions) and PO-77310 are deliberately NOT in the master data: the invoices should HOLD on D4.6/D4.7.

  .venv/bin/python scripts/make_doctype_fixtures.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.normalize import gstin_checksum  # noqa: E402

OUT = ROOT / "tests" / "fixtures"
GSTIN = "27ABGFS4418K1Z" + gstin_checksum("27ABGFS4418K1Z")          # valid check character, vendor not in master
BUYER_GSTIN = "29AAPCA4821K1Z9"
LINES = [("SG-A4R", "A4 copier paper 75 gsm (ream)", 120, 245.00), ("SG-TNR", "Toner cartridge 88A", 6, 3150.00),
         ("SG-FIL", "Box file, foolscap", 40, 95.00)]


def _amounts():
    sub = sum(q * p for _, _, q, p in LINES)
    tax = round(sub * 0.18, 2)
    return sub, tax, round(sub + tax, 2)


def _inr(v):
    s = f"{v:,.2f}"
    return s


def _vendor(c, y):
    c.setFont("Helvetica-Bold", 13)
    c.drawString(40, y, "Sri Ganesh Office Solutions")
    c.setFont("Helvetica", 9)
    c.drawString(40, y - 14, "14 Market Yard Road, Pune 411037, Maharashtra")
    c.drawString(40, y - 26, f"GSTIN: {GSTIN}")
    c.drawString(40, y - 38, "Email: accounts@sriganeshoffice.in   Tel: +91 20 2426 7781")


def _meta(c, y, rows):
    c.setFont("Helvetica", 9)
    for i, (k, v) in enumerate(rows):
        c.drawString(360, y - 12 * i, k)
        c.drawString(470, y - 12 * i, v)


def _table(c, y, title_word="Amount"):
    c.setFont("Helvetica-Bold", 9)
    for x, h in ((40, "#"), (60, "Item Code"), (130, "Description"), (350, "Qty"), (400, "Rate"), (480, title_word)):
        c.drawString(x, y, h)
    c.setFont("Helvetica", 9)
    for i, (code, desc, q, p) in enumerate(LINES, 1):
        yy = y - 14 * i
        c.drawString(40, yy, str(i)); c.drawString(60, yy, code); c.drawString(130, yy, desc)
        c.drawRightString(370, yy, str(q)); c.drawRightString(450, yy, _inr(p)); c.drawRightString(550, yy, _inr(q * p))
    sub, tax, tot = _amounts()
    yy = y - 14 * (len(LINES) + 2)
    for k, v in (("Taxable Value", sub), ("CGST @ 9%", tax / 2), ("SGST @ 9%", tax / 2), ("TOTAL (INR)", tot)):
        c.drawString(380, yy, k); c.drawRightString(550, yy, _inr(v)); yy -= 13
    return yy


def _bill_to(c, y):
    c.setFont("Helvetica-Bold", 9); c.drawString(40, y, "Bill To:")
    c.setFont("Helvetica", 9)
    c.drawString(40, y - 12, "Aurora Precision Manufacturing Pvt Ltd")
    c.drawString(40, y - 24, "Plot 42, KIADB Industrial Area, Doddaballapur, Bengaluru 561203")
    c.drawString(40, y - 36, f"GSTIN: {BUYER_GSTIN}")


def _bank(c, y):
    c.setFont("Helvetica-Bold", 9); c.drawString(40, y, "Bank details for payment")
    c.setFont("Helvetica", 9)
    for i, s in enumerate(("Account name: Sri Ganesh Office Solutions", "Account no.: 50200071844213", "IFSC: HDFC0001877",
                           "Bank: HDFC Bank")):
        c.drawString(40, y - 12 * (i + 1), s)


def invoice(path: Path, variant: str):
    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    _vendor(c, H - 50)
    meta = [("Invoice No.", "SGOS/2026-27/0418"), ("Invoice Date", "18/12/2026"), ("Terms", "Net 30")]
    if variant == "po_label":
        # path A: a 'Purchase Order:' field label in the header block, ABOVE the document title
        _meta(c, H - 50, [("Purchase Order:", "PO-77310")] + meta)
        c.setFont("Helvetica-Bold", 16); c.drawCentredString(W / 2, H - 130, "TAX INVOICE")
    else:
        # path B: a qualified GST title that the old title pattern did not accept, plus a 'PO Number' field
        c.setFont("Helvetica-Bold", 14); c.drawCentredString(W / 2, H - 30, "TAX INVOICE - ORIGINAL FOR RECIPIENT")
        _meta(c, H - 50, meta + [("PO Number", "PO-77310")])
    _bill_to(c, H - 160)
    y = _table(c, H - 220)
    c.setFont("Helvetica", 8)
    c.drawString(40, y - 10, "Amount in words: Rupees Sixty-One Thousand Four Hundred Seventy-Eight Only")
    _bank(c, y - 40)
    c.drawString(40, 60, "For Sri Ganesh Office Solutions - Authorised Signatory")
    c.save()


def purchase_order(path: Path):
    """A buyer's purchase order: titled PURCHASE ORDER, PO number, delivery terms, totals; no invoice title, no invoice number."""
    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    c.setFont("Helvetica-Bold", 13); c.drawString(40, H - 50, "Aurora Precision Manufacturing Pvt Ltd")
    c.setFont("Helvetica", 9)
    c.drawString(40, H - 64, "Plot 42, KIADB Industrial Area, Doddaballapur, Bengaluru 561203")
    c.drawString(40, H - 76, f"GSTIN: {BUYER_GSTIN}")
    c.setFont("Helvetica-Bold", 16); c.drawCentredString(W / 2, H - 110, "PURCHASE ORDER")
    _meta(c, H - 140, [("PO Number:", "PO-77310"), ("PO Date:", "10/12/2026"), ("Delivery by:", "20/12/2026"), ("Terms:", "Net 30")])
    c.setFont("Helvetica-Bold", 9); c.drawString(40, H - 140, "Supplier:")
    c.setFont("Helvetica", 9)
    c.drawString(40, H - 152, "Sri Ganesh Office Solutions, Pune")
    c.drawString(40, H - 164, f"GSTIN: {GSTIN}")
    y = _table(c, H - 220)
    c.setFont("Helvetica", 8)
    c.drawString(40, y - 10, "Please quote the PO number on your invoice. Deliver to Stores, Gate 2.")
    c.drawString(40, 60, "For Aurora Precision Manufacturing Pvt Ltd - Purchase Manager")
    c.save()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    invoice(OUT / "doctype_tax_invoice_po_label.pdf", "po_label")
    invoice(OUT / "doctype_tax_invoice_qualified.pdf", "qualified")
    purchase_order(OUT / "doctype_real_purchase_order.pdf")
    print("written:", *sorted(p.name for p in OUT.glob("doctype_*.pdf")))
