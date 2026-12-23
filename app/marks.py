"""Page checks added after the test-v1 error analysis (deterministic, no LLM):

* unexplained_amounts: every money amount printed or written on the page must be explained by the extraction (a line, price, subtotal,
  tax row, charge, discount, total) or by plain arithmetic on it (per-line tax, CGST/SGST halves, running page subtotals). An amount left
  over (e.g. a handwritten corrected total next to a struck-out printed one) means the page says something the decision did not read.
* marks_over_fields: a tinted foreign mark (stain, coloured ink, highlighter, coloured stamp) over the box of a critical field, measured
  against the ring around the box so a coloured template band does not count. Grey smudges are not detected (documented limitation).
"""
from __future__ import annotations

import re

import numpy as np
from rapidfuzz.distance import Levenshtein

from .normalize import number_tokens

MONEY = re.compile(r"^[(\-−]?(?:₹|Rs\.?|INR|EUR|€|\$|£|USD|GBP)?\s?\d{1,3}(?:[,.' \u202f]\d{2,3})*[.,]\d{2}\)?-?$")
# Only the critical fields nothing independent can confirm. A mark over the total is covered by arithmetic (and D4.8), over the vendor name
# by the vendor master, over the PO by the PO table, over the bank account by the verified master account; brand-coloured vendor names
# would also look "tinted" (dev calibration), so they are not scored.
CRITICAL_MARK_FIELDS = ["invoice_number", "invoice_date"]


def _explained_values(ext: dict, po_rates: list[float] | None = None) -> set[float]:
    vals: set[float] = set()

    def add(x):
        try:
            if x is not None:
                vals.add(round(float(x), 2))
        except (TypeError, ValueError):
            pass

    lines = ext.get("line_items") or []
    brk = ext.get("tax_breakdown") or []
    rates = {float(r) for r in [ext.get("tax_rate")] + [b.get("rate") for b in brk] + list(po_rates or []) if r is not None}
    rates |= {2 * r for r in list(rates)}
    run = 0.0
    for ln in lines:
        q, p, a = ln.get("quantity"), ln.get("unit_price"), ln.get("amount")
        for x in (q, p, a):
            add(x)
        if a is not None:
            run += float(a)
            add(run)                                           # running page subtotals ("carried forward")
            for r in rates:
                t = float(a) * r / 100
                add(t), add(t / 2), add(float(a) + t)          # per-line tax, CGST/SGST halves, line total incl. tax
                add(float(a) / (1 + r / 100)), add(float(a) * r / (100 + r))   # inclusive pricing: net and tax part
            if p is not None:
                for r in rates:
                    add(float(p) / (1 + r / 100)), add(float(p) * (1 + r / 100))
    charges = 0.0
    for c in ext.get("extra_charges") or []:
        add(c.get("amount"))
        charges += float(c.get("amount") or 0)
        for r in rates:
            add(float(c.get("amount") or 0) * r / 100)
    for k in ("subtotal", "tax_amount", "total", "total_printed", "discount", "tax_rate"):
        add(ext.get(k))
    for b in brk:
        add(b.get("taxable")), add(b.get("tax")), add(b.get("rate"))
    sub, tax, tot, disc = ext.get("subtotal"), ext.get("tax_amount"), ext.get("total"), abs(ext.get("discount") or 0)
    lsum = sum(float(ln.get("amount") or 0) for ln in lines)
    add(lsum), add(lsum + charges), add(lsum - disc), add(lsum + charges - disc)
    if tax is not None:
        add(float(tax) / 2)
        if sub is not None:
            add(float(sub) + float(tax))
    if tot is not None and disc:
        add(float(tot) + disc), add(float(tot) - disc)
    if sub is not None:
        for r in rates:
            add(float(sub) * r / 100), add(float(sub) * r / 200)
    vals.discard(0.0)
    return vals


def _digits(v: float) -> str:
    return f"{v:.2f}".replace(".", "")


def unexplained_amounts(idx, ext: dict, ocr: bool, po_rates: list[float] | None = None) -> list[dict]:
    """Money-formatted tokens on the page that no extracted value explains. On OCR pages a token within one digit of an explained value
    counts as explained (OCR noise, not a different amount)."""
    vals = _explained_values(ext, po_rates)
    if not vals:
        return []
    digs = {_digits(v) for v in vals}
    out = []
    for pg, ws in idx.lines:
        for i, w in enumerate(ws):
            t = w["text"].strip(":;*")
            cands = []
            if MONEY.match(t):
                cands.append((t, [w]))
            if i and re.fullmatch(r"\d{3}[.,]\d{2}", t):
                # an amount split into words: "1 234,56", or OCR breaking "47,804.63" into "47," + "804.63" (also over two words)
                for k in (1, 2):
                    if i - k >= 0 and all(re.fullmatch(r"[\d][\d,.]*[,.]?", ws[j]["text"]) for j in range(i - k, i)):
                        cands.append(("".join(ws[j]["text"] for j in range(i - k, i)) + t, ws[i - k:i + 1]))
                        cands.append((" ".join(ws[j]["text"] for j in range(i - k, i)) + " " + t, ws[i - k:i + 1]))
            if not cands:
                continue
            ok = False
            for txt, _ in cands:
                nums = number_tokens(txt)
                if any(abs(n) < 0.005 for n in nums) or any(abs(n - v) < 0.011 for n in nums for v in vals):    # a zero row pays nothing
                    ok = True
                    break
                if ocr:
                    d = re.sub(r"\D", "", txt)
                    if any(abs(len(d) - len(x)) <= 1 and Levenshtein.distance(d, x) <= 1 for x in digs):
                        ok = True
                        break
            if not ok:
                txt, used = cands[-1]
                out.append(dict(text=txt, page=pg, bbox=[min(x["x0"] for x in used), min(x["y0"] for x in used),
                                                          max(x["x1"] for x in used), max(x["y1"] for x in used)]))
    return out


def _tint(crop: np.ndarray) -> np.ndarray:
    import cv2
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    return (chroma > 10) & (lab[..., 0] > 90)


def mark_score(img: np.ndarray, bbox: list[float]) -> dict:
    """Tinted fraction inside the field box vs the ring around it (bbox normalised 0..1)."""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = bbox[0] * w, bbox[1] * h, bbox[2] * w, bbox[3] * h
    bh = max(y1 - y0, 4.0)
    pad = 0.3 * bh
    ix0, iy0, ix1, iy1 = int(max(0, x0 - pad)), int(max(0, y0 - pad)), int(min(w, x1 + pad)), int(min(h, y1 + pad))
    R = 2.0 * bh
    ox0, oy0, ox1, oy1 = int(max(0, x0 - R)), int(max(0, y0 - R)), int(min(w, x1 + R)), int(min(h, y1 + R))
    if ix1 <= ix0 or iy1 <= iy0:
        return dict(inner=0.0, ring=0.0)
    t = _tint(img[oy0:oy1, ox0:ox1])
    inner = np.zeros(t.shape, bool)
    inner[iy0 - oy0:iy1 - oy0, ix0 - ox0:ix1 - ox0] = True
    fin = float(t[inner].mean()) if inner.any() else 0.0
    fring = float(t[~inner].mean()) if (~inner).any() else 0.0
    return dict(inner=round(fin, 3), ring=round(fring, 3))


MARK_INNER, MARK_DELTA = 0.20, 0.12      # set on dev (see results/progress.md, 2026-12-23)


def marks_over_fields(images: list[np.ndarray], prov: dict, text_mode: bool) -> dict:
    out = {}
    for f in CRITICAL_MARK_FIELDS:
        p = prov.get(f)
        if not p or not p.get("grounded") or not p.get("bbox") or not p.get("page"):
            continue
        pg = int(p["page"])
        if text_mode and pg != 1:
            continue                                        # text PDFs: only the first page is rendered
        img = images[0] if text_mode else (images[pg - 1] if pg - 1 < len(images) else None)
        if img is None:
            continue
        s = mark_score(img, p["bbox"])
        s.update(page=pg, bbox=p["bbox"], marked=s["inner"] >= MARK_INNER and s["inner"] - s["ring"] >= MARK_DELTA)
        out[f] = s
    return out
