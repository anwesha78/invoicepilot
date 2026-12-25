"""READER_MODE=cloud (hosted demo, no OCR engine): two vision readers + a Gemini page transcription as the grounding text.
Offline: the model calls are stubbed. The safety property: if any needed reader is unavailable, the scan is HELD, never approved."""
from __future__ import annotations

import cv2
import numpy as np
import pytest
from test_rules import ACCT, GSTIN, db, ext_ok  # noqa: F401  (db is a pytest fixture)

from app import config, llm, pipeline
from app.readers import cloud
from app.readers.text import layout_text
from app.schema import InvoiceExtraction, PageTranscript
from datetime import date

LINES = ["TAX INVOICE", "Unit Test Steel Pvt Ltd", "1 Test Road, Pune", f"GSTIN: {GSTIN}",
         "Invoice No | UTS-1050", "Invoice Date | 10/12/2026", "PO No | PO-UT1", "Terms | Net 30",
         "Code | Description | Qty | Rate | Amount", "UT-ROD | Steel rod 12mm | 100 | 50.00 | 5,000.00",
         "UT-PLT | Steel plate 5mm | 10 | 1,000.00 | 10,000.00", "Subtotal | 15,000.00", "GST @ 18% | 2,700.00", "Total (INR) | 17,700.00",
         "Account name: Unit Test Steel Pvt Ltd", f"Account no.: {ACCT}", "IFSC: HDFC0001234", "Bank: HDFC Bank", "Page 1 of 1"]


def _scan_png() -> bytes:
    img = np.full((1754, 1240, 3), 255, np.uint8)
    for i, t in enumerate(LINES):
        cv2.putText(img, t.replace(" | ", "    "), (80, 120 + i * 80), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2, cv2.LINE_AA)
    return cv2.imencode(".png", img)[1].tobytes()


def _extraction():
    e = ext_ok(tax_breakdown=[])
    e["confidence"] = dict(vendor_name=1, invoice_number=1, invoice_date=1, po_number=1, line_items=1, total=1, bank=1)
    return InvoiceExtraction.model_validate(e)


def _transcript():
    return PageTranscript(lines=[dict(text=t, box_2d=[60 + i * 45, 60, 85 + i * 45, 900]) for i, t in enumerate(LINES)])


@pytest.fixture()
def cloud_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "READER_MODE", "cloud")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(config, "UPLOADS", tmp_path)
    monkeypatch.setattr(config, "LLM_CACHE_FIRST", False)
    monkeypatch.setattr(llm, "_QUOTA_FILE", tmp_path / "quota.json")
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)
    calls = dict(vision=[], transcribe=[])
    state = dict(qwen_ok=True, transcribe_ok=True)

    def transcribe(jpeg, spec):
        calls["transcribe"].append(spec)
        if not state["transcribe_ok"]:
            return llm.LLMResult(None, spec, 1.0, False, error="ServerError: 500 internal")
        return llm.LLMResult(_transcript(), spec, 1.0, False)

    def vision(jpegs, spec):
        calls["vision"].append(spec)
        if spec.startswith("groq:") and not state["qwen_ok"]:
            return llm.LLMResult(None, spec, 1.0, False, error="Quota: 429 rate limit reached ... tokens per day (TPD)")
        return llm.LLMResult(_extraction(), spec, 1.0, False)

    def text(*a, **k):
        raise AssertionError("cloud mode must not call the text reader on a scan")

    monkeypatch.setattr(llm, "transcribe_page", transcribe)
    monkeypatch.setattr(llm, "extract_vision", vision)
    monkeypatch.setattr(llm, "extract_text", text)
    return calls, state


def _run(db):
    return pipeline.process(db, _scan_png(), "scan.png", "accounts@utsteel.in",
                            opts=pipeline.Options(today=date(2026, 12, 21), act=False), run_id="R-CLOUD")


def _failed(r):
    return {x["rule_id"]: x for x in r.get("rules", []) if not x["passed"]}


def test_cloud_two_vision_readers_agree_and_ground(db, cloud_mode):  # noqa: F811
    calls, _ = cloud_mode
    r = _run(db)
    assert set(calls["vision"]) == {config.CLOUD_SECOND_READER, config.VISION_LLM}       # qwen + Gemini, each exactly once
    assert calls["transcribe"] and all(s.startswith("gemini:") for s in calls["transcribe"])
    assert r["readers"]["vision2"]["ok"] and r["readers"]["vision"]["ok"] and r["readers"]["transcribe"]["ok"]
    assert r["decision"] == "APPROVED", r["reason"]


def test_cloud_second_reader_unavailable_holds(db, cloud_mode):  # noqa: F811
    _, state = cloud_mode
    state["qwen_ok"] = False
    r = _run(db)
    assert r["decision"] == "HOLD"
    assert _failed(r)["D4.2"]["severity"] == "hold"


def test_cloud_transcription_unavailable_holds(db, cloud_mode):  # noqa: F811
    _, state = cloud_mode
    state["transcribe_ok"] = False
    r = _run(db)
    assert r["decision"] == "HOLD"
    assert _failed(r)["D4.2"]["severity"] == "hold"


def test_gemini_chain_never_falls_back_to_the_second_reader(db, cloud_mode, monkeypatch):  # noqa: F811
    calls, _ = cloud_mode
    real = llm.extract_vision

    def gemini_down(jpegs, spec):
        if spec.startswith("gemini:"):
            calls["vision"].append(spec)
            return llm.LLMResult(None, spec, 1.0, False, error="ServerError: 503 unavailable")
        return real(jpegs, spec)

    monkeypatch.setattr(llm, "extract_vision", gemini_down)
    r = _run(db)
    assert calls["vision"].count(config.CLOUD_SECOND_READER) == 1          # qwen read once, as reader 1 only
    assert r["decision"] == "HOLD" and _failed(r)["D4.2"]["severity"] == "hold"


def test_transcript_cells_become_column_gaps():
    words = cloud.to_words([dict(text="UT-ROD | Steel rod | 100", box_2d=[100, 50, 120, 950]), dict(text="Total 17,700.00", box_2d=None)])
    txt = layout_text([dict(page=1, words=words)])
    assert "UT-ROD   Steel rod   100" in txt and "Total 17,700.00" in txt
    assert abs(words[0]["x0"] - 0.05) < 1e-9 and abs(words[0]["y0"] - 0.10) < 1e-9     # box_2d is [ymin, xmin, ymax, xmax]


def test_empty_transcription_is_a_failed_read(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(llm, "_call", lambda *a, **k: llm.LLMResult(PageTranscript(lines=[]), "gemini:x", 1.0, False))
    r = llm.transcribe_page(b"jpeg", "groq:x")
    assert r.data is None and r.error.startswith("EmptyTranscription")


def test_d1_ignores_a_past_run_without_an_amount(db):  # noqa: F811
    """Hosted-demo crash (2026-12-25): a scan held with no readable total was stored with total NULL; the next look-alike page hit
    float(None) in D1.2. Such a run cannot be a same-amount original; it is skipped for the amount checks only."""
    from test_rules import run
    db.insert("runs", dict(run_id="R-OLD", created_at="2026-12-20T10:00:00", vendor_id="UT1", invoice_no=None, po_id="PO-UT1", total=None,
                           sha256="a" * 64, phash="0" * 16, decision="HOLD", status="done", invoice_date="2026-12-10"))
    rs, dec, _ = run(db, phash="0" * 16)          # crashed with TypeError before the fix
    assert rs["D1.2"].passed and rs["D1.5"].passed
