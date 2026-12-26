"""End-to-end pipeline. Every stage emits {stage, status, ms, data} for the live UI (SSE) and the audit log.

AI reads (text layer / OCR + vision LLM via Instructor) -> arithmetic + grounding verify -> deterministic rules decide.
All checks run BEFORE any payment record is created (resolve is the last stage).
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime

import cv2
import fitz
import numpy as np

from . import config, llm
from .corrections import (correct_date, correct_po, due_from_terms, fix_lookalikes, fix_tax_id, labelled_invoice_no, tax_id_correction_allowed,
                          vendor_name_correction)
from .db import DB
from .decide import decide
from . import marks as page_marks
from .grounding import PageIndex, ground_all
from .verify import prove_quantities
from .hashing import phash_gray
from .match import build_ctx, grn_received, match_line, po_rows, runtime_billed
from .normalize import strip_doc_title, fingerprint, levenshtein, money, norm_account, norm_id, norm_invoice_no, sha256_bytes
from .readers import cloud as CLOUD
from .readers import ocr as OCR
from .readers.quality import is_blank, prepare
from .readers.text import has_text_layer, layout_text, pdf_words
from .rules import d0_intake, d1_duplicates, d2_bank, d3_match, d4_messy
from .verify import arithmetic, failing_fields, is_critical_amount, merge_readers, prove_amounts, rebuild_missing, resolve_amount_disagreements

# Order changed 2026-12-23 after test v1 completed: gemini-3.5-flash-lite now ahead of gemini-3.1-flash-lite (test v1 ran with 3.1 first).
TEXT_FALLBACKS = [config.TEXT_LLM, "gemini:gemini-3.5-flash-lite", "gemini:gemini-3.1-flash-lite", "groq:openai/gpt-oss-20b", "groq:qwen/qwen3.8-27b"]
VISION_FALLBACKS = [config.VISION_LLM, "gemini:gemini-3.5-flash", "gemini:gemini-3.5-flash-lite", "gemini:gemini-3.1-flash-lite", "groq:qwen/qwen3.8-27b"]


@dataclass
class Options:
    send_email: bool = False
    act: bool = True
    today: date = field(default_factory=date.today)
    text_model: str | None = None
    vision_model: str | None = None
    ocr_engine: str | None = None
    use_vision: bool = True
    overrides: dict = field(default_factory=dict)     # human review edits: path -> value (re-checked by every rule)


class Emitter:
    def __init__(self, db: DB, run_id: str, cb=None):
        self.db, self.run_id, self.cb = db, run_id, cb
        self.timings: dict[str, float] = {}

    def __call__(self, stage, status, ms=0.0, **data):
        if status == "done":
            self.timings[stage] = round(self.timings.get(stage, 0) + ms, 1)
        ev = dict(run_id=self.run_id, stage=stage, status=status, ms=round(ms, 1), data=data, ts=datetime.utcnow().isoformat())
        self.db.insert("run_events", dict(run_id=self.run_id, ts=ev["ts"], stage=stage, status=status, ms=ev["ms"], data=data))
        if self.cb:
            try:
                self.cb(ev)
            except Exception:
                pass


class Stage:
    def __init__(self, em: Emitter, name: str, **start):
        self.em, self.name, self.start = em, name, start

    def __enter__(self):
        self.t = time.perf_counter()
        self.em(self.name, "start", **self.start)
        self.data = {}
        return self

    def __exit__(self, et, ev, tb):
        ms = (time.perf_counter() - self.t) * 1000
        if et:
            self.em(self.name, "error", ms, error=f"{et.__name__}: {ev}")
            return False
        self.em(self.name, "done", ms, **self.data)
        return False


# ------------------------------------------------------------------------------------------ reading
def _llm_chain(fn, chain, *args):
    if config.LLM_CACHE_FIRST:                       # replay: a recorded answer from any model in the chain beats a live call
        llm.cache_only.on = True
        try:
            for spec in dict.fromkeys([c for c in chain if c]):
                r = fn(*args, spec)
                if r.data is not None:
                    r.extra["tried"] = [dict(model=spec, ok=True, ms=round(r.ms), cached=True, error=None)]
                    return r
        finally:
            llm.cache_only.on = False
    tried = []
    t0 = time.perf_counter()
    budget = config.CLOUD_CHAIN_BUDGET_S if config.READER_MODE == "cloud" else 0
    for spec in dict.fromkeys([c for c in chain if c]):
        if budget and tried and time.perf_counter() - t0 > budget:
            # hosted demo: providers slow or failing -> stop trying; the reader counts as unavailable and the invoice is HELD
            tried.append(dict(model=spec, ok=False, ms=0, cached=False,
                              error=f"Skipped: the {budget:.0f} s reading budget was used up by slower or failing models"))
            continue
        r = fn(*args, spec)
        tried.append(dict(model=spec, ok=r.data is not None, ms=round(r.ms), cached=r.cached, error=r.error))
        if r.data is not None:
            r.extra["tried"] = tried
            return r
    r.extra["tried"] = tried
    return r


def _llm_chain_wait(fn, chain, *args, max_wait=90.0):
    """Cloud mode: the free tiers allow ~1 qwen vision read a minute (Groq: 7,000 input / 1,000 output tokens per minute). A call refused
    only by a PER-MINUTE limit waits for the window (at most max_wait s) and is tried once more; a daily limit is not waited for."""
    r = _llm_chain(fn, chain, *args)
    tried = r.extra.get("tried") or []
    if r.data is not None or not tried or not all(llm.is_quota_error(t.get("error")) or str(t.get("error") or "").startswith("QuotaSkip")
                                                  for t in tried):
        return r
    if any(llm.exhausted_daily(t["model"]) for t in tried):
        return r
    wait = min(max_wait, max(5.0, min(llm.exhausted_until(t["model"]) for t in tried) - time.time() + 1))
    time.sleep(wait)
    llm.clear_exhausted([t["model"] for t in tried])
    r2 = _llm_chain(fn, chain, *args)
    r2.extra["tried"] = tried + (r2.extra.get("tried") or [])
    r2.extra["waited_s"] = round(wait)
    return r2


def _jpeg(img, max_side=1600) -> bytes:
    s = min(1.0, max_side / max(img.shape[:2]))
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


def _imgs_to_pdf(imgs: list[np.ndarray]) -> bytes:
    doc = fitz.open()
    for img in imgs:
        h, w = img.shape[:2]
        page = doc.new_page(width=w * 72 / 200, height=h * 72 / 200)
        page.insert_image(page.rect, stream=_jpeg(img, 2400))
    return doc.tobytes(deflate=True)


def _cap_side(img, side):
    s = side / max(img.shape[:2])
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img


def _render(doc, i, dpi=200) -> np.ndarray:
    if config.READER_MODE == "cloud" and dpi <= 200:      # cloud: cap the long side (large-format pages would need GBs)
        r = doc[i].rect
        dpi = max(72, min(dpi, int(config.CLOUD_MAX_SIDE * 72 / max(r.width, r.height, 1))))
    pix = doc[i].get_pixmap(dpi=dpi)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
    out = cv2.cvtColor(a[:, :, :3], cv2.COLOR_RGB2BGR)
    if config.READER_MODE == "cloud":
        del a, pix
        fitz.TOOLS.store_shrink(100)      # empty MuPDF's resource store (up to 256 MB by default) on the 512 MB host
    return out


_QR: dict = {}


def _decode_qr(img) -> str | None:
    """Decode a (dense) e-invoice QR from a page image; tries several clean-ups because scans add texture and blur.
    Cloud mode (512 MB host): the page is capped at CLOUD_MAX_SIDE first (WeChat needs ~50 MB at 1800 px but GBs on a 3500 px page)
    and the fallback detector skips its large upscales."""
    cloud = config.READER_MODE == "cloud"
    if cloud:
        img = _cap_side(img, config.CLOUD_MAX_SIDE)
    if hasattr(cv2, "wechat_qrcode_WeChatQRCode"):
        try:
            if "wechat" not in _QR:
                _QR["wechat"] = cv2.wechat_qrcode_WeChatQRCode()
            for im in (img, cv2.resize(img, None, fx=0.5, fy=0.5)):
                vals, _ = _QR["wechat"].detectAndDecode(im)
                for val in vals:
                    if val and val.count(".") == 2:
                        return val
        except cv2.error:
            pass
    det = cv2.QRCodeDetector()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    variants = [gray]
    med = cv2.medianBlur(gray, 3)
    variants.append(cv2.threshold(med, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1])
    variants.append(cv2.adaptiveThreshold(med, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10))
    for v in variants:
        for scale in ((1.0, 0.6) if cloud else (1.0, 1.5, 0.6, 2.0)):
            im = v if scale == 1.0 else cv2.resize(v, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            try:
                val, pts, _ = det.detectAndDecode(im)
            except cv2.error:
                val, pts = "", None
            if val and val.count(".") == 2:
                return val
            if pts is not None and not val:
                # detected but not decoded: crop, binarise, upscale and retry
                p = pts.reshape(-1, 2)
                x0, y0 = np.maximum(p.min(axis=0).astype(int) - 20, 0)
                x1, y1 = p.max(axis=0).astype(int) + 20
                crop = im[y0:y1, x0:x1]
                if crop.size:
                    crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
                    crop = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
                    try:
                        val, _, _ = det.detectAndDecode(crop)
                    except cv2.error:
                        val = ""
                    if val and val.count(".") == 2:
                        return val
    return None


def read_document(data: bytes, filename: str, opts: Options) -> dict:
    """-> {mode: text|scan, pages:[{page,words}], images:[...], view_pdf, blank_pages, quality, error, ocr_ms}"""
    out = dict(mode=None, pages=[], images=[], view_pdf=None, blank_pages=0, quality={}, error=None, ocr_ms=0.0, qr=None)
    is_pdf = data[:5] == b"%PDF-" or filename.lower().endswith(".pdf")
    cloud = config.READER_MODE == "cloud"
    engine = "cloud-transcribe" if cloud else (opts.ocr_engine or config.OCR_ENGINE)
    if is_pdf:
        try:
            doc = fitz.open(stream=data, filetype="pdf")
        except Exception:
            out["error"] = "File is corrupt or not a valid PDF."
            return out
        if doc.needs_pass or doc.is_encrypted:
            out["error"] = "PDF is password-protected."
            return out
        try:
            n = doc.page_count
            pages = pdf_words(data)
        except Exception:
            n, pages = 0, []
        if n == 0:
            out["error"] = "File is corrupt or not a valid PDF (no readable pages)."
            return out
        if has_text_layer(pages):
            out["mode"] = "text"
            keep = [p for p in pages if p["words"]]
            out["blank_pages"] = len(pages) - len(keep)
            out["pages"] = keep
            out["view_pdf"] = data
            out["quality"] = dict(kind="text")
            first = _render(doc, keep[0]["page"] - 1, 200)
            out["images"] = [first]
            out["qr"] = _decode_qr(_render(doc, keep[0]["page"] - 1, 300)) if doc[keep[0]["page"] - 1].get_images() else None
            out["phash"] = phash_gray(cv2.cvtColor(_render(doc, keep[0]["page"] - 1, 100), cv2.COLOR_BGR2GRAY))
            return out
        skipped = max(0, n - config.CLOUD_MAX_PAGES) if cloud else 0
        raw_imgs = [_render(doc, i, 200) for i in range(n - skipped)]
    else:
        skipped = 0
        try:
            img = _decode_image(data, config.CLOUD_MAX_SIDE if cloud else None)
        except ImageTooLarge as e:
            out["error"], out["error_hold"] = (f"Image is too large to open safely on the hosted demo ({e}); a person checks it, or send it "
                                               f"as a PDF or a photo under {CLOUD_MAX_PIXELS // 1_000_000} megapixels."), True
            return out
        if img is None:
            out["error"] = "Image file could not be decoded."
            return out
        raw_imgs = [_cap_side(img, config.CLOUD_MAX_SIDE) if cloud else img]
        del img
    # cloud mode: a recorded demo read (made with OCR) replays as recorded; any other file is transcribed by the vision model
    hit = _scan_cache_get(data, engine) or (_scan_cache_get(data, config.OCR_ENGINE) if cloud and config.LLM_CACHE_FIRST else None)
    if hit:
        out.update(hit)
        out["view_pdf"] = _imgs_to_pdf(out["images"])
        return out
    out["mode"] = "scan"
    if cloud:
        return _read_scan_cloud(data, raw_imgs, out, engine, skipped)
    conf = (lambda im: OCR.mean_conf(im, engine))
    fixed, qinfo = [], []
    for img in raw_imgs:
        if is_blank(img):
            out["blank_pages"] += 1
            continue
        im, q = prepare(img, conf)
        fixed.append(im)
        qinfo.append(q)
    if not fixed:
        out["error"] = "Every page is blank."
        return out
    t = time.perf_counter()
    for i, im in enumerate(fixed, 1):
        words, _ = OCR.ocr(_ocr_input(im), engine)
        out["pages"].append(dict(page=i, width=im.shape[1], height=im.shape[0], words=words))
    out["ocr_ms"] = (time.perf_counter() - t) * 1000
    out["images"] = fixed
    out["view_pdf"] = _imgs_to_pdf(fixed)
    worst = min(qinfo, key=lambda q: q["blur"])
    out["quality"] = dict(kind="scan", rotation=qinfo[0]["rotation"], skew=qinfo[0]["skew"], perspective=qinfo[0]["perspective"],
                          blur=worst["blur"], usable=all(q["usable"] for q in qinfo), pages=len(fixed), ocr_engine=engine,
                          ocr_conf=round(float(np.mean([w["conf"] for p in out["pages"] for w in p["words"]] or [0])), 3))
    out["qr"] = next((q for q in (_decode_qr(im) for im in fixed[:1]) if q), None)
    out["phash"] = phash_gray(cv2.cvtColor(fixed[0], cv2.COLOR_BGR2GRAY))
    _scan_cache_put(data, engine, out)
    return out


# cloud mode (512 MB host): an image is never decoded at full size when that would not fit. JPEGs decode straight at 1/2, 1/4 or 1/8
# scale (libjpeg DCT scaling: the full bitmap is never built); any other format above this many pixels is held, not decoded.
CLOUD_MAX_PIXELS = 40_000_000


class ImageTooLarge(Exception):
    pass


def _image_size(data: bytes):
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:          # reads the header only
            return im.size, (im.format or "").upper()
    except Exception:  # noqa: BLE001
        return None, ""


def _decode_image(data: bytes, max_side: int | None = None):
    flag = cv2.IMREAD_COLOR
    if max_side:
        size, fmt = _image_size(data)
        if size:
            big = max(size)
            if fmt in ("JPEG", "MPO"):
                for f, fl in ((8, cv2.IMREAD_REDUCED_COLOR_8), (4, cv2.IMREAD_REDUCED_COLOR_4), (2, cv2.IMREAD_REDUCED_COLOR_2)):
                    if big / f >= max_side:
                        flag = fl
                        break
            elif size[0] * size[1] > CLOUD_MAX_PIXELS:
                raise ImageTooLarge(f"{size[0]} x {size[1]} pixels")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), flag)
    if img is not None:
        return img
    try:                                   # HEIC/HEIF phone photos (iPhone) and anything else Pillow can open
        import io
        from PIL import Image, ImageOps
        try:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        except ImportError:
            pass
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    except Exception:  # noqa: BLE001
        return None


def _read_scan_cloud(data, raw_imgs, out, engine, skipped):
    """READER_MODE=cloud: same page preparation as OCR mode (perspective, 90 deg, deskew, sharpness, contrast), then a Gemini model
    transcribes each page into the words OCR would give (the grounding text). 180 deg turns are detected by the transcriber."""
    fixed, qinfo = [], []
    while raw_imgs:                    # free each raw page as soon as it is prepared
        img = raw_imgs.pop(0)
        if is_blank(img):
            out["blank_pages"] += 1
            continue
        im, q = prepare(img, None)
        fixed.append(im)
        qinfo.append(q)
        del img
    if not fixed:
        out["error"] = "Every page is blank."
        return out
    t = time.perf_counter()
    errors, tried, models = [], [], []
    for i, im in enumerate(fixed):
        r = _transcribe(im)
        if r.data is not None and r.data.upside_down:
            im2 = cv2.rotate(im, cv2.ROTATE_180)
            r2 = _transcribe(im2)
            if r2.data is not None and not r2.data.upside_down:
                fixed[i], r = im2, r2
                qinfo[i]["rotation"] = (qinfo[i]["rotation"] + 180) % 360
        tried += r.extra.get("tried") or []
        models.append(r.model)
        words = CLOUD.to_words([ln.model_dump() for ln in r.data.lines]) if r.data is not None else []
        if r.data is None:
            errors.append(f"page {i + 1}: {r.error}")
        out["pages"].append(dict(page=i + 1, width=fixed[i].shape[1], height=fixed[i].shape[0], words=words))
    out["ocr_ms"] = (time.perf_counter() - t) * 1000
    out["images"] = fixed
    out["view_pdf"] = _imgs_to_pdf(fixed)
    worst = min(qinfo, key=lambda q: q["blur"])
    out["quality"] = dict(kind="scan", rotation=qinfo[0]["rotation"], skew=qinfo[0]["skew"], perspective=qinfo[0]["perspective"],
                          blur=worst["blur"], usable=all(q["usable"] for q in qinfo), pages=len(fixed), ocr_engine="none (cloud mode)",
                          reader_mode="cloud", pages_not_read=skipped)
    # the grounding text: if any page could not be transcribed, D4.2 holds in cloud mode (and nothing on it can be grounded anyway)
    model = ", ".join(dict.fromkeys(m for m in models if m))
    out["transcribe"] = dict(ok=not errors, model=model, error="; ".join(errors)[:600] or None, tried=tried)
    out["qr"] = next((q for q in (_decode_qr(im) for im in fixed[:1]) if q), None)
    out["phash"] = phash_gray(cv2.cvtColor(fixed[0], cv2.COLOR_BGR2GRAY))
    if not errors:
        _scan_cache_put(data, engine, out)
    return out


def _transcribe(im):
    return _llm_chain_wait(llm.transcribe_page, config.CLOUD_TRANSCRIBE_CHAIN, _jpeg(im))


# Scan reads are cached by (file SHA-256, OCR engine): the words AND the exact JPEGs sent to the vision reader, so a recorded
# demo replays the exact same text and vision input on another machine (the LLM fixtures are keyed on them).
_SCAN_KEYS = ("mode", "pages", "blank_pages", "quality", "error", "ocr_ms", "qr", "phash", "transcribe")


def _ocr_input(im):
    """Low-resolution scans (< 180 dpi on an A4 short side of 8.27 in) are upscaled to ~300 dpi for OCR when OCR_UPSCALE is on.
    Word boxes are normalised 0..1, so they still map onto the original image."""
    if not config.OCR_UPSCALE:
        return im
    dpi = min(im.shape[:2]) / 8.27
    if dpi >= 180:
        return im
    f = min(2.0, 300 / dpi)
    return cv2.resize(im, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)


def _scan_dirs(data, engine):
    key = f"{sha256_bytes(data)[:32]}_{engine.replace(':', '_')}" + ("_up" if config.OCR_UPSCALE else "")
    return key, [config.CACHE_DIR / "scan"] + ([Path(config.LLM_RECORD_DIR).parent / "scan"] if config.LLM_RECORD_DIR else [])


def _scan_cache_get(data, engine):
    if not config.LLM_CACHE:
        return None
    key, dirs = _scan_dirs(data, engine)
    d = dirs[0] / key
    if not (d / "read.json").exists():
        return None
    try:
        j = json.loads((d / "read.json").read_text())
        n = j.pop("n_images")
        if (d / "p0.jpg").exists():      # the exact JPEG bytes the vision reader was sent
            j["vision_jpegs"] = [(d / f"p{i}.jpg").read_bytes() for i in range(n)]
            j["images"] = [cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR) for b in j["vision_jpegs"]]
        else:                            # older cache entries: lossless PNG
            j["images"] = [cv2.imdecode(np.frombuffer((d / f"p{i}.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR) for i in range(n)]
        _scan_record(d, dirs)
        return j
    except Exception:  # noqa: BLE001 - a broken cache entry just means a fresh read
        return None


def _scan_cache_put(data, engine, out):
    if not config.LLM_CACHE:
        return
    key, dirs = _scan_dirs(data, engine)
    d = dirs[0] / key
    d.mkdir(parents=True, exist_ok=True)
    for i, im in enumerate(out["images"]):
        (d / f"p{i}.jpg").write_bytes(_jpeg(im))
    (d / "read.json").write_text(json.dumps({**{k: out.get(k) for k in _SCAN_KEYS}, "n_images": len(out["images"])}, default=str))
    _scan_record(d, dirs)


def _scan_record(d, dirs):
    if len(dirs) > 1:
        import shutil
        shutil.copytree(d, dirs[1] / d.name, dirs_exist_ok=True)


PAGE_RE = re.compile(r"page\s*(\d+)\s*of\s*(\d+)", re.I)


HEADER_INV_NO = re.compile(r"\b(?:tax\s*)?invoice\s*(?:no\.?|number|num|#)\s*[:.#]?\s+([A-Z0-9][A-Z0-9/_.-]{2,})", re.I)


def _header_invoice_no(page: dict) -> str | None:
    """The invoice number printed in a page's header (first lines, layout order), normalised; None if the page prints none."""
    head = "\n".join(layout_text([page]).splitlines()[1:22])
    m = HEADER_INV_NO.search(head)
    return re.sub(r"[^A-Z0-9]", "", m.group(1).upper()) if m else None


def split_documents(pages: list[dict]) -> list[list[int]]:
    """Group page indexes into documents (two invoices in one PDF). A new document starts at a 'Page 1 of N' reset, or at a page whose
    header prints a different invoice number from the current document's (hosted-suite T08: two invoices without page numbers).
    Continuation pages repeat the same number or print none, so they stay with their invoice."""
    groups: list[list[int]] = []
    cur_no = None
    for i, p in enumerate(pages):
        txt = " ".join(w["text"] for w in p["words"])
        m = PAGE_RE.search(txt)
        starts = bool(m and m.group(1) == "1")
        no = _header_invoice_no(p) if len(pages) > 1 else None
        new_no = bool(no and cur_no and no != cur_no)
        if not groups or ((starts or new_no) and i > 0 and groups[-1]):
            groups.append([i])
            cur_no = no
        else:
            groups[-1].append(i)
            cur_no = cur_no or no
    return groups or [[0]]


# ------------------------------------------------------------------------------------------ main
def new_run_id(db: DB) -> str:
    return f"R-{date.today():%y%m%d}-{db.next_counter('run'):04d}"


def process(db: DB, data: bytes, filename: str, sender_email: str | None = None, demo_case: str | None = None, cb=None,
            opts: Options | None = None, run_id: str | None = None) -> dict:
    opts = opts or Options()
    run_id = run_id or new_run_id(db)
    em = Emitter(db, run_id, cb)
    t0 = time.perf_counter()
    sha = sha256_bytes(data)
    stored = config.UPLOADS / f"{run_id}_{re.sub(r'[^A-Za-z0-9._-]', '_', filename)[-80:]}"
    stored.write_bytes(data)
    db.insert("runs", dict(run_id=run_id, created_at=datetime.utcnow().isoformat(), filename=filename, stored_path=str(stored), sha256=sha,
                           sender_email=sender_email, demo_case=demo_case, status="running"))
    audit(db, run_id, "system", "intake", dict(filename=filename, sha256=sha, sender=sender_email, bytes=len(data)))
    try:
        with Stage(em, "intake", filename=filename) as st:
            st.data = dict(sha256=sha[:16], bytes=len(data), sender=sender_email)
        with Stage(em, "read") as st:
            doc = read_document(data, filename, opts)
            st.data = dict(mode=doc["mode"], pages=len(doc["pages"]), blank=doc["blank_pages"], quality=doc["quality"], error=doc["error"],
                           ocr_ms=round(doc["ocr_ms"]), qr=bool(doc.get("qr")))
        if doc.get("view_pdf"):
            vp = config.UPLOADS / f"{run_id}_view.pdf"
            vp.write_bytes(doc["view_pdf"])
            db.x("UPDATE runs SET view_pdf=?, input_type=?, phash=? WHERE run_id=?", (str(vp), doc["mode"], doc.get("phash"), run_id))
        if doc["error"]:
            return _finish_unreadable(db, em, run_id, doc, sender_email, opts, t0)
        groups = split_documents(doc["pages"])
        if len(groups) > 1:
            children = []
            for k, g in enumerate(groups, 1):
                sub = dict(doc, pages=[doc["pages"][i] for i in g], images=[doc["images"][i] for i in g if i < len(doc["images"])],
                           vision_jpegs=[doc["vision_jpegs"][i] for i in g if i < len(doc["vision_jpegs"])] if doc.get("vision_jpegs") else None)
                cid = f"{run_id}-{k}"
                db.insert("runs", dict(run_id=cid, created_at=datetime.utcnow().isoformat(), filename=f"{filename} [invoice {k}/{len(groups)}]",
                                       stored_path=str(stored), view_pdf=str(config.UPLOADS / f"{run_id}_view.pdf"), sha256=sha + f"#{k}",
                                       phash=doc.get("phash") if k == 1 else None, sender_email=sender_email, demo_case=demo_case, status="running",
                                       input_type=doc["mode"]))
                res = _process_doc(db, Emitter(db, cid, cb), cid, sub, sender_email, opts, n_docs=len(groups), doc_index=k,
                                   page_range=f"{g[0] + 1}-{g[-1] + 1}", sha=sha + f"#{k}")
                children.append(dict(run_id=cid, decision=res["decision"], invoice_number=res["ext"].get("invoice_number"),
                                     vendor=res["ext"].get("vendor_name"), total=res["ext"].get("total"), reason=res["reason"]))
            reason = f"File contained {len(groups)} invoices; split and processed separately: " + "; ".join(
                f"{c['invoice_number']} -> {c['decision']}" for c in children)
            em("decide", "done", 0, decision="SPLIT", reason=reason, children=children)
            db.x("UPDATE runs SET status='done', decision='SPLIT', reason=?, result=?, timings=? WHERE run_id=?",
                 (reason, json.dumps(dict(children=children)), json.dumps(em.timings), run_id))
            em("complete", "done", (time.perf_counter() - t0) * 1000, decision="SPLIT")
            return dict(run_id=run_id, decision="SPLIT", reason=reason, children=children, ext={}, timings=em.timings)
        return _process_doc(db, em, run_id, doc, sender_email, opts, sha=sha, t0=t0)
    except Exception as e:
        # never an error screen and never a guess: an unexpected failure HOLDS the invoice for a person (nothing is paid); the
        # traceback is kept in the audit trail. 'SYSTEM_ERROR' in the reason lets the suites count it as a crash.
        tb = traceback.format_exc()[-1500:]
        reason = (f"SYSTEM_ERROR: processing stopped on an internal error ({type(e).__name__}); held for a person, nothing is paid. "
                  "The file is kept; re-run it from the review queue.")
        dec = dict(decision="HOLD", kind="SYSTEM_ERROR", freeze=False, reason=reason, failed=[])
        db.x("UPDATE runs SET status='done', decision='HOLD', reason=?, result=? WHERE run_id=?",
             (reason, json.dumps(dict(decision=dec, system_error=f"{type(e).__name__}: {e}")), run_id))
        audit(db, run_id, "system", "error", dict(error=f"{type(e).__name__}: {e}", trace=tb))
        em("error", "error", 0, error=tb)
        em("decide", "done", 0, **dec)
        em("complete", "done", (time.perf_counter() - t0) * 1000, decision="HOLD")
        return dict(run_id=run_id, decision="HOLD", reason=reason, ext={}, timings=em.timings, system_error=True)


def _finish_unreadable(db, em, run_id, doc, sender, opts, t0):
    inv = dict(file_error=doc["error"], file_error_hold=doc.get("error_hold"), ext={}, run_id=run_id)
    with Stage(em, "D0") as st:
        results = d0_intake.check(inv)
        st.data = dict(results=[r.to_dict() for r in results])
    dec = decide(results, {}, {}, {}, {})
    vendor = None
    if sender and "@" in sender:
        dom = sender.split("@", 1)[1].lower()
        vendor = db.q1("SELECT * FROM vendors WHERE lower(email_domain)=?", (dom,))
    em("decide", "done", 0, **dec)
    db.x("UPDATE runs SET status='done', decision=?, reason=?, vendor_id=?, vendor_name=?, timings=?, result=? WHERE run_id=?",
         (dec["decision"], dec["reason"], vendor["vendor_id"] if vendor else None, vendor["legal_name"] if vendor else None, json.dumps(em.timings),
          json.dumps(dict(decision=dec, rules=[r.to_dict() for r in results])), run_id))
    for r in results:
        _store_rule(db, run_id, r)
    if opts.act:
        from . import resolve
        with Stage(em, "resolve") as st:
            st.data = resolve.unreadable(db, run_id, vendor, doc["error"], opts)
    em("complete", "done", (time.perf_counter() - t0) * 1000, decision=dec["decision"])
    return dict(run_id=run_id, decision=dec["decision"], reason=dec["reason"], ext={}, timings=em.timings, rules=[r.to_dict() for r in results])


def _store_rule(db, run_id, r):
    db.insert("rule_results", dict(run_id=run_id, rule_id=r.rule_id, defence=r.defence, name=r.name, passed=int(r.passed), severity=r.severity,
                                   message=r.message, evidence=r.evidence))


def _process_doc(db: DB, em: Emitter, run_id: str, doc: dict, sender_email, opts: Options, n_docs=1, doc_index=1, page_range=None, sha=None, t0=None):
    t0 = t0 or time.perf_counter()
    idx = PageIndex(doc["pages"])
    text = layout_text(doc["pages"])
    cost, cached, readers = 0.0, True, {}
    # ---------------- extract
    with Stage(em, "extract") as st:
        text_chain = [opts.text_model] + TEXT_FALLBACKS if opts.text_model else TEXT_FALLBACKS
        vis_chain = [opts.vision_model] + VISION_FALLBACKS if opts.vision_model else VISION_FALLBACKS
        tr = doc.get("transcribe")       # cloud mode (scans): two vision readers; the Gemini transcription is only the grounding text
        jpegs = (doc.get("vision_jpegs") or [_jpeg(im) for im in doc["images"]])[:4] if doc["mode"] == "scan" else None
        if tr and opts.use_vision:
            # reader 1 = Groq qwen vision, reader 2 = Gemini vision (primary). Independent by construction: each chain holds one provider.
            gem_chain = [m for m in vis_chain if m and m.startswith("gemini:")]
            with ThreadPoolExecutor(2) as ex:
                fa = ex.submit(_llm_chain_wait, llm.extract_vision, [config.CLOUD_SECOND_READER], jpegs)
                fb = ex.submit(_llm_chain_wait, llm.extract_vision, gem_chain, jpegs)
                ra, rb = fa.result(), fb.result()
        elif doc["mode"] == "scan" and opts.use_vision:
            with ThreadPoolExecutor(2) as ex:
                fa = ex.submit(_llm_chain, llm.extract_text, text_chain, text)
                fb = ex.submit(_llm_chain, llm.extract_vision, vis_chain, jpegs)
                ra, rb = fa.result(), fb.result()
        else:
            ra, rb = _llm_chain(llm.extract_text, text_chain, text), None
        for name, r in (("vision2" if tr else "ocr" if doc["mode"] == "scan" else "text", ra), ("vision", rb)):
            if r is None:
                continue
            readers[name] = dict(ok=r.data is not None, model=r.model, ms=round(r.ms), cached=r.cached, error=r.error, tried=r.extra.get("tried"),
                                 engine=doc["quality"].get("ocr_engine") if name == "ocr" else None)
            cost += r.cost_usd
            cached = cached and r.cached        # a replay only if EVERY answer came from the recorded cache (a failed reader is not cached)
        if tr:
            readers["transcribe"] = dict(ok=tr["ok"], model=tr["model"], error=tr["error"], tried=tr["tried"], role="grounding text")
            cached = cached and bool(tr["tried"]) and all(t.get("cached") for t in tr["tried"] if t.get("ok"))
        st.data = dict(readers=readers)
    a = ra.data.model_dump() if ra and ra.data else None
    b = rb.data.model_dump() if rb and rb.data else None
    # ---------------- verify
    with Stage(em, "verify") as st:
        agreement = {}
        if doc["mode"] == "scan" and a and b:
            ext, agreement = merge_readers(a, b, idx)
        else:
            ext = a or b or {}
        if not ext:
            ext = dict(line_items=[], extra_charges=[], bank={}, document_type="invoice")
        ext.setdefault("bank", {})
        for path, val in (opts.overrides or {}).items():       # human edits from the review screen
            cur = ext
            keys = path.split(".")
            for k in keys[:-1]:
                cur = cur[int(k)] if isinstance(cur, list) else cur.setdefault(k, {})
            if isinstance(cur, list):
                cur[int(keys[-1])] = val
            else:
                cur[keys[-1]] = val
            agreement[path] = "human"
        if ext.get("vendor_name"):
            ext["vendor_name"] = strip_doc_title(ext["vendor_name"])
        amount_notes = resolve_amount_disagreements(ext, agreement) if agreement else []
        checks = arithmetic(ext)
        reread = None
        if any(not c["ok"] for c in checks):
            bad = failing_fields(checks)
            rr = _llm_chain(llm.reextract, text_chain, text, bad)      # same fallback chain as the first read
            cost += rr.cost_usd
            cached = cached and rr.data is not None and rr.cached
            if rr.data is None and any(llm.is_transient_error(t.get("error")) for t in rr.extra.get("tried", [])):
                readers["reextract"] = dict(ok=False, model=rr.model, error=rr.error, tried=rr.extra.get("tried"))
            if rr.data is not None:
                alt = rr.data.model_dump()
                alt_checks = arithmetic(alt)
                fixed = sum(1 for c in alt_checks if not c["ok"]) < sum(1 for c in checks if not c["ok"])
                reread = dict(fields=bad, improved=fixed)
                if fixed:
                    for k in ("line_items", "extra_charges", "subtotal", "tax_rate", "tax_amount", "total", "tax_breakdown", "discount"):
                        ext[k] = alt.get(k)
                    checks = alt_checks
        fills = rebuild_missing(ext) if ext.get("total") is None or ext.get("subtotal") is None else []
        if fills:
            checks = arithmetic(ext)
        unresolved, rounding = [], None
        for c in checks:
            if not c["ok"]:
                if c["check"] == "subtotal + tax = total" and abs(c["expected"] - c["got"]) <= 1.0 and len([x for x in checks if not x["ok"]]) == 1:
                    rounding = dict(field="total", delta=round(c["got"] - c["expected"], 2), **{"from": c["got"], "to": c["expected"]})
                else:
                    unresolved.append(c)
        prov = ground_all(ext, idx)
        for p, v in prov.items():
            v["source"] = "invoice"
            top = p.split(".")[0] if not p.startswith("bank.") else p
            if p in (opts.overrides or {}):
                v.update(source="human", corroborated=True)
            if is_critical_amount(p):
                continue        # reader agreement alone is not grounding for an amount (t2-084): located, or proven below
            if agreement.get(p) in ("agree", "resolved_validation") or agreement.get(top) == "agree" or (p.startswith("line_items") and agreement.get("line_items") == "agree"):
                v["corroborated"] = True
        # an amount that cannot be found on the page (stain, blur) is accepted only if arithmetic proves it from values that ARE on the page
        prove_amounts(ext, prov, checks)
        # a line quantity that cannot be found on the page (not printed, or OCR missed a small number) but equals exactly amount / unit price,
        # both of which ARE on the page, is proven by arithmetic: recorded as a computed fill, not a grounding failure
        fills += prove_quantities(ext, prov)
        st.data = dict(arithmetic=checks, amount_disagreements=amount_notes, reread=reread, rounding=rounding, unresolved=len(unresolved), agreement=agreement,
                       grounded=sum(1 for v in prov.values() if v["grounded"]), total=len(prov))
    ext_read = json.loads(json.dumps(ext, default=str))     # what the readers produced (before corrections/fills) - for field accuracy
    # ---------------- match + corrections + fills
    with Stage(em, "match") as st:
        corrections = []
        if not ext.get("invoice_number") and ext.get("document_type") in ("invoice", "credit_note"):
            lab = labelled_invoice_no(text)
            loc = idx.find_id(lab) if lab else None
            if lab and loc:
                ext["invoice_number"] = lab
                prov["invoice_number"] = dict(grounded=True, page=loc[0], bbox=loc[1], source="invoice", how="label rule (reader missed it)")
                fills.append(dict(field="invoice_number", value=lab, source="invoice_label", how="printed next to an invoice-number label; reader returned null"))
        if ext.get("invoice_number"):
            fx = fix_lookalikes(ext["invoice_number"])
            if fx != ext["invoice_number"]:
                corrections.append(dict(field="invoice_number", **{"from": ext["invoice_number"], "to": fx}, why="OCR look-alike characters"))
                ext["invoice_number"] = fx
        if ext.get("vendor_tax_id"):
            fx = fix_tax_id(ext["vendor_tax_id"], {r["tax_id"] for r in db.q("SELECT tax_id FROM vendors")})
            if fx != ext["vendor_tax_id"] and tax_id_correction_allowed(ext["vendor_tax_id"], fx, [x.get("vendor_tax_id") for x in (a, b) if x]):
                corrections.append(dict(field="vendor_tax_id", **{"from": ext["vendor_tax_id"], "to": fx}, why="look-alike; unique candidate with valid check character, matches vendor master"))
                ext["vendor_tax_id"] = fx
        b = ext.get("bank") or {}
        if b.get("ifsc"):
            raw = re.sub(r"\s", "", b["ifsc"]).upper()
            fx = raw
            if len(raw) == 11:   # IFSC: 4 letters, '0', 6 alphanumerics (structure fixes look-alikes deterministically)
                fx = raw[:4].translate(str.maketrans("0158", "OISB")) + "0" + raw[5:] if raw[4] in "0OoQD" else raw
            if fx != b["ifsc"]:
                corrections.append(dict(field="bank.ifsc", **{"from": b["ifsc"], "to": fx}, why="IFSC structure: 4 letters + '0' + 6 (look-alike normalised)"))
                b["ifsc"] = fx
        ctx = build_ctx(db, ext, opts.today)
        # readers disagree on a bank identifier: if one reading is EXACTLY the verified master value and the other is within
        # 2 characters of it, the difference is OCR noise (a real change is read consistently by both readers -> D2 freezes).
        # Grounding cannot settle this on scans: the OCR reading is trivially "found" in the OCR text it came from.
        for path, mkey in (("bank.account_number", "bank_account"), ("bank.swift", "swift"), ("bank.ifsc", "ifsc")):
            if not ctx.vendor or agreement.get(path) not in ("disagree", "resolved_grounding") or not agreement.get(path + ".__alt") and \
                    agreement.get(path) == "disagree":
                continue
            key = path.split(".")[1]
            m = norm_account(ctx.vendor.get(mkey)) if key == "account_number" else norm_id(ctx.vendor.get(mkey))
            nrm = norm_account if key == "account_number" else norm_id
            cur, alt = ext["bank"].get(key), agreement.get(path + ".__alt") or _alt_reading(path, ra, rb, ext)
            va, vb = nrm(cur), nrm(alt)
            if not m or not va or not vb or va == vb:
                continue
            pick, other = (alt, cur) if vb == m else (cur, alt) if va == m else (None, None)
            if pick and levenshtein(nrm(pick), nrm(other)) <= 2:
                ext["bank"][key] = pick
                agreement[path] = "resolved_master"
                prov.setdefault(path, dict(grounded=False, page=None, bbox=None, source="invoice"))["corroborated"] = True
                if pick != cur:
                    corrections.append(dict(field=path, **{"from": cur, "to": pick},
                                            why="readers disagreed by <=2 characters; one reads exactly the verified master value"))
        bank_printed = bool(norm_account((ext.get("bank") or {}).get("account_number")))
        if not ctx.vendor:   # identify via trusted data: bank account or sender domain
            acct = norm_account((ext.get("bank") or {}).get("account_number"))
            hit = next((v for v in ctx.vendors if acct and norm_account(v["bank_account"]) == acct and not ext.get("vendor_name")), None)
            if not hit and sender_email and not ext.get("vendor_name"):
                dom = sender_email.split("@")[-1].lower()
                hit = next((v for v in ctx.vendors if v["email_domain"].lower() == dom), None)
            if hit:
                ctx.vendor, ctx.vendor_match = hit, dict(ctx.vendor_match, method="bank_account" if acct else "sender_domain")
        vc = vendor_name_correction(ctx, ext)
        if vc:
            corrections.append(vc)
        if ext.get("po_number") and ctx.vendor and ctx.po_vendor_mismatch:
            # the printed PO exists but belongs to another vendor: a typo can land on someone else's PO; try this vendor's own POs
            # (same unique-by-content rule); if none qualifies the mismatch stands and D4.7 holds
            c = correct_po(ctx, ext)
            if c and c.get("po_id"):
                corrections.append(dict(field="po_number", **{"from": ext["po_number"], "to": c["po_id"]},
                                        why=f"printed PO belongs to another vendor; {c['kind']}; unique candidate among this vendor's POs, lines match"))
                ctx.po_vendor_mismatch = False
                _set_po(ctx, c["po_id"], "corrected")
        if ext.get("po_number") and not ctx.po_id and ctx.vendor:
            c = correct_po(ctx, ext)
            if c and c.get("po_id"):
                corrections.append(dict(field="po_number", **{"from": ext["po_number"], "to": c["po_id"]}, why=f"{c['kind']}; unique candidate, lines match"))
                _set_po(ctx, c["po_id"], "corrected")
            elif c:
                ctx.po_finder = dict(candidates=[dict(po_id=x, score=0.0) for x in c.get("candidates", [])], chosen=None, unique=False,
                                     ambiguous_content=bool(c.get("ambiguous_content")))
        if not ctx.po_id and not ext.get("po_number") and ctx.vendor and ext.get("document_type") != "credit_note":
            from .match import po_finder
            f = po_finder(db, ctx.vendor["vendor_id"], ext, None)
            ctx.po_finder = f
            if f["unique"]:
                _set_po(ctx, f["chosen"], "inferred")
        if ext.get("document_type") == "credit_note" and not ctx.po_id and ext.get("po_number"):
            pass
        # date
        d_val, d_corr, d_problem = correct_date(ctx, ext.get("invoice_date"))
        missing = []
        if d_corr:
            corrections.append(d_corr)
            ext["invoice_date"] = d_val
        elif d_problem:
            missing.append(dict(field="invoice_date", why=d_problem))
        # item-code typos (description + price match the PO line exactly)
        for i, ln in enumerate(ext.get("line_items") or []):
            if ctx.po_lines and ln.get("item_code"):
                p, how, sc = match_line(ln, ctx.po_lines)
                if p and how == "description_fuzzy" and abs(float(p["unit_price"]) - float(ln.get("unit_price") or 0)) < 0.011:
                    corrections.append(dict(field=f"line_items.{i}.item_code", **{"from": ln["item_code"], "to": p["item_code"]}, why="description + price match PO line"))
                    ln["item_code"] = p["item_code"]
        fills += _fill(ctx, ext, bank_printed)
        internal_ref = None
        if not ext.get("invoice_number") and ext.get("document_type") in ("invoice", "credit_note"):
            internal_ref = f"IP-INT-{db.next_counter('internal'):05d}"
            missing.append(dict(field="invoice_number", why="not printed"))
        for f in fills:
            if f["source"] == "invoice_label":
                continue
            prov[f["field"]] = dict(grounded=False, source=f["source"], how=f.get("how"), page=None, bbox=None)
        for c in corrections:
            if c["field"] in prov:
                prov[c["field"]]["corrected_from"] = c["from"]
                prov[c["field"]]["corroborated"] = True
        # final amount proof, after fills (a computed total is subject to the same rule as a read one)
        unproven_amounts = prove_amounts(ext, prov, arithmetic(ext)) if ext.get("document_type") in ("invoice", "credit_note", None) else []
        st.data = dict(vendor=ctx.vendor["vendor_id"] if ctx.vendor else None, vendor_match=ctx.vendor_match, po=ctx.po_id, po_source=ctx.po_source,
                       po_finder=ctx.po_finder, fills=fills, corrections=corrections, missing=missing)
    # page checks (test-v1 error analysis): amounts on the page the reading does not explain; foreign marks over unconfirmable fields
    po_rates = sorted({float(p["tax_rate"] or 0) for p in ctx.po_lines or []})
    page_amounts = page_marks.unexplained_amounts(idx, ext, doc["mode"] == "scan", po_rates)
    field_marks = page_marks.marks_over_fields(doc.get("images") or [], prov, doc["mode"] == "text")
    vendor = ctx.vendor
    ent = (vendor.get("entity_id") or vendor["vendor_id"]) if vendor else "UNKNOWN"
    fp = fingerprint(ent, ctx.po_id or ext.get("po_number"), ext.get("line_items") or [], ext.get("total") or 0)
    inv = dict(run_id=run_id, ext=ext, prov=prov, fills=fills, corrections=corrections, missing_unfillable=missing, internal_ref=internal_ref,
               sha256=sha, phash=doc.get("phash") if doc_index == 1 else None, fingerprint=fp, sender_email=sender_email, page_text=idx.full_text, title_text=text,
               quality=doc["quality"], readers=readers, agreement=agreement, bank_printed=bank_printed, arith_unresolved=unresolved, rounding_fix=rounding,
               qr_token=doc.get("qr") if doc_index == 1 else None, n_pages=len(doc["pages"]) + doc.get("blank_pages", 0), blank_pages=doc.get("blank_pages", 0),
               n_docs=n_docs, doc_index=doc_index, page_range=page_range, page_amounts=page_amounts, field_marks=field_marks,
               unproven_amounts=unproven_amounts)
    if rounding:
        ext["total_printed"] = ext.get("total")
        ext["total"] = rounding["to"]
        corrections.append(dict(field="total", **{"from": rounding["from"], "to": rounding["to"]}, why="rounding; paying arithmetically correct amount"))
    # ---------------- rules
    results = []
    with Stage(em, "D0") as st:
        r0 = d0_intake.check(inv)
        results += r0
        st.data = dict(results=[r.to_dict() for r in r0])
    if any(r.rule_id == "D0.4" and not r.passed for r in r0):
        audit(db, run_id, "system", "prompt_injection_ignored", next(r.evidence for r in r0 if r.rule_id == "D0.4"))
    with Stage(em, "D1") as st:
        r1, s1 = d1_duplicates.check(ctx, inv)
        _watermark_scrutiny(inv, r1, s1)
        results += r1
        st.data = dict(results=[r.to_dict() for r in r1], summary=s1)
    with Stage(em, "D2") as st:
        r2, s2 = d2_bank.check(ctx, inv)
        results += r2
        st.data = dict(results=[r.to_dict() for r in r2], summary=s2)
    with Stage(em, "D3") as st:
        r3, s3 = d3_match.check(ctx, inv)
        results += r3
        st.data = dict(results=[r.to_dict() for r in r3], summary={k: v for k, v in s3.items() if k != "lines"}, lines=s3.get("lines"))
    with Stage(em, "D4") as st:
        r4 = d4_messy.check(ctx, inv)
        results += r4
        st.data = dict(results=[r.to_dict() for r in r4])
    with Stage(em, "decide") as st:
        dec = decide(results, s1, s2, s3, ext)
        st.data = dec
    for r in results:
        _store_rule(db, run_id, r)
    total = ext.get("total")
    payable = (s3["payable_net"] + s3["payable_tax"]) if s3.get("applicable") else total
    held = (s3["held_net"] + s3["held_tax"]) if s3.get("applicable") else 0.0
    result = dict(ext=ext, ext_read=ext_read, prov=prov, fills=fills, corrections=corrections, missing=missing, internal_ref=internal_ref, readers=readers,
                  quality=doc["quality"], agreement=agreement, decision=dec, d1=s1, d2=s2, d3=s3, po_finder=ctx.po_finder, po_source=ctx.po_source,
                  vendor_match=ctx.vendor_match, fingerprint=fp, page_count=len(doc["pages"]), blank_pages=doc.get("blank_pages", 0))
    db.x("""UPDATE runs SET status='done', decision=?, freeze=?, reason=?, vendor_id=?, vendor_name=?, invoice_no=?, invoice_no_norm=?, internal_ref=?,
            po_id=?, po_inferred=?, currency=?, total=?, payable=?, held=?, fingerprint=?, invoice_date=?, billing_period=?, cost_usd=?, llm_cached=?,
            result=? WHERE run_id=?""",
         (dec["decision"], int(dec["freeze"]), dec["reason"], vendor["vendor_id"] if vendor else None,
          vendor["legal_name"] if vendor else ext.get("vendor_name"), ext.get("invoice_number"), norm_invoice_no(ext.get("invoice_number")), internal_ref,
          ctx.po_id, int(ctx.po_source in ("inferred", "corrected")), ext.get("currency"), total, payable if dec["decision"] in ("APPROVED", "PARTIAL") else 0,
          held, fp, ext.get("invoice_date"), ext.get("billing_period"), round(cost, 6), int(cached), json.dumps(result, default=str), run_id))
    audit(db, run_id, "system", "decision", dict(decision=dec["decision"], reason=dec["reason"], failed=dec["failed"]))
    # ---------------- resolve + act (after ALL checks)
    work = {}
    if opts.act:
        from . import resolve
        with Stage(em, "resolve") as st:
            work = resolve.resolve(db, run_id, ctx, inv, dec, s1, s2, s3, opts)
            st.data = work
    total_ms = (time.perf_counter() - t0) * 1000
    em.timings["total"] = round(total_ms, 1)
    db.x("UPDATE runs SET timings=? WHERE run_id=?", (json.dumps(em.timings), run_id))
    em("complete", "done", total_ms, decision=dec["decision"], reason=dec["reason"])
    return dict(run_id=run_id, decision=dec["decision"], reason=dec["reason"], kind=dec["kind"], ext=ext, rules=[r.to_dict() for r in results],
                timings=em.timings, cost_usd=cost, cached=cached, fills=fills, corrections=corrections, work=work, d3=s3, d1=s1, d2=s2,
                readers=readers, quality=doc["quality"], vendor_id=vendor["vendor_id"] if vendor else None, po_id=ctx.po_id, prov=prov, missing=missing,
                ext_read=ext_read, internal_ref=internal_ref, po_source=ctx.po_source)


def _alt_reading(path, ra, rb, ext):
    """The other reader's value for path (when the merge resolved by grounding it does not keep the alternative)."""
    cur = ext["bank"].get(path.split(".")[1])
    for r in (ra, rb):
        if r is not None and r.data is not None:
            v = (r.data.model_dump().get("bank") or {}).get(path.split(".")[1])
            if v and v != cur:
                return v
    return None


def _set_po(ctx, po_id, source):
    ctx.po_id, ctx.po_source = po_id, source
    ctx.po_lines = po_rows(ctx.db, po_id)
    ctx.grn = grn_received(ctx.db, po_id)
    ctx.billed_runtime = runtime_billed(ctx.db, po_id)
    ctx.amendments = ctx.db.q("SELECT * FROM po_amendments WHERE po_id=?", (po_id,))
    ctx.po_vendor_mismatch = bool(ctx.vendor and ctx.po_lines and ctx.po_lines[0]["vendor_id"] not in (ctx.vendor["vendor_id"], ctx.vendor.get("entity_id")))


def _fill(ctx, ext: dict, bank_printed: bool) -> list[dict]:
    v = ctx.vendor
    fills = []
    if not v:
        return fills
    if not ext.get("vendor_tax_id"):
        ext["vendor_tax_id"] = v["tax_id"]
        fills.append(dict(field="vendor_tax_id", value=v["tax_id"], source="vendor_master", how="vendor master record"))
    if not ext.get("vendor_name"):
        ext["vendor_name"] = v["legal_name"]
        fills.append(dict(field="vendor_name", value=v["legal_name"], source="vendor_master", how=f"identified by {ctx.vendor_match.get('method')}"))
    if not bank_printed:
        ext["bank"] = dict(account_holder=v["legal_name"], account_number=v["bank_account"], ifsc=v["ifsc"] or None, swift=v["swift"], bank_name=v["bank_name"])
        fills.append(dict(field="bank.account_number", value=v["bank_account"], source="vendor_master", how="no bank details printed; verified master account"))
    if not ext.get("currency"):
        cur = ctx.po_lines[0]["currency"] if ctx.po_lines else v["currency"]
        ext["currency"] = cur
        fills.append(dict(field="currency", value=cur, source="po" if ctx.po_lines else "vendor_master", how="PO / vendor currency"))
    if not ext.get("due_date") and ext.get("invoice_date"):
        terms = ext.get("payment_terms") or v.get("payment_terms")
        dd = due_from_terms(ext["invoice_date"], terms)
        if dd:
            ext["due_date"] = dd
            fills.append(dict(field="due_date", value=dd, source="terms", how=f"invoice date + '{terms}'"))
    if ext.get("tax_rate") is None and not ext.get("tax_breakdown") and ctx.po_lines and ext.get("tax_amount") is None:
        r = float(ctx.po_lines[0]["tax_rate"] or 0)
        ext["tax_rate"] = r
        fills.append(dict(field="tax_rate", value=r, source="po", how=f"PO {ctx.po_id} tax rate"))
    for i, ln in enumerate(ext.get("line_items") or []):
        if (not ln.get("quantity_printed", True) or not ln.get("quantity")) and ln.get("amount") and ln.get("unit_price"):
            q = ln["amount"] / ln["unit_price"]
            if abs(q - round(q)) < 1e-6:
                ln["quantity"] = float(round(q))
                fills.append(dict(field=f"line_items.{i}.quantity", value=ln["quantity"], source="computed", how="amount / unit price (exact)"))
    return fills


def _watermark_scrutiny(inv, r1, s1):
    """COPY / DUPLICATE watermark -> extra scrutiny: weak near-match signals become blocking; evidence recorded."""
    t = inv.get("page_text", "")
    mark = re.search(r"\b(COPY|DUPLICATE)\b", t)
    if not mark:
        return
    transporter = "DUPLICATE FOR TRANSPORTER" in t.upper()
    s1["watermark"] = "transporter copy" if transporter else mark.group(1)
    for r in r1:
        if r.rule_id == "D1.5":
            r.evidence["watermark"] = s1["watermark"]
            r.message += f" Watermark '{s1['watermark']}' -> extra scrutiny applied."


def audit(db: DB, run_id, actor, event, data):
    db.insert("audit_log", dict(ts=datetime.utcnow().isoformat(), run_id=run_id, actor=actor, event=event, data=data))
