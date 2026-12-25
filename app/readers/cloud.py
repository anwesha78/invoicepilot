"""Cloud reader mode (READER_MODE=cloud, the hosted demo): no local OCR engine. Scans are read by two vision models, Gemini
(primary) and Groq qwen (second), reconciled exactly as OCR + vision are (same merge, grounding, arithmetic and rules). The grounding
text that OCR would give comes from a Gemini page transcription (line by line, with boxes), turned into words here.
(qwen cannot transcribe: Groq's free tier caps it at 1,000 output tokens per minute, and one page takes ~1,500-3,000.)

The transcription carries only approximate line boxes, so on-page highlights are less precise than with OCR; grounding uses the text.
A page that cannot be transcribed gives no words: nothing can be grounded on it and the pipeline holds (it never approves)."""
from __future__ import annotations

CELL_GAP = 4      # characters of gap between table cells (layout_text renders gaps wider than ~2.2 characters as a column break)


def _valid_box(b) -> bool:
    return bool(b) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b) and 0 <= b[0] < b[2] <= 1000 and 0 <= b[1] < b[3] <= 1000


def line_words(text: str, box: list[float], conf: float = 1.0) -> list[dict]:
    """One transcribed line -> word boxes, laid out proportionally to character counts; ' | ' cell separators become wide gaps."""
    x0, y0, x1, y1 = box
    cells = [c.strip() for c in text.split("|")]
    cells = [c for c in cells if c]
    if not cells:
        return []
    toks: list[tuple[str, int]] = []          # (token, gap in characters before it)
    for ci, cell in enumerate(cells):
        for ti, t in enumerate(cell.split()):
            toks.append((t, 0 if not toks else (CELL_GAP if ti == 0 else 1)))
    total = sum(len(t) + g for t, g in toks)
    out, pos = [], 0
    for t, g in toks:
        pos += g
        a = x0 + (x1 - x0) * pos / total
        pos += len(t)
        out.append(dict(text=t, x0=a, y0=y0, x1=x0 + (x1 - x0) * pos / total, y1=y1, conf=conf))
    return out


def to_words(lines: list[dict]) -> list[dict]:
    """Transcribed lines -> words with 0..1 boxes. A line without a usable box gets one by its position in reading order."""
    n = max(len(lines), 1)
    words = []
    for i, ln in enumerate(lines):
        text = (ln.get("text") or "").strip()
        if not text:
            continue
        b = ln.get("box_2d")
        b = [b[1], b[0], b[3], b[2]] if b and len(b) == 4 else None      # [ymin, xmin, ymax, xmax] -> [x0, y0, x1, y1]
        if _valid_box(b):
            box = [b[0] / 1000, b[1] / 1000, b[2] / 1000, b[3] / 1000]
        else:
            yc = (i + 0.5) / n
            h = min(0.6 / n, 0.02)
            box = [0.05, yc - h / 2, 0.95, yc + h / 2]
        words += line_words(text, box)
    return words
