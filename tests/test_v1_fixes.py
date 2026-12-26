"""One test per fix from the test-v1 error analysis (2026-12-23). Offline: hand-built DB rows and extractions, no LLM, no test-set data.

Root causes of the 4 false approvals in test v1:
  test-188 handwritten correction of the total   -> D4.8 unexplained amount on the page
  test-189 stain over the invoice number         -> D4.9 mark over a field nothing independent can confirm
  test-195 stated tax rate != applied rate       -> per-row tax arithmetic (D3.7) + D3.8 payable must equal the printed total
  test-204 typo PO, second identical PO          -> PO auto-correction must be unique by content over all the vendor's open POs
Over-flagging on should-pay invoices:
  test-060/061 recurring bills, 2 contracts      -> contract looked up by the invoice's PO
  test-015/179 quantity not found on the page    -> proven by amount / unit price = 'computed', not a grounding hold
  test-198 typo PO lands on another vendor's PO  -> search the vendor's own POs
  test-094 "...9214 differs from ...9214"        -> reveal the digits that differ
"""
from __future__ import annotations

import numpy as np
from test_rules import ACCT, db, ext_ok, failed, run  # noqa: F401  (db is a pytest fixture)

from app import marks
from app.corrections import correct_po
from app.explain import rule_text
from app.grounding import PageIndex
from app.match import build_ctx
from app.normalize import fingerprint
from app.rules.d2_bank import mask_pair
from app.verify import arithmetic, prove_quantities
from datetime import date

TODAY = date(2026, 12, 21)


def _idx(words_by_line):
    """PageIndex from [[text, ...], ...] laid out as lines on page 1."""
    ws = []
    for li, line in enumerate(words_by_line):
        for wi, t in enumerate(line):
            ws.append(dict(text=t, x0=0.1 + 0.12 * wi, x1=0.2 + 0.12 * wi, y0=0.1 + 0.03 * li, y1=0.12 + 0.03 * li, conf=1.0))
    return PageIndex([dict(page=1, words=ws)])


# ---------------------------------------------------------------- test-188: handwritten correction -> unexplained amount -> HOLD
def test_handwritten_corrected_total_is_unexplained_and_holds(db):
    page = _idx([["Steel", "rod", "100", "50.00", "5,000.00"], ["Steel", "plate", "10", "1,000.00", "10,000.00"],
                 ["Subtotal", "15,000.00"], ["CGST", "@", "9%", "1,350.00"], ["SGST", "@", "9%", "1,350.00"],
                 ["TOTAL", "17,700.00"], ["16,461.00"]])                                   # the handwritten figure under the struck total
    un = marks.unexplained_amounts(page, ext_ok(), ocr=True, po_rates=[18.0])
    assert [u["text"] for u in un] == ["16,461.00"]
    rs, dec, _ = run(db, page_amounts=un)
    assert not rs["D4.8"].passed and rs["D4.8"].severity == "hold" and dec["decision"] == "HOLD"


def test_handwritten_note_that_is_not_an_amount_passes(db):
    page = _idx([["Subtotal", "15,000.00"], ["IGST", "18%", "2,700.00"], ["TOTAL", "17,700.00"], ["OK", "to", "process"], ["Page", "1", "of", "1"]])
    assert marks.unexplained_amounts(page, ext_ok(), ocr=True) == []
    rs, dec, _ = run(db, page_amounts=[])
    assert rs["D4.8"].passed and dec["decision"] == "APPROVED"


# ---------------------------------------------------------------- test-189: stain over the invoice number -> HOLD
def _page_with_box(tint: bool, band: bool):
    img = np.full((400, 600, 3), 245, np.uint8)
    if band:
        img[60:140, :] = (150, 120, 40)                          # a coloured template band behind the field (BGR teal-ish)
    img[95:105, 200:300] = 20                                    # dark text strokes
    if tint:
        import cv2
        cv2.ellipse(img, (250, 100), (70, 22), 0, 0, 360, (150, 175, 205), -1)   # translucent brown stain over the field
        img[95:105, 200:300] = 60
    return img


def test_stain_over_invoice_number_holds(db):
    bbox = [200 / 600, 92 / 400, 300 / 600, 108 / 400]
    mk = marks.marks_over_fields([_page_with_box(tint=True, band=False)], {"invoice_number": dict(grounded=True, page=1, bbox=bbox)}, text_mode=False)
    assert mk["invoice_number"]["marked"]
    rs, dec, _ = run(db, field_marks=mk)
    assert not rs["D4.9"].passed and dec["decision"] == "HOLD"


def test_coloured_template_band_is_not_a_mark():
    bbox = [200 / 600, 92 / 400, 300 / 600, 108 / 400]
    mk = marks.marks_over_fields([_page_with_box(tint=False, band=True)], {"invoice_number": dict(grounded=True, page=1, bbox=bbox)}, text_mode=False)
    assert not mk["invoice_number"]["marked"]


# ---------------------------------------------------------------- test-195: stated 2.5% + 2.5% but 6% charged per row
def test_tax_rows_must_match_their_stated_rate():
    e = ext_ok(line_items=[dict(item_code="X", description="x", quantity=1, unit_price=29640.0, amount=29640.0)], subtotal=29640.0, tax_rate=None,
               tax_amount=3556.8, total=33196.8, tax_breakdown=[dict(rate=2.5, taxable=None, tax=1778.4), dict(rate=2.5, taxable=None, tax=1778.4)])
    bad = [c for c in arithmetic(e) if not c["ok"]]
    assert bad and all(c["check"].startswith("tax row") for c in bad)
    good = dict(e, tax_amount=1482.0, total=31122.0, tax_breakdown=[dict(rate=2.5, taxable=None, tax=741.0), dict(rate=2.5, taxable=None, tax=741.0)])
    assert all(c["ok"] for c in arithmetic(good))


def test_approval_never_pays_a_different_amount_than_printed(db):
    # tax printed at 12% on an 18% PO line set: the computed payable (PO rate) differs from the printed total -> D3.8 holds
    e = ext_ok(tax_rate=None, tax_amount=1800.0, total=16800.0, tax_breakdown=[dict(rate=9.0, taxable=15000.0, tax=900.0),
                                                                              dict(rate=9.0, taxable=15000.0, tax=900.0)])
    rs, dec, _ = run(db, e)
    assert not rs["D3.8"].passed and dec["decision"] != "APPROVED"
    rs, dec, _ = run(db)                                         # printed total = computed payable -> passes
    assert rs["D3.8"].passed and dec["decision"] == "APPROVED"


# ---------------------------------------------------------------- test-204: typo PO with a second PO of identical content -> review
def _second_po(db, po_id, qty_factor=1.0):
    for ln, (code, desc, qty, price) in enumerate([("UT-ROD", "Steel rod 12mm", 100, 50.0), ("UT-PLT", "Steel plate 5mm", 10, 1000.0)], 1):
        db.insert("pos", dict(po_id=po_id, po_date="2026-11-03", vendor_id="UT1", currency="INR", line_no=ln, item_code=code, description=desc,
                              qty=qty * qty_factor, unit_price=price, tax_rate=18, amount=qty * qty_factor * price, po_total=15000, owner_contact_id="C-PO1",
                              status="open", qty_billed_to_date=0))


def test_po_typo_with_identical_second_po_is_not_corrected(db):
    _second_po(db, "PO-ZZ9")                                     # 3+ edits away from the typo, identical lines
    e = ext_ok(po_number="PO-UTX")
    c = correct_po(build_ctx(db, e, TODAY), e)
    assert c["po_id"] is None and c.get("ambiguous_content") and set(c["candidates"]) == {"PO-UT1", "PO-ZZ9"}
    rs, dec, _ = run(db, e)
    assert dec["decision"] == "HOLD"


def test_po_typo_with_second_po_of_larger_quantities_is_corrected(db):
    _second_po(db, "PO-ZZ9", qty_factor=2.0)                     # same items, larger quantities: only PO-UT1 fits exactly
    e = ext_ok(po_number="PO-UTX")
    c = correct_po(build_ctx(db, e, TODAY), e)
    assert c["po_id"] == "PO-UT1"


# ---------------------------------------------------------------- test-198: typo lands on ANOTHER vendor's PO -> search own POs
def test_printed_po_of_another_vendor_is_corrected_to_own_po(db):
    db.insert("pos", dict(po_id="PO-UT2", po_date="2026-11-01", vendor_id="UT2", currency="INR", line_no=1, item_code="OM-1", description="other",
                          qty=1, unit_price=10.0, tax_rate=18, amount=10.0, po_total=10.0, owner_contact_id="C-PO1", status="open", qty_billed_to_date=0))
    e = ext_ok(po_number="PO-UT2")                               # one character off our PO-UT1, and it exists for vendor UT2
    ctx = build_ctx(db, e, TODAY)
    assert ctx.po_vendor_mismatch
    c = correct_po(ctx, e)
    assert c["po_id"] == "PO-UT1"


# ---------------------------------------------------------------- test-060/061: two recurring contracts for one vendor
def test_recurring_bill_on_second_contract_is_exempt(db):
    for ln, po in ((1, "PO-RC1"), (1, "PO-RC2")):
        db.insert("pos", dict(po_id=po, po_date="2026-01-05", vendor_id="UT1", currency="INR", line_no=ln, item_code="UT-SVC", description="Monthly service",
                              qty=12, unit_price=1000.0, tax_rate=18, amount=12000.0, po_total=12000.0, owner_contact_id="C-PO1", status="open",
                              qty_billed_to_date=10))
        db.insert("grn", dict(grn_id=f"GRN-{po}", po_id=po, line_no=1, item_code="UT-SVC", qty_received=12, received_date="2026-12-01"))
        db.insert("contracts", dict(contract_id=f"CT-{po}", vendor_id="UT1", po_id=po, description="Monthly service", billing_cycle="monthly",
                                    amount=1000, start_date="2026-01-01", end_date="2026-12-31", invoice_prefix="UTS"))
    lines = [dict(item_code="UT-SVC", description="Monthly service", quantity=1, unit_price=1000.0, amount=1000.0, quantity_printed=True)]
    e = ext_ok(po_number="PO-RC2", invoice_number="UTS-M0351", billing_period="Nov 2026", line_items=lines, subtotal=1000.0, tax_amount=180.0, total=1180.0)
    db.insert("paid_invoices", dict(vendor_id="UT1", invoice_no="UTS-M0350", invoice_date="2026-10-28", po_id="PO-RC2", amount=1180.0, currency="INR",
                                    payment_ref="UTR9", paid_date="2026-11-20", bank_account=ACCT, sha256="c" * 64,
                                    fingerprint=fingerprint("UT1", "PO-RC2", lines, 1180.0), billing_period="Oct 2026"))
    rs, dec, _ = run(db, e)
    assert rs["D1.4"].passed, failed(rs)                         # the first contract (PO-RC1) used to be the only one looked at


# ---------------------------------------------------------------- test-015/179: quantity proven by arithmetic
def test_quantity_not_on_page_is_computed_when_arithmetic_proves_it():
    e = ext_ok()
    prov = {"line_items.0.quantity": dict(grounded=False), "line_items.0.unit_price": dict(grounded=True), "line_items.0.amount": dict(grounded=True),
            "line_items.1.quantity": dict(grounded=False), "line_items.1.unit_price": dict(grounded=True), "line_items.1.amount": dict(grounded=False)}
    fills = prove_quantities(e, prov)
    assert [f["field"] for f in fills] == ["line_items.0.quantity"] and fills[0]["source"] == "computed"   # line 2: amount not on page -> no proof


# ---------------------------------------------------------------- test-094: masked accounts that look the same
def test_masked_accounts_reveal_the_differing_digits():
    a, b = mask_pair("62897154269214", "62691154269214")
    assert a != b and a.endswith("9214") and b.endswith("9214") and (a, b) == ("xx8x7xxxxx9214", "xx6x1xxxxx9214")
    txt = rule_text(dict(rule_id="D2.1", evidence=dict(invoice=a, master=b), message=""), "INR")
    assert a in txt and b in txt and "same last four" in txt


# ---------------------------------------------------------------- dev-050: NOT_INVOICE on an unreadable page -> HOLD, not REJECT
def test_not_invoice_on_unreadable_page_holds_instead_of_rejecting(db):
    q = dict(kind="scan", usable=False, blur=2.0, rotation=0, skew=0.0, perspective=False)
    rs, dec, _ = run(db, ext_ok(document_type="other"), quality=q, readers=dict(ocr=dict(ok=True), vision=dict(ok=True)),
                     page_text="DELIVERY CHALLAN")
    assert rs["D0.2"].severity == "hold" and dec["decision"] == "HOLD"
    assert "could not be read reliably" in rs["D0.2"].message


def test_not_invoice_on_readable_page_still_rejects(db):
    rs, dec, _ = run(db, ext_ok(document_type="quotation"), page_text="QUOTATION\nQuote No: Q-1")
    assert rs["D0.2"].severity == "reject" and dec["decision"] == "REJECTED"
