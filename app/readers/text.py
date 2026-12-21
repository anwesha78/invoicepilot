"""Text-layer reader (PyMuPDF): words with normalised boxes + layout-preserving text."""
from __future__ import annotations

import fitz


def pdf_words(data: bytes) -> list[dict]:
    """Return pages: [{page, width, height, words:[{text,x0,y0,x1,y1,conf}]}] with coords normalised to 0..1."""
    doc = fitz.open(stream=data, filetype="pdf")
    pages = []
    for i, page in enumerate(doc):
        W, H = page.rect.width, page.rect.height
        words = [dict(text=w[4], x0=w[0] / W, y0=w[1] / H, x1=w[2] / W, y1=w[3] / H, conf=1.0)
                 for w in page.get_text("words")]
        pages.append(dict(page=i + 1, width=W, height=H, words=words))
    return pages


def has_text_layer(pages: list[dict]) -> bool:
    return sum(len(p["words"]) for p in pages) >= 25


def layout_text(pages: list[dict]) -> str:
    """Rebuild reading-order lines; keep column gaps as runs of spaces so tables survive."""
    out = []
    for p in pages:
        words = sorted(p["words"], key=lambda w: ((w["y0"] + w["y1"]) / 2, w["x0"]))
        lines: list[list[dict]] = []
        for w in words:
            yc = (w["y0"] + w["y1"]) / 2
            h = max(w["y1"] - w["y0"], 0.004)
            if lines:
                last = lines[-1]
                lyc = sum((x["y0"] + x["y1"]) / 2 for x in last) / len(last)
                if abs(yc - lyc) < h * 0.55:
                    last.append(w)
                    continue
            lines.append([w])
        out.append(f"--- page {p['page']} ---")
        for ln in lines:
            ln.sort(key=lambda w: w["x0"])
            s, prev = "", None
            for w in ln:
                if prev is not None:
                    gap = w["x0"] - prev["x1"]
                    cw = max((prev["x1"] - prev["x0"]) / max(len(prev["text"]), 1), 0.004)
                    s += "   " if gap > cw * 2.2 else " "
                s += w["text"]
                prev = w
            out.append(s)
    return "\n".join(out)
