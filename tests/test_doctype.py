"""Post-evaluation fix (found in hosted use, 2026-12-25; verified on dev only, not measured on test): a born-digital TAX INVOICE that
prints a PO number (SGOS/2026-27/0418, PO-77310) was REJECTED by D0.2 as a purchase order although the reader said 'invoice'.

Root cause: D0.2's title check overrode the reader. The title 'TAX INVOICE - ORIGINAL FOR RECIPIENT' was not accepted as a title, so
a fallback search ran that matched the field label 'PO Number' before it looked for 'invoice'; a 'Purchase Order:' label alone on a
line also counted as a title. Fixtures: tests/fixtures/doctype_*.pdf (scripts/make_doctype_fixtures.py).

Also here: the 'Replayed from cache' badge showed on live runs (the cached flag was only updated for cloud-mode scans)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app import config, llm, pipeline
from app.db import init_db
from app.grounding import PageIndex
from app.readers.text import pdf_words
from app.rules import d0_intake
from app.schema import InvoiceExtraction

FIX = Path(__file__).parent / "fixtures"
INVOICES = ["doctype_tax_invoice_po_label.pdf", "doctype_tax_invoice_qualified.pdf"]
PO = "doctype_real_purchase_order.pdf"
CONF = dict(vendor_name=1, invoice_number=1, invoice_date=1, po_number=1, line_items=1, total=1, bank=1)


def _page_text(name):
    return PageIndex(pdf_words((FIX / name).read_bytes())).full_text


def _invoice_ext(**kw):
    from scripts.make_doctype_fixtures import GSTIN, LINES
    e = dict(document_type="invoice", vendor_name="Sri Ganesh Office Solutions", vendor_tax_id=GSTIN, invoice_number="SGOS/2026-27/0418",
             invoice_date="2026-12-18", due_date=None, payment_terms="Net 30", po_number="PO-77310", currency="INR", billing_period=None,
             line_items=[dict(item_code=c, description=d, quantity=q, unit_price=p, amount=q * p, quantity_printed=True) for c, d, q, p in LINES],
             extra_charges=[], subtotal=52100.0, tax_rate=18.0, tax_amount=9378.0, tax_breakdown=[], prices_include_tax=False, discount=None,
             total=61478.0, amount_in_words="Rupees Sixty-One Thousand Four Hundred Seventy-Eight Only", original_invoice_ref=None, irn=None,
             bank=dict(account_holder="Sri Ganesh Office Solutions", account_number="50200071844213", ifsc="HDFC0001877", swift=None,
                       bank_name="HDFC Bank"), confidence=CONF)
    e.update(kw)
    return e


def _d02(page, ext):
    return next(r for r in d0_intake.check(dict(ext=ext, page_text=page, n_pages=1)) if r.rule_id == "D0.2")


@pytest.mark.parametrize("name", INVOICES)
def test_tax_invoice_printing_a_po_number_is_an_invoice(name):
    r = _d02(_page_text(name), _invoice_ext())
    assert r.passed, r.message


@pytest.mark.parametrize("name", INVOICES)
def test_reader_says_po_on_a_titled_invoice_holds_not_rejects(name):
    """Reader's type guess contradicts an invoice title + invoice evidence: neither rejected nor approved, a person checks."""
    r = _d02(_page_text(name), _invoice_ext(document_type="purchase_order"))
    assert not r.passed and r.severity == "hold" and r.evidence.get("conflict") == "purchase_order", r.message


def test_real_purchase_order_still_rejected_even_if_the_reader_says_invoice():
    page = _page_text(PO)
    # worst case seen on dev-081: the reader calls the PO an invoice and copies the PO number into invoice_number
    for ext in (_invoice_ext(document_type="purchase_order", invoice_number=None, bank={}),
                _invoice_ext(document_type="invoice", invoice_number="PO-77310", bank={})):
        r = _d02(page, ext)
        assert not r.passed and r.severity == "reject", r.message


def test_field_labels_are_not_titles():
    assert d0_intake.title_lines("Acme Ltd   Purchase Order:   PO-77310\nTAX INVOICE") == ["invoice"]
    assert d0_intake.title_lines("Purchase Order:\nPO-77310\nTAX INVOICE") == ["invoice"]
    assert d0_intake.classify_text("Acme Ltd\nInvoice No. 12\nPO Number PO-1") == "invoice"
    assert d0_intake.classify_text("Acme Ltd\nPO Number PO-1\nDeliver by 20/12") == "purchase_order"      # no invoice label: still a PO
    assert d0_intake.classify_text("PURCHASE ORDER\nPO Number: PO-1") == "purchase_order"
    assert d0_intake.classify_text("Tax Invoice - Duplicate for Transporter") == "invoice"
    assert d0_intake.classify_text("QUOTATION\nQuote No. Q-1") == "quotation"


# ---------------------------------------------------------------- end to end (reader stubbed) + the replay flag
@pytest.fixture()
def stub_reader(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "UPLOADS", tmp_path)
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    state = dict(cached=False, ext=_invoice_ext())

    def text(t, spec=None):
        return llm.LLMResult(InvoiceExtraction.model_validate(state["ext"]), spec or "groq:x", 1.0, state["cached"])

    monkeypatch.setattr(llm, "extract_text", text)
    monkeypatch.setattr(llm, "reextract", lambda *a, **k: llm.LLMResult(None, "groq:x", 1.0, False, error="not needed"))
    return state


def _process(tmp_path, name):
    db = init_db(tmp_path / "t.db")
    r = pipeline.process(db, (FIX / name).read_bytes(), name, None, opts=pipeline.Options(today=date(2026, 12, 21), act=False))
    return r, db.q1("SELECT llm_cached FROM runs WHERE run_id=?", (r["run_id"],))["llm_cached"]


@pytest.mark.parametrize("name", INVOICES)
def test_hosted_bug_invoice_holds_on_vendor_and_po_not_rejected(stub_reader, tmp_path, name):
    r, cached = _process(tmp_path, name)
    failed = {x["rule_id"] for x in r["rules"] if not x["passed"] and x["severity"] == "hold"}
    assert r["decision"] == "HOLD" and {"D4.6", "D4.7"} <= failed, r["reason"]
    assert "D0.2" not in {x["rule_id"] for x in r["rules"] if not x["passed"]}
    assert cached == 0                    # read live -> never labelled a replay


def test_real_purchase_order_rejected_end_to_end(stub_reader, tmp_path):
    stub_reader["ext"] = _invoice_ext(document_type="purchase_order", invoice_number=None, bank={})
    r, _ = _process(tmp_path, PO)
    assert r["decision"] == "REJECTED" and "D0.2" in r["reason"], r["reason"]


def test_replay_flag_only_when_every_answer_was_recorded(stub_reader, tmp_path):
    stub_reader["cached"] = True
    _, cached = _process(tmp_path, INVOICES[0])
    assert cached == 1


def test_not_invoice_task_names_the_decided_type(stub_reader, tmp_path, monkeypatch):
    """The task used to print the reader's raw type: 'Document is not an invoice (invoice)'."""
    from app import resolve
    stub_reader["ext"] = _invoice_ext(document_type="invoice", invoice_number="PO-77310", bank={})   # reader wrongly says invoice
    db = init_db(tmp_path / "t.db")
    r = pipeline.process(db, (FIX / PO).read_bytes(), PO, None, opts=pipeline.Options(today=date(2026, 12, 21), act=True))
    t = db.q1("SELECT title FROM tasks WHERE type='not_invoice'")
    assert r["decision"] == "REJECTED" and t and "(purchase order)" in t["title"], (r["reason"], t)


def test_conflict_hold_is_explained_plainly():
    from app.explain import rule_text
    r = _d02(_page_text(INVOICES[0]), _invoice_ext(document_type="purchase_order"))
    assert "titled as an invoice" in rule_text(r.to_dict(), "INR")
