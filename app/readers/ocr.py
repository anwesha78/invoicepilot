"""OCR engines behind one interface -> words [{text, x0,y0,x1,y1 (0..1), conf}].

rapidocr : PaddleOCR PP-OCR detection/recognition models run with ONNX Runtime (light, CPU-friendly)
paddleocr: PaddleOCR 3.x native pipeline
doctr    : Mindee docTR (PyTorch)
"""
from __future__ import annotations

import time

import numpy as np

_eng: dict = {}


def _split_line(text: str, box: list[float], conf: float) -> list[dict]:
    """Split an OCR line into word boxes proportional to character counts (good enough for grounding / highlights)."""
    x0, y0, x1, y1 = box
    toks = text.split()
    if len(toks) <= 1:
        return [dict(text=text, x0=x0, y0=y0, x1=x1, y1=y1, conf=conf)]
    total = sum(len(t) for t in toks) + len(toks) - 1
    out, pos = [], 0
    for t in toks:
        a = x0 + (x1 - x0) * pos / total
        b = x0 + (x1 - x0) * (pos + len(t)) / total
        out.append(dict(text=t, x0=a, y0=y0, x1=b, y1=y1, conf=conf))
        pos += len(t) + 1
    return out


def _rapid(img):
    if "rapid" not in _eng:
        from rapidocr_onnxruntime import RapidOCR
        _eng["rapid"] = RapidOCR()
    res, _ = _eng["rapid"](img)
    h, w = img.shape[:2]
    words = []
    for box, text, score in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        words += _split_line(text, [min(xs) / w, min(ys) / h, max(xs) / w, max(ys) / h], float(score))
    return words


def _paddle(img):
    if "paddle" not in _eng:
        from paddleocr import PaddleOCR
        _eng["paddle"] = PaddleOCR(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, lang="en")
    out = _eng["paddle"].predict(img)
    h, w = img.shape[:2]
    words = []
    for r in out:
        r = r.json.get("res", r.json) if hasattr(r, "json") else r
        for text, score, box in zip(r["rec_texts"], r["rec_scores"], r["rec_boxes"]):
            x0, y0, x1, y1 = box
            words += _split_line(text, [x0 / w, y0 / h, x1 / w, y1 / h], float(score))
    return words


def _doctr(img):
    if "doctr" not in _eng:
        from doctr.models import ocr_predictor
        _eng["doctr"] = ocr_predictor(pretrained=True, assume_straight_pages=True)
    rgb = img[:, :, ::-1].copy()
    doc = _eng["doctr"]([rgb])
    words = []
    for block in doc.pages[0].blocks:
        for line in block.lines:
            for wd in line.words:
                (x0, y0), (x1, y1) = wd.geometry
                words.append(dict(text=wd.value, x0=x0, y0=y0, x1=x1, y1=y1, conf=float(wd.confidence)))
    return words


ENGINES = {"rapidocr": _rapid, "paddleocr": _paddle, "doctr": _doctr}


def ocr(img: np.ndarray, engine: str = "rapidocr") -> tuple[list[dict], float]:
    t = time.perf_counter()
    words = ENGINES[engine](img)
    return words, (time.perf_counter() - t) * 1000


def mean_conf(img: np.ndarray, engine: str = "rapidocr") -> float:
    """Cheap orientation probe: mean confidence x coverage on a downscaled crop."""
    import cv2
    s = min(1.0, 1000 / img.shape[1])
    small = cv2.resize(img, None, fx=s, fy=s)
    words, _ = ocr(small, engine)
    if not words:
        return 0.0
    return float(np.mean([w["conf"] for w in words])) * min(1.0, len(words) / 15)
