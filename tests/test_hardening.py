"""Pre-submission hardening (post-evaluation, 2026-12-26; verified on dev and the hosted robustness suite only, not measured on test).

1. D0.2 on the real hosted-use file tests/fixtures/Unseen_Test_Invoice_Shree_Ganesh.pdf, still REJECTED as a purchase order after
   53189c1. Root cause: D0.2 read titles from the grounding text, where words are joined with single spaces and two visual lines can
   interleave; 'TAX INVOICE' shares the seller's line there, so no title was found, the 'Invoice No' label was broken
   ('Invoice Invoice Date: No:'), and the field label 'PO Number' decided the type. Now titles come from the layout text (column gaps
   kept), a capitalised title at the end of the seller's line counts, and NOT_INVOICE needs the reader and the page to agree.
2. Arithmetic errors are reported without a PO (hosted suite T05). 3. Two invoices without page numbers are split (T08).
4. Live-demo safety: oversized images hold, an internal error holds (never an error screen). 5. Sandbox onboarding.
"""
from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from app import config, llm, pipeline, sandbox
from app.db import init_db
from app.grounding import PageIndex
from app.readers.text import layout_text, pdf_words
from app.rules import d0_intake
from app.schema import InvoiceExtraction

FIX = Path(__file__).parent / "fixtures"
REAL = "Unseen_Test_Invoice_Shree_Ganesh.pdf"
HS = FIX / "hosted_suite"


def _texts(path: Path):
    p = pdf_words(path.read_bytes())
    return PageIndex(p).full_text, layout_text(p)


def real_ext(**kw):
    """What the reader returned for the real file (live run, 2026-12-26): every field correct."""
    lines = [("Ergonomic office chair, mesh back", 6, 4850.0), ("A4 copier paper 75 gsm (ream of 500)", 40, 285.0),
             ("Whiteboard 4 x 3 ft, magnetic", 2, 3200.0), ("USB-C docking station, 8-in-1", 5, 2499.0)]
    e = dict(document_type="invoice", vendor_name="Shree Ganesh Office Supplies LLP", vendor_tax_id="06AAQFS4821K1ZS",
             invoice_number="SGOS/2026-27/0418", invoice_date="2026-12-22", due_date="2027-01-21", payment_terms="Net 30", po_number="PO-77310",
             currency="INR", billing_period=None,
             line_items=[dict(item_code=None, description=d, quantity=q, unit_price=p, amount=round(q * p, 2), quantity_printed=True) for d, q, p in lines],
             extra_charges=[], subtotal=59395.0, tax_rate=18.0, tax_amount=10691.1,
             tax_breakdown=[dict(rate=9.0, taxable=59395.0, tax=5345.55), dict(rate=9.0, taxable=59395.0, tax=5345.55)],
             prices_include_tax=False, discount=None, total=70086.1, amount_in_words=None, original_invoice_ref=None, irn=None,
             bank=dict(account_holder="Shree Ganesh Office Supplies LLP", account_number="50200084216397", ifsc="HDFC0001234", swift=None,
                       bank_name="HDFC Bank, Sector 9 Panchkula"),
             confidence=dict(vendor_name=1, invoice_number=1, invoice_date=1, po_number=1, line_items=1, total=1, bank=1))
    e.update(kw)
    return e


def d02(page, layout, ext):
    return next(r for r in d0_intake.check(dict(ext=ext, page_text=page, title_text=layout, n_pages=1)) if r.rule_id == "D0.2")


# ---------------------------------------------------------------- 1. D0.2 on the real file
def test_real_file_root_cause_is_the_grounding_text():
    page, layout = _texts(FIX / REAL)
    assert "Invoice Invoice Date: No:" in page                       # the interleaved line that broke the label
    assert layout.splitlines()[1].endswith("TAX INVOICE") and "   TAX INVOICE" in layout.splitlines()[1]
    assert d0_intake.title_lines(layout) == ["invoice"] and d0_intake.title_lines(page) == ["invoice"]


def test_real_file_is_an_invoice():
    page, layout = _texts(FIX / REAL)
    for kw in (dict(page=page, layout=layout), dict(page=page, layout=""), dict(page="", layout=layout)):
        r = d02(kw["page"], kw["layout"], real_ext())
        assert r.passed, r.message


@pytest.mark.parametrize("reader", ["purchase_order", "quotation", "other", "receipt"])
def test_real_file_never_rejected_whatever_the_reader_says(reader):
    page, layout = _texts(FIX / REAL)
    r = d02(page, layout, real_ext(document_type=reader))
    assert not r.passed and r.severity == "hold", r.message


@pytest.mark.parametrize("name,kind", [("T02_Purchase_Order.pdf", "purchase_order"), ("T03_Quotation.pdf", "quotation"),
                                       ("H14_purchase_order_left.pdf", "purchase_order"), ("H15_estimate.pdf", "quotation"),
                                       ("H11_payment_receipt.pdf", "receipt"), ("H13_delivery_challan.pdf", "delivery_challan")])
def test_real_not_invoices_rejected_only_when_reader_agrees(name, kind):
    page, layout = _texts(HS / name)
    r = d02(page, layout, real_ext(document_type=kind if kind != "delivery_challan" else "other", invoice_number=None, bank={}))
    assert not r.passed and r.severity == "reject", r.message
    # the same page with a reader that says 'invoice' AND found its own invoice number + payment details: a person checks
    r = d02(page, layout, real_ext())
    assert not r.passed and r.severity == "hold", r.message


def test_title_rules():
    t = d0_intake.title_lines
    assert t("Shree Ganesh Office Supplies LLP TAX INVOICE") == ["invoice"]          # title on the seller's line, no gap
    assert t("Suryoday Tooling Industries - TAX INVOICE") == ["invoice"]
    assert t("Please quote this PO number on your invoice") == []                     # running text
    assert t("Bill To:\nInvoice No: 12\nPO Number: PO-1\nInvoice Date: 1-1-2026") == []
    assert t("PROFORMA INVOICE") == ["proforma"] and t("DEBIT NOTE") == ["debit_note"]
    assert t("RECHNUNG / INVOICE") == ["invoice", "invoice"] and t("STATEMENT OF ACCOUNT") == ["statement"]
    assert t("DELIVERY CHALLAN") == ["delivery_challan"]
    assert d0_intake.invoice_label("Invoice #: BF-1") and d0_intake.invoice_label("Invoice No. 12") and not d0_intake.invoice_label("Bill To:")


def test_proforma_and_debit_note_hold():
    for title, conflict in (("PROFORMA INVOICE", "proforma"), ("DEBIT NOTE", "debit_note")):
        r = d02(title, title, real_ext())
        assert not r.passed and r.severity == "hold" and r.evidence["conflict"] == conflict


def test_reader_alone_never_rejects():
    r = d02("Acme Traders\nBill To: Northwind", "", real_ext(document_type="purchase_order", invoice_number=None))
    assert r.severity == "hold"


# ---------------------------------------------------------------- 2-3. arithmetic without a PO; split on invoice number
def test_split_on_a_new_invoice_number_without_page_numbers():
    pages = pdf_words((HS / "T08_Two_Invoices_One_PDF.pdf").read_bytes())
    assert pipeline.split_documents(pages) == [[0], [1]]
    pages = pdf_words((HS / "H18_continuation_same_number.pdf").read_bytes())      # same number on page 2: one invoice
    assert pipeline.split_documents(pages) == [[0, 1]]
    pages = pdf_words((HS / "H16_multipage_64_lines.pdf").read_bytes())
    assert pipeline.split_documents(pages) == [[0, 1, 2]]


@pytest.fixture()
def stub(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "UPLOADS", tmp_path)
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    st = dict(ext=real_ext())
    monkeypatch.setattr(llm, "extract_text", lambda t, spec=None: llm.LLMResult(InvoiceExtraction.model_validate(st["ext"]), spec or "groq:x", 1.0, False))
    monkeypatch.setattr(llm, "reextract", lambda *a, **k: llm.LLMResult(InvoiceExtraction.model_validate(st["ext"]), "groq:x", 1.0, False))
    return st


def run(db, path: Path, **kw):
    return pipeline.process(db, path.read_bytes(), path.name, None, opts=pipeline.Options(today=date(2026, 12, 21), **kw))


def test_real_file_end_to_end_holds_on_vendor_and_po(stub, tmp_path):
    r = run(init_db(tmp_path / "a.db"), FIX / REAL, act=False)
    bad = {x["rule_id"] for x in r["rules"] if not x["passed"] and x["severity"] != "info"}
    assert r["decision"] == "HOLD" and bad == {"D4.6", "D4.7"}, r["reason"]


def test_arithmetic_error_reported_without_a_po(stub, tmp_path):
    e = real_ext()
    e["line_items"][1]["amount"] = 13400.0                   # 40 x 285 = 11,400 printed as 13,400
    e.update(subtotal=61395.0, total=72086.1)
    stub["ext"] = e
    r = run(init_db(tmp_path / "a.db"), FIX / REAL, act=False)
    d37 = next(x for x in r["rules"] if x["rule_id"] == "D3.7")
    assert r["decision"] == "HOLD" and not d37["passed"] and "should be 11,400.00" in d37["message"], d37


# ---------------------------------------------------------------- 4. live-demo safety
def test_internal_error_holds_never_errors(stub, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("simulated failure")
    monkeypatch.setattr(pipeline, "_process_doc", boom)
    db = init_db(tmp_path / "a.db")
    r = run(db, FIX / REAL, act=False)
    assert r["decision"] == "HOLD" and r.get("system_error") and "nothing is paid" in r["reason"]
    assert db.q1("SELECT status, decision FROM runs WHERE run_id=?", (r["run_id"],)) == dict(status="done", decision="HOLD")


def test_every_reader_out_of_quota_holds(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "UPLOADS", tmp_path)
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "_call", lambda spec, *a, **k: llm.LLMResult(None, spec, 0.0, False, error="Quota: RateLimitError: 429 rate limit"))
    r = run(init_db(tmp_path / "a.db"), FIX / REAL, act=False)
    assert r["decision"] == "HOLD" and "out of free-tier quota" in r["reason"], r["reason"]


def test_big_jpeg_is_decoded_reduced(monkeypatch):
    import cv2
    img = np.full((5200, 3800, 3), 235, np.uint8)
    cv2.putText(img, "TAX INVOICE", (200, 400), cv2.FONT_HERSHEY_SIMPLEX, 8, (0, 0, 0), 12)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    out = pipeline._decode_image(buf.tobytes(), 1800)
    assert out.shape[:2] == (2600, 1900)                       # decoded at 1/2: never the full 5200 x 3800 bitmap


def test_huge_non_jpeg_image_holds_not_rejects(tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(config, "READER_MODE", "cloud")
    monkeypatch.setattr(config, "UPLOADS", tmp_path)
    b = io.BytesIO()
    Image.new("L", (7000, 6000), 255).save(b, format="PNG")     # 42 MP
    r = pipeline.process(init_db(tmp_path / "a.db"), b.getvalue(), "huge.png", None, opts=pipeline.Options(today=date(2026, 12, 21), act=False))
    assert r["decision"] == "HOLD" and "too large" in r["reason"], r["reason"]


# ---------------------------------------------------------------- 5. sandbox onboarding
def test_sandbox_onboarding_then_every_defence_still_runs(stub, tmp_path):
    db = init_db(tmp_path / "a.db")
    first = run(db, FIX / REAL, act=False)
    assert first["decision"] == "HOLD"
    el = sandbox.eligibility(db, first["run_id"])
    assert el["ok"] and not el["vendor_known"] and not el["po_known"], el
    out = sandbox.onboard(db, first["run_id"], "tester", date(2026, 12, 21))
    assert db.q1("SELECT bank_change_verified_by, split FROM vendors WHERE vendor_id=?", (out["vendor"]["vendor_id"],)) == \
        dict(bank_change_verified_by=sandbox.LABEL, split="sandbox")
    assert db.q1("SELECT count(*) n FROM grn WHERE po_id='PO-77310'")["n"] == 4
    assert db.q1("SELECT event FROM audit_log WHERE run_id=? AND event='sandbox_onboard'", (first["run_id"],))
    db.x("UPDATE runs SET superseded=1 WHERE run_id=?", (first["run_id"],))
    second = run(db, FIX / REAL, act=True)
    assert second["decision"] == "APPROVED", second["reason"]
    # the same invoice again -> duplicate
    third = run(db, FIX / REAL, act=False)
    assert third["decision"] == "REJECTED" and "D1" in third["reason"], third["reason"]
    # a new invoice from that vendor with a different bank account -> frozen, never approved
    e = real_ext(invoice_number="SGOS/2026-27/0431", invoice_date="2026-12-24", po_number=None,
                 bank=dict(account_number="91802004455123", ifsc="UTIB0003391", bank_name="Axis Bank"))
    e["line_items"] = [dict(item_code=None, description="A4 copier paper 75 gsm (ream of 500)", quantity=20, unit_price=285.0, amount=5700.0,
                            quantity_printed=True)]
    e.update(subtotal=5700.0, tax_amount=1026.0, total=6726.0, tax_breakdown=[dict(rate=9.0, taxable=5700.0, tax=513.0)] * 2)
    stub["ext"] = e
    fourth = run(db, HS / "T01_Invoice_No_PO.pdf", act=False)
    assert fourth["decision"] == "HOLD" and fourth.get("freeze", True) and "D2.1" in fourth["reason"], fourth["reason"]
    assert "D1." not in fourth["reason"].split("|")[0][:60]


def test_sandbox_refuses_anything_but_unknown_vendor_or_po(stub, tmp_path):
    db = init_db(tmp_path / "a.db")
    stub["ext"] = real_ext(vendor_tax_id="06AAQFS4821K1ZA")    # GSTIN check character fails -> D0.5 hold as well
    r = run(db, FIX / REAL, act=False)
    el = sandbox.eligibility(db, r["run_id"])
    assert not el["ok"] and "D0.5" in el["why"]
    with pytest.raises(ValueError):
        sandbox.onboard(db, r["run_id"], "tester", date(2026, 12, 21))


def test_reset_demo_removes_sandbox_records(tmp_path, monkeypatch):
    from app import resolve
    monkeypatch.setattr(config, "RUNTIME", tmp_path)
    monkeypatch.setattr(config, "DEMO_DB", tmp_path / "demo.db")
    monkeypatch.setattr(config, "UPLOADS", tmp_path / "up")
    resolve.reset_demo()
    from app.db import DB
    d = DB(config.DEMO_DB)
    d.insert("vendors", dict(vendor_id="SBX001", legal_name="x", split="sandbox"))
    resolve.reset_demo()
    assert DB(config.DEMO_DB).q1("SELECT count(*) n FROM vendors WHERE split='sandbox'")["n"] == 0


def test_sandbox_through_the_api(stub, tmp_path, monkeypatch):
    """Upload -> HOLD (D4.6/D4.7) -> run detail offers the button -> onboard -> automatic re-check APPROVED; /api/status answers."""
    import time
    from fastapi.testclient import TestClient
    from app import api, resolve
    monkeypatch.setattr(config, "RUNTIME", tmp_path)
    monkeypatch.setattr(config, "DEMO_DB", tmp_path / "demo.db")
    monkeypatch.setattr(config, "PUBLIC_MODE", False)
    monkeypatch.setattr(config, "UPLOADS", tmp_path / "up")      # reset_demo empties the uploads folder
    resolve.reset_demo()
    c = TestClient(api.app)

    def wait(rid):
        for _ in range(200):
            j = c.get(f"/api/runs/{rid}").json()
            if j.get("status") == "done":
                return j
            time.sleep(0.05)
        raise AssertionError("run did not finish")
    rid = c.post("/api/process", files={"file": (REAL, (FIX / REAL).read_bytes(), "application/pdf")}).json()["run_id"]
    j = wait(rid)
    assert j["decision"] == "HOLD" and j["sandbox"]["ok"], j["sandbox"]
    out = c.post(f"/api/runs/{rid}/sandbox-onboard").json()
    j2 = wait(out["rerun"])
    assert j2["decision"] == "APPROVED", j2["reason"]
    assert any(a["event"] == "sandbox_recheck" for a in j2["audit"])
    assert c.get(f"/api/runs/{rid}").json()["sandbox"]["ok"] is False          # parent superseded: no second onboarding
    s = c.get("/api/status").json()
    assert set(s) >= {"text_pdfs", "scans", "models", "message"}


def test_debit_note_read_as_credit_note_still_holds():
    """H09: the reader called a DEBIT NOTE a credit note; that would book a request for more money as a vendor credit."""
    r = d02("Thamirabarani Cooling Technologies   DEBIT NOTE", "", real_ext(document_type="credit_note"))
    assert not r.passed and r.severity == "hold" and r.evidence["conflict"] == "debit_note"
    assert d02("Acme Ltd   CREDIT NOTE", "", real_ext(document_type="credit_note")).passed


def test_iban_printed_in_groups_is_grounded():
    """H06 / H22: 'IBAN: DE29 8545 3090 8871 4741 56' is 6 words; the ID search joined at most 5."""
    words = [dict(text=t, x0=0.1 + 0.06 * i, x1=0.15 + 0.06 * i, y0=0.5, y1=0.51, conf=1.0)
             for i, t in enumerate("IBAN: SE45 5000 0000 0583 9825 7466".split())]
    idx = PageIndex([dict(page=1, width=1, height=1, words=words)])
    assert idx.find_id("SE45 5000 0000 0583 9825 7466") and idx.find_id("SE4550000000058398257466")


def test_sandbox_refuses_a_bank_account_that_belongs_to_a_known_vendor(stub, tmp_path):
    """Onboarding cannot be used to attach a known vendor's bank account to a new name (D1.6 fails, so the run is not eligible)."""
    db = init_db(tmp_path / "a.db")
    stub["ext"] = real_ext(bank=dict(account_number="39476939884126", ifsc="UTIB0329069", bank_name="Axis Bank"))   # Suryoday's account
    r = run(db, FIX / REAL, act=False)
    el = sandbox.eligibility(db, r["run_id"])
    assert not el["ok"], el


def test_title_read_into_the_vendor_name_is_removed():
    """H05: 'Nilgiri Fresh Foods - TAX INVOICE' (title printed on the seller's line) was read as the vendor name."""
    from app.normalize import strip_doc_title as s
    assert s("Nilgiri Fresh Foods - TAX INVOICE") == "Nilgiri Fresh Foods"
    assert s("Invoice Solutions Pvt Ltd") == "Invoice Solutions Pvt Ltd" and s("Sri Ram Bill of Supply Traders") == "Sri Ram Bill of Supply Traders"
    assert s("INVOICE") == "INVOICE"
